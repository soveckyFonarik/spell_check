"""""
NLP-ядро:
  * Natasha — токенизация, морфология ( pymorphy3 ), извлечение именных групп.
  * Hunspell  — проверка орфографии обычных слов.
  * Словари сущностей (ФИО, топонимы, организации) загружаются из БД и
    используются как «белый список» — слова, найденные в справочнике,
    считаются корректными независимо от Hunspell.
"""
from typing import List, Dict, Set, Tuple
import re
import unicodedata

from natasha import Segmenter, MorphVocab, NewsEmbedding, NewsMorphTagger, NewsNERTagger

from natasha import Doc
from natasha.doc import DocToken, DocSpan
import pymorphy3


# Hunspell: используем pyspellchecker (русский словарь)
from spellchecker import SpellChecker


# ---------------------------------------------------------------------------
# Инициализация
# ---------------------------------------------------------------------------
_ABBREV = {
    "л", "лл",                       # лист, листы
    "экз",                           # экземпляр
    "г", "гг",                       # год, годы
    "ул", "д", "кв", "корп", "стр",  # адрес
    "тел", "доб", "факс",            # контакты
    "т", "руб", "коп",               # единицы
    "обл", "р", "п", "им", "см",     # прочее
    "др", "пр", "просп", "пер",
    "т.е", "т.к", "т.д", "т.п", "др",
}
_segmenter = Segmenter()
_morph = pymorphy3.MorphAnalyzer()
_embedding = NewsEmbedding()
_morph_tagger = NewsMorphTagger(_embedding)
_ner_tagger = NewsNERTagger(_embedding)

_spell_ru = SpellChecker(language="ru")
# Удалим из «известных» слова, которые на самом деле ошибки — опционально.
# Для ускорения — держим кэш.
_spell_cache: Dict[str, bool] = {}


# ---------------------------------------------------------------------------
# Словари сущностей (загружаются из БД при старте)
# ---------------------------------------------------------------------------

class EntityDicts:
    """Нормализованные словари для сопоставления сущностей."""

    def __init__(self):
        self.fio: Dict[str, dict] = {}            # ключ -> {id, name, ...}
        self.toponyms: Dict[str, dict] = {}
        self.organizations: Dict[str, dict] = {}
        # индексы по «кускам» (отдельным словам) для ускорения
        self.fio_surnames: Dict[str, List[str]] = {}
        self.toponym_tokens: Dict[str, List[str]] = {}
        self.org_tokens: Dict[str, List[str]] = {}

    def clear(self):
        self.fio.clear(); self.toponyms.clear(); self.organizations.clear()
        self.fio_surnames.clear(); self.toponym_tokens.clear(); self.org_tokens.clear()


DICTS = EntityDicts()


def _norm_keep_len(s: str) -> str:
    return s.lower().replace("ё", "е")   # длина не меняется


def _tokens(s: str) -> List[str]:
    return [t for t in re.split(r"[\s\-–—]+", s) if t]


def build_dicts(fio_rows, toponym_rows, org_rows):
    """
    fio_rows:      список (id, name, short_name, params_json)
    toponym_rows:  список (id, name, short_name)
    org_rows:      список (id, name, short_name, slang_name, manager)
    """
    DICTS.clear()

    # --- ФИО ---
    for row in fio_rows:
        rid, name, short, params = row
        keys = {_norm_keep_len(name)}
        if short:
            keys.add(_norm_keep_len(short))
        # добавим «голую» фамилию для быстрого индекса
        parts = name.split()
        if parts:
            surname = _norm_keep_len(parts[0])
            DICTS.fio_surnames.setdefault(surname, []).append(name)
        for k in keys:
            DICTS.fio[k] = {"id": rid, "name": name, "params": params}

    # --- Топонимы ---
    for row in toponym_rows:
        rid, name, short = row
        keys = {_norm_keep_len(name)}
        if short:
            keys.add(_norm_keep_len(short))
        for k in keys:
            DICTS.toponyms[k] = {"id": rid, "name": name}
            for t in _tokens(k):
                DICTS.toponym_tokens.setdefault(t, []).append(k)

    # --- Организации ---
    for row in org_rows:
        rid, name, short, slang, _manager = row
        keys = {_norm_keep_len(name)}
        if short:
            keys.add(_norm_keep_len(short))
        if slang:
            for piece in slang.split(","):
                piece = piece.strip()
                if piece:
                    keys.add(_norm_keep_len(piece))
        for k in keys:
            DICTS.organizations[k] = {"id": rid, "name": name}
            for t in _tokens(k):
                DICTS.org_tokens.setdefault(t, []).append(k)


