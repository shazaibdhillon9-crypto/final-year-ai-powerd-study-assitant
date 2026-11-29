def student_clo(items):
    """Items contain earned, available and contribution weight."""
    total = sum(i["available"] * i["weight"] for i in items)
    if not total: return None
    return 100 * sum(i["earned"] * i["weight"] for i in items) / total

def course_clo(values, threshold=60):
    if not values: return None
    return 100 * sum(v is not None and v >= threshold for v in values) / len(values)

def plo(values):
    total = sum(w for v,w in values if v is not None)
    return sum(v*w for v,w in values if v is not None)/total if total else None
