"""Synthetic 500-person rehearsal with consent and schedule variation."""

from .compiler import ROLES, TOPICS


def rehearsal_event():
    topics = tuple(TOPICS)
    roles = tuple(ROLES)
    attendees = []
    for index in range(500):
        group = index % len(topics)
        offer = topics[group]
        want = topics[(group + (1 if index % 2 else -1)) % len(topics)]
        attendees.append({
            "id": f"a-a{index:05x}",
            "role": roles[index % len(roles)],
            "enabled": index % 25 != 0,
            "availability": ["midday", "morning" if index % 2 else "afternoon"],
            "offers": [offer],
            "wants": [want],
            "strategy": [topics[index % 3]],
            "sells": [offer],
            "buys": [want],
            "skills": [offer],
            "needs_skills": [want],
            "interests": [topics[(group + 3) % len(topics)]],
            "objectives": [topics[index % 5]],
        })
    speakers = [{
        "id": f"s-a{index:05x}",
        "role": "operator",
        "enabled": True,
        "availability": ["midday"],
        "offers": [topic, topics[(index + 1) % len(topics)]],
    } for index, topic in enumerate(topics)]
    return {"event_id": "e-a00001", "attendees": attendees, "speakers": speakers}
