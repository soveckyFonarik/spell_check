"""
NLP-ядро: Natasha + pymorphy3 + pyspellchecker (только для подсказок).
"""
from typing import List, Dict, Set
import re
import unicodedata
import time

from natasha import (
    Segmenter, NewsEmbedding, NewsMorphTagger, NewsNERTagger, Doc,
)
from natasha.doc import DocToken
import pymorphy3
from spellchecker import SpellChecker


_segmenter = Segmenter()
_morph = pymorphy3.MorphAnalyzer()
_embedding = NewsEmbedding()
_morph_tagger = NewsMorphTagger(_embedding)
_ner_tagger = NewsNERTagger(_embedding)

_spell_ru = SpellChecker(language="ru")

_w_ok_cache: Dict[str, bool] = {}

_ABBREVS: Set[str] = {
    "доб", "ул", "г", "п", "с", "д", "кв", "оф", "стр", "корп", "пом",
    "руб", "коп", "тыс", "млн", "млрд", "им", "тов", "гр", "проф",
    "акад", "ст", "пл", "пр", "пер", "обл", "респ", "мкр",
    "пгт", "рп", "обр", "др", "т", "е", "к", "рис", "табл",
}


class EntityDicts:
    def __init__(self):
        self.fio: Dict[str, dict] = {}
        self.toponyms: Dict[str, dict] = {}
        self.organizations: Dict[str, dict] = {}
        self.fio_surnames: Dict[str, List[str]] = {}
        self.toponym_tokens: Dict[str, List[str]] = {}
        self.org_tokens: Dict[str, List[str]] = {}
        self.protected_words: Set[str] = set()

    def clear(self):
        self.fio.clear(); self.toponyms.clear(); self.organizations.clear()
        self.fio_surnames.clear(); self.toponym_tokens.clear(); self.org_tokens.clear()
        self.protected_words.clear()


DICTS = EntityDicts()


def _normalize(s: str) -> str:
    s = s.lower().replace("ё", "е")
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_pos_preserving(s: str) -> str:
    return s.replace("ё", "е").replace("Ё", "Е")


def _tokens(s: str) -> List[str]:
    return [t for t in re.split(r"[\s\-–—]+", s) if t]


def _all_forms(word: str) -> Set[str]:
    w = _normalize(word)
    forms = {w}
    try:
        for parse in _morph.parse(w):
            for lex in parse.lexeme:
                forms.add(_normalize(lex.word))
    except Exception:
        pass
    return forms


def _inflected_forms(name: str) -> Set[str]:
    m = re.match(r"^(.*?)([\w\-]+)$", name)
    if not m:
        return {name}
    head, tail = m.group(1), m.group(2)
    forms = {name}
    for form in _all_forms(tail):
        forms.add(head + form)
    return forms


def build_dicts(fio_rows, toponym_rows, org_rows):
    DICTS.clear()

    for row in fio_rows:
        rid, name, short, params = row
        meta = {"id": rid, "name": name, "params": params}
        parts = name.split()
        if parts:
            surname = _normalize(parts[0])
            DICTS.fio_surnames.setdefault(surname, []).append(name)
            DICTS.protected_words.update(_all_forms(surname))
        keys = {_normalize(name)}
        if short:
            keys.add(_normalize(short))
        for k in keys:
            DICTS.fio.setdefault(k, meta)
            for form in _inflected_forms(k):
                DICTS.fio.setdefault(form, meta)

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
            for tok in _tokens(k):
                DICTS.toponym_tokens.setdefault(tok, []).append(k)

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
            for tok in _tokens(k):
                DICTS.org_tokens.setdefault(tok, []).append(k)


def tokenize(text: str) -> List[DocToken]:
    doc = Doc(text)
    doc.segment(_segmenter)
    doc.tag_morph(_morph_tagger)
    return doc.tokens


def lemmas(text: str) -> List[str]:
    return [t.lemma for t in tokenize(text)]


