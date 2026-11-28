"""
NLP-ядро:
  * Natasha — токенизация, морфология, NER (Person/Location/Organization).
  * pymorphy3 — проверка орфографии (знает все словоформы нормального
    русского словаря, в отличие от pyspellchecker), падежные формы сущностей.
  * pyspellchecker — только источник подсказок «как исправить» для
    действительно ошибочных слов (Соорума -> сорум).
  * Словари сущностей (ФИО, топонимы, организации) загружаются из БД и
    используются как «белый список» и для канонизации.
"""
from typing import List, Dict, Set
import re
import unicodedata

from natasha import (
    Segmenter, NewsEmbedding, NewsMorphTagger, NewsNERTagger, Doc,
)
from natasha.doc import DocToken
import pymorphy3
from spellchecker import SpellChecker


# ---------------------------------------------------------------------------
# Инициализация
# ---------------------------------------------------------------------------

_segmenter = Segmenter()
_morph = pymorphy3.MorphAnalyzer()
_embedding = NewsEmbedding()
_morph_tagger = NewsMorphTagger(_embedding)
_ner_tagger = NewsNERTagger(_embedding)

_spell_ru = SpellChecker(language="ru")   # источник подсказок, не «истины»

# Кэши
_w_ok_cache: Dict[str, bool] = {}

# Известные сокращения — не считаем ошибкой
_ABBREVS: Set[str] = {
    "доб", "ул", "г", "п", "с", "д", "кв", "оф", "стр", "корп", "пом",
    "руб", "коп", "тыс", "млн", "млрд", "им", "тов", "гр", "проф",
    "акад", "ст", "пл", "пр", "пер", "обл", "респ", "мкр",
    "пгт", "рп", "обр", "др", "т", "е", "к", "рис", "табл",
}


# ---------------------------------------------------------------------------
# Словари сущностей
# ---------------------------------------------------------------------------

class EntityDicts:
    """Нормализованные словари + множество «защищённых» словоформ для spell."""

    def __init__(self):
        self.fio: Dict[str, dict] = {}
        self.toponyms: Dict[str, dict] = {}
        self.organizations: Dict[str, dict] = {}

        self.fio_surnames: Dict[str, List[str]] = {}
        self.toponym_tokens: Dict[str, List[str]] = {}
        self.org_tokens: Dict[str, List[str]] = {}

        # Все словоформы фамилий/топонимов — чтобы не подсвечивать их
        # как ошибки, даже если их нет в словаре pymorphy.
        self.protected_words: Set[str] = set()

    def clear(self):
        self.fio.clear(); self.toponyms.clear(); self.organizations.clear()
        self.fio_surnames.clear(); self.toponym_tokens.clear(); self.org_tokens.clear()
        self.protected_words.clear()


DICTS = EntityDicts()


# ---------------------------------------------------------------------------
# Утилиты нормализации
# ---------------------------------------------------------------------------

def _normalize(s: str) -> str:
    """Полная нормализация (для ключей словарей)."""
    s = s.lower().replace("ё", "е")
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_pos_preserving(s: str) -> str:
    """Нормализация, сохраняющая длину строки (для позиций в тексте)."""
    return s.replace("ё", "е").replace("Ё", "Е")


def _tokens(s: str) -> List[str]:
    return [t for t in re.split(r"[\s\-–—]+", s) if t]


def _all_forms(word: str) -> Set[str]:
    """Все словоформы одного слова (pymorphy3, включая предсказания)."""
    w = _normalize(word)
    forms = {w}
    try:
        for p in _morph.parse(w):
            for f in p.lexeme:
                forms.add(_normalize(f.word))
    except Exception:
        pass
    return forms


def _inflected_forms(name: str) -> Set[str]:
    """Падежные формы многословного имени/топонима — инфлектируем ПОСЛЕДНЕЕ слово."""
    m = re.match(r"^(.*?)([\w\-]+)$", name)
    if not m:
        return {name}
    head, tail = m.group(1), m.group(2)
    forms = {name}
    for form in _all_forms(tail):
        forms.add(head + form)
    return forms


# ---------------------------------------------------------------------------
# Загрузка словарей из БД
# ---------------------------------------------------------------------------

