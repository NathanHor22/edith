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
OFFER = re.compile(
    r"\b(?:offers?|provides?|speciali[sz]es? in|can (?:supply|provide|build|introduce|help)|"
    r"menawarkan|boleh (?:bekalkan|bantu|buat))\b|提供|可以帮", re.I)
WHEN = re.compile(
    r"\b(?:(?:next|this) (?:week|month)|today|tonight|tomorrow(?: morning)?|"
    r"(?:next |this )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
    r"esok(?: pagi)?|hari ini|minggu depan|isnin|selasa|rabu|khamis|jumaat|sabtu|ahad)\b"
    r"|明天|今天|下周[一二三四五六日]?", re.I)
UNSURE = re.compile(
    r"\b(?:not|never|no|maybe|if|might|perhaps|unless|cancelled|canceled|"
    r"bukan|jangan|tak|tidak|mungkin|kalau|batal)\b"
    r"|n['’]t\b|不要|不用|可能|别|不需要|不会|取消", re.I)


def highlights(text):
    """Keep clauses and timing verbatim. Unclear speech stays in the original note."""
    results = []
    for clause in re.split(r"(?<=[.!?。！？;])\s*|\n+", text):
        clause = clause.strip()
        if not clause or UNSURE.search(clause) or clause.endswith(("?", "？")):
            continue
        action = ACTION.search(clause)
        commitment = COMMIT.search(clause)
        if commitment and not re.search(r"\b(?:said|says|thought|asked|kata)\b|他说|她说",
                                        clause[:commitment.start()], re.I):
            kind = "promise"
        elif action and (action.start() == 0 or re.search(
                r"(?:\bplease|\bremind me to|\btolong|[,，:])\s*$", clause[:action.start()], re.I)):
            kind = "follow_up"
        elif NEED.search(clause):
            kind = "opportunity"
        elif OFFER.search(clause):
            kind = "offer"
        else:
            continue
        item = {"kind": kind, "words": clause}
        times = WHEN.findall(clause)
        if len(times) == 1 and kind != "opportunity":
            item["when"] = times[0]
        results.append(item)
    return results


def related_topics(profile, signal):
    """Match whole, explicitly listed phrases from the wearer's own registration."""
    field = {"opportunity": "offers", "offer": "needs"}.get(signal["kind"])
    if not field:
        return []
    topics = re.split(r"[,;\n]", profile.get(field, ""))
    return [topic for part in topics if len(topic := part.strip()) >= 3
            and re.search(r"(?<!\w)" + re.escape(topic) + r"(?!\w)", signal["words"], re.I)]


def business_brief(entries, profile):
    """Group by revalidated event identity, keeping uncertain notes separate."""
    groups, unlinked = {}, []
    for person, note in entries:
        if person is None:
            unlinked.append(note["text"])
            continue
        group = groups.setdefault(person.key, dict(
            name=person.name, company=person.company, notes=0,
            actions=[], context=[], related_topics=[], other_notes=[]))
        group["notes"] += 1
        if not note.get("highlights") and note["text"] not in group["other_notes"]:
            group["other_notes"].append(note["text"])
        for signal in note.get("highlights", []):
            action = signal["kind"] in ("promise", "follow_up")
            bucket = group["actions" if action else "context"]
            if signal not in bucket:
                bucket.append(signal)
            for topic in related_topics(profile, signal):
                if topic not in group["related_topics"]:
                    group["related_topics"].append(topic)

    def priority(group):
        if any(a["kind"] == "promise" for a in group["actions"]):
            return 0
        return 1 if group["actions"] else 2

    for group in groups.values():
        group["actions"].sort(key=lambda a: a["kind"] != "promise")
        if not group["actions"] and group["context"]:
            group["suggestion"] = (
                "Ask what a successful trial would look like."
                if any(c["kind"] == "opportunity" for c in group["context"])
                else "Ask for an example of similar work and what it involved.")
    return {"people": sorted(groups.values(), key=priority), "unlinked": unlinked}
