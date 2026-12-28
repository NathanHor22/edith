"""Conservative moderator-only matching for completed transcripts."""
import hashlib
import math
import re
import unicodedata
from collections import Counter

from .rojak import key

# Require the same number spelling, sign, unit, and qualifiers. A conservative
# mismatch is preferable to treating an uncertain amount as equivalent.
_QUANTITY = re.compile(
    r"(?:rm|myr|sgd|usd|[$€£¥])?\s*[+\-−]?\s*\d+(?:[.,:/-]\d+)*"
    r"(?:\s*(?:%|percent\b|per cent\b|ringgit\b|sen\b|dollars?\b|k\b|million\b|thousand\b"
    r"|[a-z]+\b))?"
    r"|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
    r"sixty|seventy|eighty|ninety|hundred|thousand|million|billion|half|quarter|double|"
    r"kosong|satu|dua|tiga|empat|lima|enam|tujuh|lapan|sembilan|sepuluh|sebelas|belas|"
    r"puluh|ratus|ribu|juta|bilion|setengah|separuh)\b"
    r"|[零〇一二两三四五六七八九十百千万亿点半]+"
)
_CONTRAST = re.compile(
    r"\b(?:no|not|never|without|cannot|cant|[a-z]+n't|tak|tidak|bukan|jangan|belum|"
    r"tiada|kurang|lebih|turun|naik|tambah|tolak|sebelum|selepas|"
    r"before|after|earlier|later|less|more|between|minimum|maximum|at least|at most|"
    r"minus|plus|negative|positive|except|only|instead of|versus|vs|all|none|"
    r"above|below|under|over|"
    r"increas\w*|decreas\w*|rais\w*|lower\w*|reduc\w*|shorten\w*|"
    r"enabl\w*|disabl\w*|allow\w*|den\w*|block\w*|unblock\w*|"
    r"accept\w*|reject\w*|approv\w*|disapprov\w*|includ\w*|exclud\w*|"
    r"open\w*|clos\w*|start\w*|stop\w*|add\w*|remov\w*|"
    r"buy\w*|sell\w*|safe\w*|unsafe\w*|on|off)\b"
    r"|[<>≤≥]|不要|不是|不能|没有|没|无|不|增加|减少|提价|降价|至少|至多|之前|之后|打开|关闭"
)
_STOP = set("a an and are be can could do does for how i in is it much of our please should "
            "the this to us we what which will would you your boleh kita nak tu yang untuk".split())
_ALIASES = {"badges": "badge", "charging": "charge", "costs": "cost", "fees": "cost",
            "questions": "question", "tickets": "ticket", "prices": "cost",
            "price": "cost", "fee": "cost", "wifi": "wireless", "synching": "sync",
            "synchronise": "sync", "synchronize": "sync", "runtime": "battery-life"}
_WORDS = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*", re.UNICODE)


def _normalized(text):
    return unicodedata.normalize("NFKC", text).casefold().replace("’", "'")


def _signature(pattern, text):
    return tuple(" ".join(match.split()) for match in pattern.findall(text))


def compatible_question(question, representative):
    left, right = map(_normalized, (question, representative))
    return all(_signature(pattern, left) == _signature(pattern, right)
               for pattern in (_QUANTITY, _CONTRAST))


def _terms(text):
    text = _normalized(text).replace("battery life", "battery-life").replace("wi-fi", "wifi")
    return Counter(_ALIASES.get(word, word) for word in _WORDS.findall(text) if word not in _STOP)


def _lexical_similarity(question, representative):
    if key(question) == key(representative):
        return 1.0
    left, right = map(_terms, (question, representative))
    shared = (left & right).total()
    if shared < 3:
        return 0.0
    return 2 * shared / (left.total() + right.total())


def _unit_vector(vector):
    values = tuple(vector)
    norm = math.hypot(*values)
    if not math.isfinite(norm) or not norm:
        return ()
    return tuple(value / norm for value in values)


def suggest_group(embed, question, candidates, minimum_similarity):
    vector = _unit_vector(embed(question)) if embed else None
    if vector == ():
        return None
    best = None
    for group, representative in candidates.items():
        if not compatible_question(question, representative):
            continue
        if vector is None:
            similarity = _lexical_similarity(question, representative)
        else:
            other = _unit_vector(embed(representative))
            if len(other) != len(vector):
                continue
            similarity = max(-1.0, min(1.0, math.fsum(a * b for a, b in zip(vector, other))))
        if similarity >= minimum_similarity and (best is None or similarity > best["similarity"]):
            best = {"group": group, "representative": representative, "similarity": similarity}
    return best


def wording_group(text):
    return "q_" + hashlib.sha256(key(unicodedata.normalize("NFC", text)).encode()).hexdigest()


def question_group(device, question):
    return "single_" + hashlib.sha256(f"{device}/{question}".encode()).hexdigest()


def group_representatives(rows):
    """Prefer the question that created a group, regardless of arrival order."""
    groups = {}
    for row in rows:
        group, text = row["group_id"], row["approved_text"]
        root = bool(group and (group == wording_group(text)
                               or group == question_group(row["device"], row["id"])))
        previous, count, has_root = groups.get(group, (text, 0, False))
        groups[group] = (text if root and not has_root else previous, count + 1, root or has_root)
    return {group: (text, count) for group, (text, count, _) in groups.items()}
