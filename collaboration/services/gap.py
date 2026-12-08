"""Role-based skill gap analysis and the offline learning roadmap."""
from collaboration.models import StudentSkill

from .skill_catalog import DEFAULT_RESOURCE, LEVEL_VALUE, RESOURCE_CATALOG, ROLE_REQUIREMENTS


def analyse_role(student, role):
    requirements = ROLE_REQUIREMENTS.get(role)
    if not requirements:
        return None
    held = {row.skill.name: row.level for row in StudentSkill.objects.filter(student=student)}
    have, improve, missing = [], [], []
    for skill, needed in requirements.items():
        level = held.get(skill)
        if level is None:
            missing.append({"name": skill, "need": needed})
        elif LEVEL_VALUE[level] >= LEVEL_VALUE[needed]:
            have.append({"name": skill, "level": level, "need": needed})
        else:
            improve.append({"name": skill, "level": level, "need": needed})
    total = len(requirements)
    return {
        "role": role, "have": have, "improve": improve, "missing": missing,
        "readiness": round(len(have) / total * 100) if total else 0,
    }


def build_roadmap(analysis):
    """Ordered steps (foundational skills first, following the role catalogue order)."""
    order = list(ROLE_REQUIREMENTS[analysis["role"]].keys())
    todo = {item["name"]: ("Learn" if item in analysis["missing"] else "Improve", item["need"])
            for item in analysis["missing"] + analysis["improve"]}
    steps = []
    for skill in order:
        if skill in todo:
            action, need = todo[skill]
            title, kind, hours, url = (RESOURCE_CATALOG.get(skill) or [DEFAULT_RESOURCE])[0]
            steps.append({"skill": skill, "action": action, "target_level": need,
                          "resource": title, "kind": kind, "hours": hours, "url": url})
    return steps