def build_dicts(fio_rows, toponym_rows, org_rows):
    """
    fio_rows:      (id, name, short_name, params_json)
    toponym_rows:  (id, name, short_name)
    org_rows:      (id, name, short_name, slang_name, manager)
    """
    DICTS.clear()

    # --- ФИО ---
    for row in fio_rows:
        rid, name, short, params = row
        meta = {"id": rid, "name": name, "params": params}

        # фамилия + все её формы — в protected_words
        parts = name.split()
        if parts:
            surname = _normalize(parts[0])
            DICTS.fio_surnames.setdefault(surname, []).append(name)
            DICTS.protected_words.update(_all_forms(surname))

        # полное и короткое имя + их падежные формы — в ключи для матчинга
        keys = {_normalize(name)}
        if short:
            keys.add(_normalize(short))
        for k in keys:
            DICTS.fio.setdefault(k, meta)
            for form in _inflected_forms(k):
                DICTS.fio.setdefault(form, meta)

    # --- Топонимы ---
    for row in toponym_rows:
        rid, name, short = row
        meta = {"id": rid, "name": name}

        keys = {_normalize(name)}
        if short:
            keys.add(_normalize(short))
        for k in keys:
            DICTS.toponyms.setdefault(k, meta)
            for form in _inflected_forms(k):
                DICTS.toponyms.setdefault(form, meta)
                DICTS.protected_words.add(form)
            for t in _tokens(k):
                DICTS.toponym_tokens.setdefault(t, []).append(k)

    # --- Организации ---
    for row in org_rows:
        rid, name, short, slang, _manager = row
        meta = {"id": rid, "name": name}

        keys = {_normalize(name)}
        if short:
            keys.add(_normalize(short))
        if slang:
            for piece in slang.split(","):
                piece = piece.strip()
                if piece:
                    keys.add(_normalize(piece))
        for k in keys:
            DICTS.organizations.setdefault(k, meta)
            for t in _tokens(k):
                DICTS.org_tokens.setdefault(t, []).append(k)


# ---------------------------------------------------------------------------
# Токенизация
# ---------------------------------------------------------------------------

def tokenize(text: str) -> List[DocToken]:
    doc = Doc(text)
    doc.segment(_segmenter)
    doc.tag_morph(_morph_tagger)
    return doc.tokens


def lemmas(text: str) -> List[str]:
    return [t.lemma for t in tokenize(text)]


# ---------------------------------------------------------------------------
# Орфография
# ---------------------------------------------------------------------------

def is_known_word(word: str) -> bool:
    w = word.lower().replace("ё", "е").strip()
    if not w:
        return True

    # 1. Нет ни букв, ни цифр: пунктуация, скобки, @, тире, ! и т.п.
    if not re.search(r"[а-яa-z0-9]", w):
        return True

    # 2. Только цифры.
    if re.fullmatch(r"\d+", w):
        return True

    # 3. Содержит цифру: идентификаторы, коды, телефоны, смеси.
    if re.search(r"\d", w):
        return True

    # 4. Латиница / цифры / точки / дефисы: домены, e-mail, коды.
    if re.fullmatch(r"[a-z0-9\-\.]+", w):
        return True

    # 5. Сокращения (доб, ул, п, с, и т.п.).
    stripped = w.strip(".")
    if stripped in _ABBREVS:
        return True

    # 6. Одна русская буква (с точкой или без) — сокращение.
    if len(stripped) == 1 and re.fullmatch(r"[а-я]", stripped):
        return True

    # 7. Аббревиатура капсом (ОМВД, МБОУ, ЮГУ и т.п.).
    if word.isupper() and len(word) > 1 and re.fullmatch(r"[А-ЯЁA-Z\-]+", word):
        return True

    # 8. Словоформа из словарей сущностей (Ветриным, Горноправдинске, Казыме).
    if w in DICTS.protected_words:
        return True

    # 9. Основная проверка — pymorphy3.
    if w in _w_ok_cache:
        return _w_ok_cache[w]
    ok = False
    try:
        ok = any(p.is_known for p in _morph.parse(w))
    except Exception:
        ok = False
    if not ok:
        # крайне редкий fallback — pyspellchecker
        ok = w in _spell_ru
    _w_ok_cache[w] = ok
    return ok


# ---------------------------------------------------------------------------
# Поиск сущностей
# ---------------------------------------------------------------------------

