"""Offline Edith profile validation, ranking and introduction compilation."""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
import re

TOPICS = {
    "customer-interviews": "customer interviews",
    "pricing-tests": "pricing experiments",
    "pilot-design": "pilot design",
    "partner-outreach": "partner outreach",
    "sales-handoffs": "sales handoffs",
    "retention-metrics": "retention metrics",
    "prototype-testing": "prototype testing",
    "accessibility-reviews": "accessibility reviews",
    "supply-planning": "supply planning",
    "onboarding": "customer onboarding",
    "measurement-plans": "measurement plans",
    "procurement": "procurement",
}
ROLES = {
    "founder": "Founder",
    "product": "Product lead",
    "engineer": "Engineer",
    "operator": "Operations lead",
    "researcher": "Researcher",
    "buyer": "Buyer",
}
FIELDS = ("offers", "wants", "strategy", "sells", "buys", "skills", "needs_skills",
          "interests", "objectives")
SLOTS = frozenset({"opening", "morning", "midday", "afternoon", "closing"})
SYMBOLS = ("circle", "triangle", "square", "diamond", "star")
# Weight, viewer evidence, other person's evidence.
SIGNALS = (
    (30, "wants", "offers"),
    (20, "strategy", "strategy"),
    (15, "buys", "sells"),
    (15, "needs_skills", "skills"),
    (10, "availability", "availability"),
    (5, "interests", "interests"),
    (5, "objectives", "objectives"),
    # Inverse evidence only fills a missing peer direction, never a bonus.
    (15, "offers", "wants"),
    (10, "sells", "buys"),
    (10, "skills", "needs_skills"),
)
STARTERS = {
    "wants": "Ask how they approach {topic}, then explain what you need.",
    "strategy": "Compare your approaches to {topic}. What would each of you test first?",
    "buys": "Ask what their work on {topic} covers and explain what you are looking for.",
    "needs_skills": "Ask what they check first when working on {topic}.",
    "interests": "Ask what they have learned about {topic} recently.",
    "objectives": "Ask what progress on {topic} would look like for them.",
    "offers": "Ask where they need help with {topic}.",
    "sells": "Ask what matters when they choose a supplier for {topic}.",
    "skills": "Offer to explain how you work on {topic}.",
}


class InputError(ValueError):
    """An input problem whose message is safe to log."""


@dataclass(frozen=True)
class Profile:
    id: str
    role: str
    enabled: bool
    allow_profile_adapter: bool
    signals: dict[str, frozenset[str]]


def public_id(value, prefix):
    pattern = prefix + r"-[a-f][0-9a-f]{5}"
    if prefix in ("a", "e"):
        pattern += r"|[0-9a-f]{32}"
    if prefix == "e":
        pattern += r"|[a-z0-9][a-z0-9-]{2,63}"
    if type(value) is not str or not re.fullmatch(pattern, value):
        raise InputError("Invalid opaque ID")
    return value


def keys(record, allowed, required):
    if type(record) is not dict or record.keys() - allowed or required - record.keys():
        raise InputError("Unexpected or missing record fields")


def choices(value, vocabulary):
    if type(value) is not list or len(value) > 8:
        raise InputError("Invalid choice list")
    if any(type(item) is not str or item not in vocabulary for item in value):
        raise InputError("Choice outside approved vocabulary")
    if len(set(value)) != len(value):
        raise InputError("Duplicate choice")
    return frozenset(value)


def profiles(records, *, speaker=False):
    if type(records) is not list or len(records) > (100 if speaker else 500):
        raise InputError("Invalid roster size")
    prefix = "s" if speaker else "a"
    required = {"id", "role", "enabled", "availability"}
    allowed = required | set(FIELDS)
    if not speaker:
        allowed.update({"allow_profile_adapter", "topic_text"})
    by_id = {}
    for index, record in enumerate(records, 1):
        try:
            keys(record, allowed, required)
            identifier = public_id(record["id"], prefix)
            if identifier in by_id:
                raise InputError("Duplicate ID")
            role = record["role"]
            if type(role) is not str or role not in ROLES or type(record["enabled"]) is not bool:
                raise InputError("Invalid role or consent")
            allow_adapter = record.get("allow_profile_adapter", False)
            if type(allow_adapter) is not bool:
                raise InputError("Invalid profile adapter consent")
            signals = {field: choices(record.get(field, []), TOPICS) for field in FIELDS}
            # Local field-specific descriptions. Never forward the raw words
            # to the optional adapter or use them as generated card copy.
            descriptions = record.get("topic_text", {})
            if type(descriptions) is not dict or not set(descriptions) <= set(FIELDS):
                raise InputError("Invalid description fields")
            for field, description in descriptions.items():
                if type(description) is not str or len(description) > 500:
                    raise InputError("Invalid description")
                if not record["enabled"] or signals[field]:
                    continue
                for clause in re.split(r"[.;!?\n]", description.lower()):
                    if re.search(r"\b(no|not|never|without|avoid|don'?t)\b", clause):
                        continue
                    words = " " + re.sub(r"[^a-z0-9]+", " ", clause) + " "
                    signals[field] |= frozenset(key for key, name in TOPICS.items()
                        if any(f" {term} " in words for term in (name, key.replace("-", " "))))
            signals["availability"] = choices(record["availability"], SLOTS)
            by_id[identifier] = Profile(identifier, role, record["enabled"], allow_adapter, signals)
        except InputError as error:
            kind = "Speaker" if speaker else "Attendee"
            raise InputError(f"{kind} row {index}. {error}") from None
    return [by_id[identifier] for identifier in sorted(by_id)]


