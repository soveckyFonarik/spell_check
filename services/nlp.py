"""
NLP-ядро: Natasha + pymorphy3 + pyspellchecker (только для подсказок).
"""
from typing import List, Dict, Set, Tuple
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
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
_TERM_WORD_PATTERN = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


def _parse_official_terms(raw_terms: str) -> List[str]:
    terms = []
    section = ""
    comma_separated_sections = (
        "Official Abbreviations",
        "Settlements",
        "Cities",
        "Regions",
    )
    split_commas = False

    for raw_line in raw_terms.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if not re.search(r"[А-Яа-яЁё]", line):
            section = line
            split_commas = section.startswith(comma_separated_sections)
            continue

        entries = line.split(",") if split_commas else [line]
        for entry in entries:
            term = entry.strip()
            if not term:
                continue
            if section.startswith("Institutions") and term.startswith("«") and terms:
                terms[-1] = f"{terms[-1]} {term}"
            else:
                terms.append(term)

    return list(dict.fromkeys(terms))


def _load_official_terms() -> List[str]:
    terms_path = (
        Path(__file__).resolve().parents[1]
        / "data_source"
        / "кейс хантатон"
        / "terms.py"
    )
    spec = spec_from_file_location("spell_check_official_terms", terms_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load official terms from {terms_path}")

    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    raw_terms = getattr(module, "TERMS", None)
    if not isinstance(raw_terms, str):
        raise TypeError(f"TERMS must be a string in {terms_path}")

    terms = _parse_official_terms(raw_terms)
    if not terms:
        raise ValueError(f"No official terms found in {terms_path}")
    return terms


_OFFICIAL_TERMS = _load_official_terms()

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
        self.official_terms: Set[str] = set()
        self.protected_words: Set[str] = set()

    def clear(self):
        self.fio.clear(); self.toponyms.clear(); self.organizations.clear()
        self.fio_surnames.clear(); self.toponym_tokens.clear(); self.org_tokens.clear()
        self.official_terms.clear()
        self.protected_words.clear()


DICTS = EntityDicts()


def _normalize(s: str) -> str:
    s = s.lower().replace("ё", "е")
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", " ", s).strip()

def _norm_case(s: str) -> str:
    s = s.replace("ё", "е").replace("Ё", "Е")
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


def _official_word_distance_at_most(actual: str, expected: str) -> bool:
    limit = 1 if max(len(actual), len(expected)) < 8 else 2
    if abs(len(actual) - len(expected)) > limit:
        return False

    previous_previous = None
    previous = list(range(len(expected) + 1))
    for row, actual_char in enumerate(actual, 1):
        current = [row] + [limit + 1] * len(expected)
        for column, expected_char in enumerate(expected, 1):
            current[column] = min(
                previous[column] + 1,
                current[column - 1] + 1,
                previous[column - 1] + (actual_char != expected_char),
            )
            if (
                previous_previous is not None
                and row > 1
                and column > 1
                and actual_char == expected[column - 2]
                and actual[row - 2] == expected_char
            ):
                current[column] = min(
                    current[column],
                    previous_previous[column - 2] + 1,
                )
        if min(current) > limit:
            return False
        previous_previous, previous = previous, current
    return previous[-1] <= limit


def _official_phrase_words(phrase: str) -> Tuple[str, ...]:
    return tuple(
        _normalize(match.group())
        for match in _TERM_WORD_PATTERN.finditer(phrase)
    )


_OFFICIAL_PHRASES_BY_LENGTH: Dict[int, List[Tuple[str, Tuple[str, ...]]]] = {}
for _term in _OFFICIAL_TERMS:
    _term_words = _official_phrase_words(_term)
    if len(_term_words) > 1:
        _OFFICIAL_PHRASES_BY_LENGTH.setdefault(len(_term_words), []).append(
            (_term, _term_words)
        )

_EXACT_OFFICIAL_PHRASES_BY_LENGTH: Dict[int, Set[Tuple[str, ...]]] = {
    length: {words for _, words in phrases}
    for length, phrases in _OFFICIAL_PHRASES_BY_LENGTH.items()
}
_OFFICIAL_PHRASE_ANCHORS_BY_LENGTH: Dict[
    int, Dict[str, List[Tuple[str, Tuple[str, ...]]]]
] = {}
for _length, _phrases in _OFFICIAL_PHRASES_BY_LENGTH.items():
    anchors: Dict[str, List[Tuple[str, Tuple[str, ...]]]] = {}
    for _phrase, _words in _phrases:
        for _word in set(_words):
            anchors.setdefault(_word, []).append((_phrase, _words))
    _OFFICIAL_PHRASE_ANCHORS_BY_LENGTH[_length] = anchors


def _inflected_forms(name: str) -> Set[str]:
    m = re.match(r"^(.*?)([\w\-]+)$", name)
    if not m:
        return {name}
    head, tail = m.group(1), m.group(2)
    forms = {name}
    cap = tail[:1].isupper()
    for form in _all_forms(tail):          # lower-формы
        if cap:
            form = form[:1].upper() + form[1:]
        forms.add(head + form)
    return forms


def _install_official_terms():
    for term in _OFFICIAL_TERMS:
        DICTS.official_terms.add(_normalize(term))
        for word in re.findall(r"[а-яёa-z0-9]+", term.lower()):
            DICTS.protected_words.update(_all_forms(word))


_install_official_terms()
_spell_ru.word_frequency.load_words(DICTS.protected_words)


def build_dicts(fio_rows, toponym_rows, org_rows):
    DICTS.clear()
    _install_official_terms()

    for row in fio_rows:
        rid, name, short, params = row
        meta = {"id": rid, "name": name, "params": params}
        parts = name.split()
        if parts:
            surname = _norm_case(parts[0])
            DICTS.fio_surnames.setdefault(surname, []).append(name)
            DICTS.protected_words.update(_all_forms(surname))
        keys = {_norm_case(name)}
        if short:
            keys.add(_norm_case(short))
        for k in keys:
            DICTS.fio.setdefault(k, meta)
            for form in _inflected_forms(k):
                DICTS.fio.setdefault(form, meta)

    for row in toponym_rows:
        rid, name, short = row
        meta = {"id": rid, "name": name}
        keys = {_norm_case(name)}
        if short:
            keys.add(_norm_case(short))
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
        keys = {_norm_case(name)}
        if short:
            keys.add(_norm_case(short))
        if slang:
            for piece in slang.split(","):
                piece = piece.strip()
                if piece:
                    keys.add(_norm_case(piece))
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

    # ключи уже в lower (из _normalize), но на всякий случай
    normed: Dict[str, dict] = {
        _norm_pos_preserving(k).lower(): v for k, v in keys.items() if k
    }
    if not normed:
        return

    alt = "|".join(re.escape(k) for k in sorted(normed, key=len, reverse=True))
    pattern = re.compile(r"(?<!\w)(" + alt + r")(?!\w)", re.IGNORECASE)

    for match in pattern.finditer(search_text):
        matched_text = match.group(1)          # как в тексте
        key = matched_text.lower()             # для поиска в normed
        meta = normed.get(key)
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


def _find_official_phrase_errors(text: str) -> List[dict]:
    text_words = list(_TERM_WORD_PATTERN.finditer(text))
    normalized_words = [_normalize(match.group()) for match in text_words]
    exact_spans = set()

    for start in range(len(text_words)):
        for length, exact_phrases in _EXACT_OFFICIAL_PHRASES_BY_LENGTH.items():
            end = start + length
            if end > len(text_words):
                continue
            char_start = text_words[start].start()
            char_stop = text_words[end - 1].end()
            if "\n" in text[char_start:char_stop]:
                continue
            if tuple(normalized_words[start:end]) in exact_phrases:
                exact_spans.add((start, end))

    errors_by_span: Dict[Tuple[int, int], dict] = {}
    for start in range(len(text_words)):
        for length in _OFFICIAL_PHRASES_BY_LENGTH:
            end = start + length
            if end > len(text_words):
                continue
            if (start, end) in exact_spans:
                continue
            if any(
                exact_start < end and start < exact_end
                for exact_start, exact_end in exact_spans
            ):
                continue

            char_start = text_words[start].start()
            char_stop = text_words[end - 1].end()
            if "\n" in text[char_start:char_stop]:
                continue

            phrase_words = tuple(normalized_words[start:end])
            candidates = {}
            for word in phrase_words:
                for candidate in _OFFICIAL_PHRASE_ANCHORS_BY_LENGTH[length].get(word, ()):
                    candidates[candidate] = None

            for term, term_words in candidates:
                differing_indexes = [
                    index
                    for index, (actual, expected) in enumerate(zip(phrase_words, term_words))
                    if actual != expected
                ]
                if len(differing_indexes) != 1:
                    continue

                differing_index = differing_indexes[0]
                actual = phrase_words[differing_index]
                expected = term_words[differing_index]
                if len(actual) < 3 or len(expected) < 3:
                    continue
                if not _official_word_distance_at_most(actual, expected):
                    continue

                span = (char_start, char_stop)
                error = errors_by_span.setdefault(span, {
                    "word": text[char_start:char_stop],
                    "position": char_start,
                    "stop": char_stop,
                    "suggestions": [],
                })
                if term not in error["suggestions"]:
                    error["suggestions"].append(term)

    errors = sorted(
        errors_by_span.values(),
        key=lambda error: (error["position"], -(error["stop"] - error["position"])),
    )
    selected = []
    for error in errors:
        if any(
            error["position"] < existing["stop"]
            and existing["position"] < error["stop"]
            for existing in selected
        ):
            continue
        selected.append(error)
    return selected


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
    phrase_errors = _find_official_phrase_errors(text)

    dict_entities = find_entities_in_text(text)
    ner_entities = find_named_entities(text)
    entities = _merge_entities(dict_entities, ner_entities)

    protected: Set[int] = set()
    for entity in entities:
        protected.update(range(entity["span"][0], entity["span"][1]))

    token_results = []
    misspelled = []
    phrase_index = 0
    emitted_phrases = set()

    for tok in tokens:
        while (
            phrase_index < len(phrase_errors)
            and phrase_errors[phrase_index]["stop"] <= tok.start
        ):
            phrase_index += 1
        if phrase_index < len(phrase_errors):
            phrase_error = phrase_errors[phrase_index]
            if tok.start < phrase_error["stop"] and tok.stop > phrase_error["position"]:
                span = (phrase_error["position"], phrase_error["stop"])
                if span not in emitted_phrases:
                    phrase_text = phrase_error["word"]
                    suggestions = phrase_error["suggestions"][:5]
                    token_results.append({
                        "text": phrase_text,
                        "lemma": _normalize(phrase_text),
                        "pos": "PHRASE",
                        "ok": False,
                        "start": phrase_error["position"],
                        "stop": phrase_error["stop"],
                        "suggestions": suggestions,
                    })
                    misspelled.append({
                        "word": phrase_text,
                        "position": phrase_error["position"],
                        "stop": phrase_error["stop"],
                        "suggestions": suggestions,
                    })
                    emitted_phrases.add(span)
                continue

        word = tok.text
        suggestions = []
        if all(i in protected for i in range(tok.start, tok.stop)):
            ok = True
        else:
            ok = is_known_word(word)
            if not ok:
                sugg = _spell_ru.candidates(word) or set()
                suggestions = _match_case(word, sorted(sugg))[:5]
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
        "position_errors": [],
        "time_sec": round(elapsed, 3),
    }


def _match_case(source: str, variants: List[str]) -> List[str]:
    """Приводит варианты к регистру исходного слова (по словам)."""
    if not source:
        return variants

    def _apply(v: str) -> str:
        if not v:
            return v
        if source.isupper():
            return v.upper()
        if source[:1].isupper() and source[1:].islower():
            return v[:1].upper() + v[1:]
        return v

    # если варианты многословные — применяем к каждому слову
    return [" ".join(_apply(part) for part in v.split(" ")) for v in variants]