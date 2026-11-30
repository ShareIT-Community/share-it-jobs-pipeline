import re

# Function words are the cheapest reliable signal; tech terms are English in both languages.
_ES = {
    "de",
    "la",
    "el",
    "en",
    "y",
    "con",
    "para",
    "que",
    "los",
    "las",
    "del",
    "una",
    "por",
    "experiencia",
    "buscamos",
    "conocimientos",
    "años",
    "trabajo",
    "equipo",
}
_EN = {
    "the",
    "and",
    "with",
    "for",
    "of",
    "to",
    "you",
    "our",
    "in",
    "is",
    "are",
    "we",
    "experience",
    "years",
    "team",
    "work",
    "skills",
}
_WORD = re.compile(r"[a-záéíóúñü]+")


def _counts(text: str) -> tuple[int, int]:
    words = _WORD.findall(text.lower())
    return sum(w in _ES for w in words), sum(w in _EN for w in words)


def detect_language(text: str) -> str:
    """'es' or 'en' from the text itself; ties go to English."""
    es, en = _counts(text)
    return "es" if es > en else "en"


def is_english(text: str) -> bool:
    """True only when English function words outnumber Spanish ones; ties are not English."""
    es, en = _counts(text)
    return en > es
