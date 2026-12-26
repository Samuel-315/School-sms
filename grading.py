"""Pure grading logic: remarks, totals and positions. No web code here."""

DEFAULT_SUBJECTS = ["English Language", "Mathematics", "Science", "Creative Arts",
                    "History", "R.M.E", "Computing", "Ghanaian Language", "French"]
# One band per line: "from-to,Remark". The teacher can edit these for each class.
DEFAULT_BANDS = "80-100,Advance\n70-79,Proficient\n61-69,Developing\n0-60,Beginning"


def parse_bands(text):
    bands = []
    for line in (text or "").splitlines():
        try:
            rng, remark = line.split(",", 1)
            lo, hi = rng.split("-", 1)
            bands.append((int(lo), int(hi), remark.strip()))
        except ValueError:
            continue
    return bands


def remark_for(bands, score):
    s = int(score + 0.5)
    for lo, hi, remark in bands:
        if lo <= s <= hi:
            return remark
    return ""


def ordinal(n):
    if n is None:
        return ""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def pretty_date(s):
    """'2026-12-17' -> '17th December, 2026'. Anything else is returned unchanged."""
    import datetime
    import re
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    if not m:
        return s or ""
    y, mo, d = map(int, m.groups())
    try:
        return f"{ordinal(d)} {datetime.date(y, mo, d).strftime('%B')}, {y}"
    except ValueError:
        return s


def rank(values):
    """values: {key: number}. Highest gets 1. Equal numbers share a position."""
    ordered = sorted(values.values(), reverse=True)
    return {k: ordered.index(v) + 1 for k, v in values.items()}


def build_results(cls, students, subjects, scores):
    """scores: {(student_id, subject_id): (class_score, exam_score)}.
    Returns one dict per student with subject rows, totals and positions."""
    bands = parse_bands(cls["bands"])
    sub_rank = {}
    for sub in subjects:
        totals = {}
        for st in students:
            c, e = scores.get((st["id"], sub["id"]), (None, None))
            if c is not None or e is not None:
                totals[st["id"]] = (c or 0) + (e or 0)
        sub_rank[sub["id"]] = rank(totals)

    results = []
    for st in students:
        rows, ct, et = [], 0, 0
        for sub in subjects:
            c, e = scores.get((st["id"], sub["id"]), (None, None))
            has = c is not None or e is not None
            total = (c or 0) + (e or 0)
            ct += c or 0
            et += e or 0
            rows.append({"subject": sub["name"], "class": c, "exam": e,
                         "total": total if has else None,
                         "pos": sub_rank[sub["id"]].get(st["id"]),
                         "remark": remark_for(bands, total * 100 / (cls["class_max"] + cls["exam_max"])) if has else ""})
        results.append({"student": st, "rows": rows, "class_total": ct,
                        "exam_total": et, "total": ct + et})
    overall = rank({r["student"]["id"]: r["total"] for r in results})
    for r in results:
        r["position"] = overall[r["student"]["id"]]
    return results