# ---------------------------------------------------------------------------
# Токенизация и морфология через Natasha
# ---------------------------------------------------------------------------

def tokenize(text: str) -> List[DocToken]:
    doc = Doc(text)
    doc.segment(_segmenter)
    doc.tag_morph(_morph_tagger)
    return doc.tokens

def _lemma_forms(word: str) -> set:
    """Все возможные леммы слова (pymorphy может дать несколько разборов)."""
    return {p.normal_form for p in _morph.parse(word)}

# ---------------------------------------------------------------------------
# Орфография (Hunspell / pyspellchecker)
# ---------------------------------------------------------------------------
def is_known_word(word: str) -> bool:
    w = word.lower().replace("ё", "е")
    if not w:
        return True
    if not re.search(r"[а-яa-z]", w):
        return True
    if re.fullmatch(r"[A-Za-z0-9\-]+", w):
        return True
    if word.isupper() and len(word) > 1:
        return True
    if len(w) == 1 and w.isalpha():
        return True
    if w.rstrip(".") in _ABBREV:
        return True
    if w in _spell_cache:
        return _spell_cache[w]

    # Используем pymorphy3 для определения, является ли это известным русским словом
    parsed = _morph.parse(w)
    # Если все разборы помечены как UNKN, скорее всего это не русское слово
    ok = any(
        all(type(method).__name__ == "DictionaryAnalyzer" for method, *_ in p.methods_stack)
        for p in parsed
    )

    _spell_cache[w] = ok
    return ok


# ---------------------------------------------------------------------------
# Поиск сущностей в тексте
# ---------------------------------------------------------------------------

def find_entities_in_text(text: str) -> List[dict]:
    """
    Возвращает список найденных сущностей:
      { 'type': 'fio'|'toponym'|'org', 'span': (start, end),
        'text': '...', 'canonical': '...', 'id': int }
    """
    found = []
    hay = _norm_keep_len(text)
    def scan(keys_map, etype):
        for key, meta in keys_map.items():
            for m in re.finditer(r"(?<!\w)" + re.escape(key) + r"(?!\w)", hay):
                found.append({
                    "type": etype,
                    "span": (m.start(), m.end()),      # валидно для text
                    "text": text[m.start():m.end()],
                    "canonical": meta["name"],
                    "id": meta["id"],
                })
    scan(DICTS.organizations, "org")
    scan(DICTS.toponyms, "toponym")
    scan(DICTS.fio, "fio")

    # Убираем пересекающиеся спаны — оставляем самый длинный
    found.sort(key=lambda x: (x["span"][0], -(x["span"][1] - x["span"][0])))
    filtered = []
    last_end = -1
    for e in found:
        if e["span"][0] >= last_end:
            filtered.append(e)
            last_end = e["span"][1]
    return filtered


# ---------------------------------------------------------------------------
# Итоговая проверка: орфография + сущности
# ---------------------------------------------------------------------------

def check_text(text: str) -> dict:
    """
    Возвращает:
      {
        'tokens': [{'text': ..., 'lemma': ..., 'pos': ..., 'ok': bool}],
        'entities': [...],
        'misspelled': [{'word': ..., 'position': int, 'suggestions': [...]}]
      }
    """
    tokens = tokenize(text)

    # Собираем «защищённые» диапазоны — сущности не проверяем на орфографию
    entities = find_entities_in_text(text)
    protected = set()
    for e in entities:
        for i in range(e["span"][0], e["span"][1]):
            protected.add(i)

    token_results = []
    misspelled = []
    for t in tokens:
        word = t.text
        # Если слово целиком внутри защищённой области — пропускаем
        if all(i in protected for i in range(t.start, t.stop)):
            ok = True
        else:
            ok = is_known_word(word)
            if not ok:
                sugg = _spell_ru.candidates(word) or []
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

def ner_spans(text: str):
    doc = Doc(text)
    doc.segment(_segmenter)
    doc.tag_ner(_ner_tagger)
    return [(e.span.start, e.span.stop, e.type) for e in doc.spans]