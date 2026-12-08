"""Word-level helpers shared by search, verification and the mock model."""
import re

_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
_STOP = frozenset("""a an and are as at be been but by can could did do does for from had has have how i if in into is it
its me my not of on or our so than that the their them then there these they this to was we were what when where which
who why will with would you your about after all also any over under up out just now use used using get got make made
still yet very some more most much many""".split())


def stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def terms(text: str, drop: frozenset[str] | set[str] = frozenset()) -> set[str]:
    """Content words of a text, stemmed. Numbers are kept: "0.0002" and "15" carry meaning."""
    out = set()
    for token in _TOKEN.findall(text.lower()):
        if token in _STOP or token in drop:
            continue
        if len(token) == 1 and not token.isdigit():
            continue
        out.add(stem(token))
    return out


def squash(text: str) -> str:
    """Lower-case with whitespace folded, for comparing a quote with its source."""
    return " ".join(text.lower().split())


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip(" -*\t") for p in parts if len(p.strip(" -*\t")) >= 12]
