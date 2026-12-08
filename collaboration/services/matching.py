"""Hard eligibility (pass/fail) is checked separately from skill compatibility (score).

Match Score = (sum(w_i * s_i) / sum(w_i)) * 100
 s_i = 1 if the student's level meets the opening's minimum proficiency,
       a fraction (own level / required level) if the skill is held at a lower level,
       0 if the skill is missing.
The score is advisory: it never rejects a candidate automatically."""
from collaboration.models import StudentSkill

from .skill_catalog import LEVEL_VALUE


def evaluate_match(student, opportunity):
    held = {row.skill_id: row.level for row in StudentSkill.objects.filter(student=student)}
    required = list(opportunity.required_skills.all())
    weights = {str(k).lower(): v for k, v in opportunity.weights.items()}
    needed_level = opportunity.min_proficiency or "Beginner"
    needed_value = LEVEL_VALUE.get(needed_level, 1)

    matched, weaker, missing = [], [], []
    total_weight = 0
    gained = 0.0
    for skill in required:
        try:
            weight = max(1, min(5, int(weights.get(skill.name.lower(), 1))))
        except (TypeError, ValueError):
            weight = 1
        total_weight += weight
        level = held.get(skill.pk)
        if level is None:
            missing.append(skill.name)
            continue
        value = min(LEVEL_VALUE.get(level, 1) / needed_value, 1.0)
        gained += weight * value
        if value >= 1:
            matched.append(skill.name)
        else:
            weaker.append({"name": skill.name, "have": level, "need": needed_level})

    percent = round((gained / total_weight) * 100) if total_weight else 0
    return {
        "has_requirements": bool(required),
        "percent": percent,
        "matched": matched,
        "weaker": weaker,
        "missing": missing,
        "min_level": needed_level,
    }


def check_eligibility(profile, opportunity):
    """Return {'eligible': bool, 'checks': [(label, passed, message)]} for hard criteria."""
    checks = []

    checks.append(("Opening status", opportunity.is_open,
                   "Open for applications." if opportunity.is_open else f"This opening is not accepting applications ({opportunity.state_label.lower()})."))

    if opportunity.deadline:
        checks.append(("Deadline", not opportunity.is_expired,
                       f"Apply before {opportunity.deadline:%d %b %Y}." if not opportunity.is_expired else "The deadline has passed."))

    if opportunity.min_cgpa is not None:
        if profile.cgpa is None:
            checks.append(("CGPA", False, f"Minimum CGPA {opportunity.min_cgpa} required - add your CGPA in your profile."))
        else:
            ok = profile.cgpa >= opportunity.min_cgpa
            checks.append(("CGPA", ok, f"Your CGPA {profile.cgpa} vs minimum {opportunity.min_cgpa}."))

    if opportunity.branch_list:
        listed = ", ".join(b.upper() for b in opportunity.branch_list)
        if not profile.branch:
            checks.append(("Branch", False, f"Eligible branches: {listed} - add your branch in your profile."))
        else:
            ok = profile.branch.strip().lower() in opportunity.branch_list
            checks.append(("Branch", ok, f"Your branch {profile.branch} vs eligible: {listed}."))

    if opportunity.year_list:
        listed = ", ".join(str(y) for y in opportunity.year_list)
        if not profile.graduation_year:
            checks.append(("Graduation year", False, f"Eligible batches: {listed} - add your graduation year."))
        else:
            ok = profile.graduation_year in opportunity.year_list
            checks.append(("Graduation year", ok, f"Your batch {profile.graduation_year} vs eligible: {listed}."))

    return {"eligible": all(ok for _l, ok, _m in checks), "checks": checks}
