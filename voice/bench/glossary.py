"""Offline retrieval experiment. No model prompt, text replacement or publication."""
from collections import defaultdict
from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class Term:
    event: str
    session: str
    spelling: str
    source: str
    aliases: tuple[str, ...]


def tokens(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    # Keep punctuation and numbers. Splitting Han characters supports unspaced text.
    return tuple(re.findall(r"\w+|[^\s\w]", re.sub(r"([\u3400-\u9fff])", r" \1 ", text)))


def retrieve(terms, event, session, draft):
    """Return up to three sourced spelling hints for an operator to investigate."""
    if not event or not session:
        return []
    index = defaultdict(set)
    for term in terms:
        if (term.event, term.session) != (event, session):
            continue
        if not term.source.strip() or not term.spelling.strip():
            continue
        for alias in (term.spelling, *term.aliases):
            key = tokens(alias)
            if key and any(c.isalpha() for c in alias):
                index[key].add(term)
    words = tokens(draft)
    lengths = sorted({len(key) for key in index}, reverse=True)
    matches = []
    pos = 0
    while pos < len(words) and len(matches) < 3:
        for size in lengths:
            phrase = words[pos:pos + size]
            if len(phrase) != size or phrase not in index:
                continue
            options = index[phrase]
            if len(options) == 1:
                term, = options
                if term not in matches and tokens(term.spelling) != phrase:
                    matches.append(term)
            pos += size
            break
        else:
            pos += 1
    return matches