def _match_in_text(text: str, keys: Dict[str, dict], etype: str, found: List[dict]):
    """Один проход regex-альтернативой по словарю keys (сохраняя позиции)."""
    if not keys:
        return
    search_text = _norm_pos_preserving(text)

    # Ключи уже нормализованы в _normalize -> lower + ё→е.
    normed: Dict[str, dict] = {_norm_pos_preserving(k).lower(): m
                               for k, m in keys.items() if k}
    if not normed:
        return

    # Длинные ключи первыми, чтобы «Сургутский район» побеждал «Сургут».
    alt = "|".join(re.escape(k) for k in sorted(normed, key=len, reverse=True))
    pattern = re.compile(r"(?<!\w)(" + alt + r")(?!\w)", re.IGNORECASE)

    for m in pattern.finditer(search_text):
        matched = m.group(1).lower()
        meta = normed.get(matched)
        if meta is None:
            continue
        found.append({
            "type": etype,
            "span": (m.start(), m.end()),
            "text": text[m.start():m.end()],
            "canonical": meta["name"],
            "id": meta["id"],
            "source": "dict",
        })


def find_entities_in_text(text: str) -> List[dict]:
    """Словарный поиск (орг., топонимы, ФИО) + фильтрация пересечений."""
    found: List[dict] = []
    _match_in_text(text, DICTS.organizations, "org", found)
    _match_in_text(text, DICTS.toponyms, "toponym", found)
    _match_in_text(text, DICTS.fio, "fio", found)

    found.sort(key=lambda x: (x["span"][0], -(x["span"][1] - x["span"][0])))
    filtered, last_end = [], -1
    for e in found:
        if e["span"][0] >= last_end:
            filtered.append(e)
            last_end = e["span"][1]
    return filtered


def find_named_entities(text: str) -> List[dict]:
    """NER-теггер Natasha — ловит ФИО/локации/орг., которых нет в словаре."""
    try:
        doc = Doc(text)
        doc.segment(_segmenter)
        doc.tag_morph(_morph_tagger)
        doc.tag_ner(_ner_tagger)
    except Exception:
        return []

    type_map = {"PER": "fio", "LOC": "toponym", "ORG": "org"}
    out = []
    for span in doc.spans:
        et = type_map.get(span.type)
        if not et:
            continue
        out.append({
            "type": et,
            "span": (span.start, span.stop),
            "text": span.text,
            "canonical": (span.normal or span.text),
            "id": None,
            "source": "ner",
        })
    return out


def _merge_entities(dict_entities: List[dict], ner_entities: List[dict]) -> List[dict]:
    """Объединение; при пересечении выигрывает более длинный (словарный при равенстве)."""
    all_e = dict_entities + ner_entities
    all_e.sort(key=lambda x: (x["span"][0], -(x["span"][1] - x["span"][0])))
    result, last_end = [], -1
    for e in all_e:
        if e["span"][0] >= last_end:
            result.append(e)
            last_end = e["span"][1]
    return result


# ---------------------------------------------------------------------------
# Итоговая проверка
# ---------------------------------------------------------------------------

def check_text(text: str) -> dict:
    """
    Возвращает:
      {
        'tokens': [{'text', 'lemma', 'pos', 'ok', 'start', 'stop'}],
        'entities': [...],
        'misspelled': [{'word', 'position', 'suggestions'}]
      }
    """
    tokens = tokenize(text)

    dict_entities = find_entities_in_text(text)
    ner_entities = find_named_entities(text)
    entities = _merge_entities(dict_entities, ner_entities)

    # Символьные диапазоны, внутри которых орфографию не проверяем.
    protected: Set[int] = set()
    for e in entities:
        protected.update(range(e["span"][0], e["span"][1]))

    token_results = []
    misspelled = []
    for t in tokens:
        word = t.text
        if all(i in protected for i in range(t.start, t.stop)):
            ok = True
        else:
            ok = is_known_word(word)
            if not ok:
                sugg = _spell_ru.candidates(word) or set()
                misspelled.append({
                    "word": word,
                    "position": t.start,
                    "suggestions": list(sugg)[:5],
                })
        token_results.append({
            "text": word,
            "lemma": t.lemma,
            "pos": t.pos,
            "ok": ok,
            "start": t.start,
            "stop": t.stop,
        })

    return {
        "tokens": token_results,
        "entities": entities,
        "misspelled": misspelled,
    }