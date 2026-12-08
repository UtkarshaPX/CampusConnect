"""Analytics are always calculated from stored records - never hard-coded.
Aggregation is done in Python so it works the same on any Django database backend."""
from collections import Counter

from django.contrib.auth.models import User

from collaboration.models import (
    Application, ListingReport, Opportunity, StudentSkill, UserProfile,
)

PLACED = ("Selected", "Offer Accepted")


def _bars(counter, limit=8):
    rows = counter.most_common(limit)
    top = rows[0][1] if rows else 0
    return [{"label": label, "value": value, "pct": round(value / top * 100) if top else 0}
            for label, value in rows]


def institution_analytics():
    valid_users = set(User.objects.values_list("pk", flat=True))
    students = [p for p in UserProfile.objects.filter(role="student") if p.user_id in valid_users]
    student_ids = {p.user_id for p in students}
    total_students = len(students)

    # supply: which skills students have (per branch too)
    branch_of = {p.user_id: (p.branch or "Not specified") for p in students}
    skill_rows = [r for r in StudentSkill.objects.all() if r.student_id in student_ids]
    supply = Counter()
    per_branch_skills = {}
    for row in skill_rows:
        supply[row.skill.name] += 1
        per_branch_skills.setdefault(branch_of[row.student_id], Counter())[row.skill.name] += 1

    branch_counts = Counter(branch_of.values())
    departments = []
    for branch, count in branch_counts.most_common():
        skills = per_branch_skills.get(branch, Counter())
        departments.append({
            "branch": branch, "students": count,
            "skills_total": sum(skills.values()),
            "top_skills": [name for name, _ in skills.most_common(3)],
        })

    # demand: skills requested by published (non-draft, non-removed) openings
    openings = [o for o in Opportunity.objects.filter(is_draft=False, is_removed=False)]
    demand = Counter()
    for opp in openings:
        for skill in opp.required_skills.all():
            demand[skill.name] += 1

    gaps = []
    for name, wanted in demand.most_common(10):
        have = supply.get(name, 0)
        lacking = total_students - have
        gaps.append({
            "skill": name, "demand": wanted, "have": have, "lacking": lacking,
            "lacking_pct": round(lacking / total_students * 100) if total_students else 0,
        })
    gaps.sort(key=lambda g: (-g["lacking_pct"], -g["demand"]))

    # applications / placements (only for the students counted above)
    opp_by_id = {o.pk: o for o in Opportunity.objects.all()}
    applications = [a for a in Application.objects.all() if a.student_id in student_ids]
    status_counts = Counter(a.status for a in applications)
    placed_students = {a.student_id for a in applications if a.status in PLACED}

    companies = {}
    for app in applications:
        opp = opp_by_id.get(app.opportunity_id)
        if opp is None:
            continue
        row = companies.setdefault(opp.company_id, {"name": "", "applications": 0, "shortlisted": 0, "selected": 0})
        row["applications"] += 1
        if app.status in ("Shortlisted", "Interview Scheduled"):
            row["shortlisted"] += 1
        if app.status in PLACED:
            row["selected"] += 1
    for company_id, row in companies.items():
        profile = UserProfile.objects.filter(user_id=company_id).first()
        row["name"] = (profile.organization if profile and profile.organization else f"Company {company_id}")
    company_rows = sorted(companies.values(), key=lambda r: -r["applications"])

    return {
        "total_students": total_students,
        "total_openings": len(openings),
        "total_applications": len(applications),
        "placed_students": len(placed_students),
        "placement_rate": round(len(placed_students) / total_students * 100) if total_students else 0,
        "interviews": status_counts.get("Interview Scheduled", 0),
        "departments": departments,
        "skill_supply_bars": _bars(supply),
        "skill_demand_bars": _bars(demand),
        "gaps": gaps[:8],
        "status_bars": _bars(status_counts, limit=10),
        "company_rows": company_rows,
    }


def platform_stats():
    users = list(User.objects.all())
    profiles = {p.user_id: p for p in UserProfile.objects.all()}
    role_counts = Counter()
    for u in users:
        if u.is_superuser:
            role_counts["admin"] += 1
        elif u.pk in profiles:
            role_counts[profiles[u.pk].role] += 1
    pending = [p for p in profiles.values() if p.role in ("industry", "college") and not p.is_verified and p.user_id in {u.pk for u in users}]
    opps = list(Opportunity.objects.all())
    return {
        "role_counts": role_counts,
        "total_users": len(users),
        "pending_verifications": pending,
        "openings_active": sum(1 for o in opps if o.is_open),
        "openings_draft": sum(1 for o in opps if o.is_draft),
        "openings_removed": sum(1 for o in opps if o.is_removed),
        "applications": Application.objects.count(),
        "open_reports": ListingReport.objects.filter(status="open").count(),
    }