def is_known_word(word: str) -> bool:
    w = word.lower().replace("ё", "е").strip()
    if not w:
        return True
    if not re.search(r"[а-яa-z0-9]", w):
        return True
    if re.fullmatch(r"\d+", w):
        return True
    if re.search(r"\d", w):
        return True
    if re.fullmatch(r"[a-z0-9\-\.]+", w):
        return True
    stripped = w.strip(".")
    if stripped in _ABBREVS:
        return True
    if len(stripped) == 1 and re.fullmatch(r"[а-я]", stripped):
        return True
    if word.isupper() and len(word) > 1 and re.fullmatch(r"[А-ЯЁA-Z\-]+", word):
        return True
    if w in DICTS.protected_words:
        return True
    if w in _w_ok_cache:
        return _w_ok_cache[w]
    ok = False
    try:
        ok = any(parse.is_known for parse in _morph.parse(w))
    except Exception:
        ok = False
    if not ok:
        ok = w in _spell_ru
    _w_ok_cache[w] = ok
    return ok


def _match_in_text(text: str, keys: Dict[str, dict], etype: str, found: List[dict]):
    if not keys:
        return
    search_text = _norm_pos_preserving(text)
    normed: Dict[str, dict] = {_norm_pos_preserving(k).lower(): v
                               for k, v in keys.items() if k}
    if not normed:
        return
    alt = "|".join(re.escape(k) for k in sorted(normed, key=len, reverse=True))
    pattern = re.compile(r"(?<!\w)(" + alt + r")(?!\w)", re.IGNORECASE)
    for match in pattern.finditer(search_text):
        meta = normed.get(match.group(1).lower())
        if meta is None:
            continue
        found.append({
            "type": etype,
            "span": (match.start(), match.end()),
            "text": text[match.start():match.end()],
            "canonical": meta["name"],
            "id": meta["id"],
            "source": "dict",
        })


def find_entities_in_text(text: str) -> List[dict]:
    found: List[dict] = []
    _match_in_text(text, DICTS.organizations, "org", found)
    _match_in_text(text, DICTS.toponyms, "toponym", found)
    _match_in_text(text, DICTS.fio, "fio", found)

    found.sort(key=lambda x: (x["span"][0], -(x["span"][1] - x["span"][0])))
    filtered, last_end = [], -1
    for entity in found:
        if entity["span"][0] >= last_end:
            filtered.append(entity)
            last_end = entity["span"][1]
    return filtered


def find_named_entities(text: str) -> List[dict]:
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
    all_e = dict_entities + ner_entities
    all_e.sort(key=lambda x: (x["span"][0], -(x["span"][1] - x["span"][0])))
    result, last_end = [], -1
    for entity in all_e:
        if entity["span"][0] >= last_end:
            result.append(entity)
            last_end = entity["span"][1]
    return result


def check_text(text: str) -> dict:
    start_time = time.time()
    tokens = tokenize(text)

    dict_entities = find_entities_in_text(text)
    ner_entities = find_named_entities(text)
    entities = _merge_entities(dict_entities, ner_entities)

    protected: Set[int] = set()
    for entity in entities:
        protected.update(range(entity["span"][0], entity["span"][1]))

    token_results = []
    misspelled = []

    for tok in tokens:
        word = tok.text
        suggestions = []
        if all(i in protected for i in range(tok.start, tok.stop)):
            ok = True
        else:
            ok = is_known_word(word)
            if not ok:
                sugg = _spell_ru.candidates(word) or set()
                suggestions = list(sugg)[:5]
                misspelled.append({
                    "word": word,
                    "position": tok.start,
                    "suggestions": suggestions,
                })
        token_results.append({
            "text": word,
            "lemma": tok.lemma,
            "pos": tok.pos,
            "ok": ok,
            "start": tok.start,
            "stop": tok.stop,
            "suggestions": suggestions,
        })

    elapsed = time.time() - start_time
    return {
        "tokens": token_results,
        "entities": entities,
        "misspelled": misspelled,
        "position_errors": [],          # ← отключено
        "time_sec": round(elapsed, 3),
    }