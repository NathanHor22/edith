"""Extract only spoken evidence for the private preview. Never dispatch work."""
import re


ACTION = re.compile(
    r"\b(?:send|share|call|arrange|schedule|book|introduce|email|message|connect|"
    r"follow[ -]?up|set up|hantar|kongsi|hubungi|telefon|atur|jumpa semula)\b"
    r"|发给|发送|联系|约个|跟进", re.I)
COMMIT = re.compile(
    r"\b(?:i|we) (?:promised|agreed|will|said i would|said we would)\b|"
    r"\b(?:i|we)['’]ll\b|\b(?:saya|kami) (?:janji|akan|dah janji)\b|我答应|我会", re.I)
NEED = re.compile(
    r"\b(?:looking for|needs?|seeking|interested in|mencari|tengah cari|perlukan|berminat)\b"
    r"|在找|需要|感兴趣", re.I)
WHEN = re.compile(
    r"\b(?:(?:next|this) (?:week|month)|today|tonight|tomorrow(?: morning)?|"
    r"(?:next |this )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
    r"esok(?: pagi)?|hari ini|minggu depan|isnin|selasa|rabu|khamis|jumaat|sabtu|ahad)\b"
    r"|明天|今天|下周[一二三四五六日]?", re.I)
UNSURE = re.compile(
    r"\b(?:not|never|no|maybe|if|might|perhaps|bukan|jangan|tak|tidak|mungkin|kalau)\b"
    r"|n['’]t\b|不要|不用|可能|别|不需要", re.I)


def highlights(text):
    """Keep clauses and timing verbatim. Unclear speech stays in the original note."""
    results = []
    for clause in re.split(r"(?<=[.!?。！？;])\s*|\n+", text):
        clause = clause.strip()
        if not clause or UNSURE.search(clause) or clause.endswith(("?", "？")):
            continue
        action = ACTION.search(clause)
        commitment = COMMIT.search(clause)
        if commitment:
            kind = "promise"
        elif action and (action.start() == 0 or re.search(
                r"(?:\bplease|\bremind me to|\btolong|[,，:])\s*$", clause[:action.start()], re.I)):
            kind = "follow_up"
        elif NEED.search(clause):
            kind = "opportunity"
        else:
            continue
        item = {"kind": kind, "words": clause}
        times = WHEN.findall(clause)
        if len(times) == 1 and kind != "opportunity":
            item["when"] = times[0]
        results.append(item)
    return results
