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


def detect_language(text: str) -> str:
    """'es' or 'en' from the text itself; ties go to English."""
    words = _WORD.findall(text.lower())
    es = sum(w in _ES for w in words)
    en = sum(w in _EN for w in words)
    return "es" if es > en else "en"