def direction(viewer, other, availability, *, peers=True):
    score = 10
    evidence = []
    for weight, own, peer in SIGNALS:
        if own == "availability":
            continue
        if own in ("offers", "sells", "skills") and (not peers or evidence):
            continue
        shared = viewer.signals[own] & other.signals[peer]
        if shared:
            score += weight
            evidence.append((own, peer, min(shared)))
    return score, evidence + [("availability", "availability", min(availability))]


def card(profile):
    return {
        "id": profile.id,
        "role": ROLES[profile.role],
        "offers": sorted(profile.signals["offers"]),
        "wants": sorted(profile.signals["wants"]),
    }


def introduction(other, score, evidence):
    strongest = evidence[0]
    return {
        **card(other),
        "score": score,
        "evidence": [
            {"own_field": own, "other_field": peer, "value": value}
            for own, peer, value in evidence
        ],
        "starter": STARTERS[strongest[0]].format(topic=TOPICS[strongest[2]]),
    }


def compile_event(event, *, profile_transport=None, peer_limit=10):
    if type(peer_limit) is not int or not 1 <= peer_limit <= 10:
        raise InputError("Invalid peer limit")
    required = {"event_id", "attendees", "speakers"}
    keys(event, required, required)
    event_id = public_id(event["event_id"], "e")
    attendees = profiles(event["attendees"])
    speakers = profiles(event["speakers"], speaker=True)
    if profile_transport is not None:
        from .adapter import adapt_profile

        attendees = [adapt_profile(profile, profile_transport) for profile in attendees]

    packages = {profile.id: {"attendee_id": profile.id, "peers": [], "speakers": []}
                for profile in attendees}
    eligible = [profile for profile in attendees if profile.enabled and profile.signals["availability"]]
    edges = []
    considered = 0
    for left, right in combinations(eligible, 2):
        overlap = left.signals["availability"] & right.signals["availability"]
        if not overlap:
            continue
        considered += 1
        left_score, _ = direction(left, right, overlap)
        right_score, _ = direction(right, left, overlap)
        if min(left_score, right_score) > 10:
            edges.append((-min(left_score, right_score), -(left_score + right_score), left.id, right.id))
    # Allow at most one new edge per person per round, preferring people with
    # fewer suggestions. Each selected edge consumes capacity on both sides.
    degree = Counter()
    selected = []
    remaining = edges
    for _ in range(peer_limit):
        remaining.sort(key=lambda edge: (degree[edge[2]] + degree[edge[3]], edge))
        used = set()
        deferred = []
        for edge in remaining:
            _, _, left_id, right_id = edge
            if left_id in used or right_id in used:
                deferred.append(edge)
                continue
            if degree[left_id] == peer_limit or degree[right_id] == peer_limit:
                continue
            selected.append((left_id, right_id))
            used.update((left_id, right_id))
            degree.update((left_id, right_id))
        remaining = deferred

    by_id = {profile.id: profile for profile in eligible}
    for index, (left_id, right_id) in enumerate(sorted(selected), 1):
        left, right = by_id[left_id], by_id[right_id]
        pair = {"symbol": SYMBOLS[(index - 1) % len(SYMBOLS)], "code": f"{index:04d}"}
        overlap = left.signals["availability"] & right.signals["availability"]
        for viewer, other in ((left, right), (right, left)):
            score, evidence = direction(viewer, other, overlap)
            packages[viewer.id]["peers"].append({**introduction(other, score, evidence), "pair": pair})

    for viewer in eligible:
        suggestions = []
        for speaker in speakers:
            overlap = viewer.signals["availability"] & speaker.signals["availability"]
            if speaker.enabled and overlap:
                score, evidence = direction(viewer, speaker, overlap, peers=False)
                if score > 10:
                    suggestions.append(introduction(speaker, score, evidence))
        package = packages[viewer.id]
        package["speakers"] = sorted(suggestions, key=lambda entry: (-entry["score"], entry["id"]))[:2]
        package["peers"].sort(key=lambda entry: (-entry["score"], entry["id"]))

    return {
        "schema_version": 1,
        "event_id": event_id,
        "packages": list(packages.values()),
        "stats": {
            "eligible_attendees": len(eligible),
            "eligible_pairs_considered": considered,
            "qualified_pairs": len(edges),
            "selected_pairs": len(selected),
            "peer_count_histogram": dict(sorted(Counter(len(p["peers"]) for p in packages.values()).items())),
        },
    }
