import re

_WORD = re.compile(r"[A-Za-z0-9_]+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
STOP = {
    "the", "and", "for", "how", "what", "where", "when", "which", "who", "why",
    "does", "did", "this", "that", "with", "from", "into", "code", "please",
    "show", "tell", "about", "can", "you", "are", "was", "has", "have",
}


def split_identifier(token: str) -> list[str]:
    parts: list[str] = []
    for piece in token.split("_"):
        parts.extend(m.lower() for m in _CAMEL.findall(piece))
    return parts


def expand_identifiers(text: str) -> str:
    """Original tokens + unke parts, taaki 'create_order' ya 'createOrder' dono 'order' se mil jaayein."""
    out: list[str] = []
    for tok in _WORD.findall(text):
        out.append(tok.lower())
        parts = split_identifier(tok)
        if len(parts) > 1:
            out.extend(parts)
    return " ".join(out)


def query_terms(question: str, limit: int = 12) -> list[str]:
    terms: list[str] = []
    for tok in _WORD.findall(question):
        for part in split_identifier(tok):
            if len(part) >= 3 and part not in STOP and part not in terms:
                terms.append(part)
    return terms[:limit]


def extract_identifiers(question: str) -> list[str]:
    """Code jaise tokens: snake_case, camelCase, dotted.names."""
    found: list[str] = []
    for tok in _IDENT.findall(question):
        looks_like_code = "_" in tok or "." in tok or re.search(r"[a-z][A-Z]", tok)
        if looks_like_code and tok not in found:
            found.append(tok.strip("."))
    return found