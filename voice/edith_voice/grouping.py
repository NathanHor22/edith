import math


def _unit_vector(vector):
    values = tuple(vector)
    norm = math.hypot(*values)
    if not math.isfinite(norm) or not norm:
        return ()
    return tuple(value / norm for value in values)


def suggest_group(embed, question, candidates, minimum_similarity):
    vector = _unit_vector(embed(question))
    if not vector:
        return None
    best = None
    for group, representative in candidates.items():
        other = _unit_vector(embed(representative))
        if len(other) != len(vector):
            continue
        similarity = max(-1.0, min(1.0, math.fsum(a * b for a, b in zip(vector, other))))
        if similarity >= minimum_similarity and (best is None or similarity > best["similarity"]):
            best = {"group": group, "representative": representative, "similarity": similarity}
    return best
