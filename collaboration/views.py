import re
import json

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth import login
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import FileResponse, Http404
from django.utils import timezone
from .models import (
    UserProfile,
    Skill,
    StudentSkill,
    Opportunity,
    Application,
    ApplicationStatusHistory,
    Resume,
    Notification,
    AuditLog,
    ListingReport,
    SavedOpportunity,
    RoadmapItem,
    visible_opportunities,
)

from .forms import (
    RegisterForm,
    ProfileForm,
    StudentSkillForm,
    OpportunityForm,
    ApplicationStatusForm,
    ResumeUploadForm,
    ResumeReviewForm,
)

from .decorators import role_required, superadmin_required, verified_required
from .services.analytics import institution_analytics, platform_stats
from .services.gap import analyse_role, build_roadmap
from .services.lifecycle import TransitionError, allowed_next, change_status
from .services.matching import check_eligibility, evaluate_match
from .services.notify import audit, notify
from .services.resume_parser import ResumeParseError, parse_pdf
from .services.skill_catalog import ROLE_REQUIREMENTS, get_or_create_skill


# ---------------- SMALL HELPERS ----------------

def _applicant_count(opportunity):
    """Number of students who applied (withdrawn applications are not counted)."""
    return Application.objects.filter(opportunity=opportunity).exclude(status="Withdrawn").count()


def _openings_with_counts(openings):
    items = list(openings)
    for item in items:
        item.applicant_count = _applicant_count(item)
    return items


# ---------------- HOME PAGE ----------------

def home(request):
    student_count = sum(
        1 for profile in UserProfile.objects.filter(role="student")
        if User.objects.filter(pk=profile.user_id).exists()
    )

    company_count = sum(
        1 for profile in UserProfile.objects.filter(role="industry")
        if User.objects.filter(pk=profile.user_id).exists()
    )

    stats = {
        "students": student_count,
        "companies": company_count,
        "opportunities": visible_opportunities().count(),
    }

    return render(request, "collaboration/home.html", {"stats": stats})

# ---------------- REGISTRATION ----------------

def register(request):

    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = RegisterForm(request.POST)

        if form.is_valid():

            user = form.save()

            UserProfile.objects.create(
                user=user,
                role=form.cleaned_data["role"],
                organization=form.cleaned_data.get("organization", ""),
                phone=form.cleaned_data.get("phone", ""),
                course=form.cleaned_data.get("course", ""),
                branch=form.cleaned_data.get("branch", ""),
                cgpa=form.cleaned_data.get("cgpa"),
                graduation_year=form.cleaned_data.get("graduation_year"),
                designation=form.cleaned_data.get("designation", ""),
                website=form.cleaned_data.get("website", ""),
                is_verified=bool(
                    settings.AUTO_VERIFY_ACCOUNTS
                    and form.cleaned_data["role"] in ("industry", "college")
                ),
            )
            audit(user, "account_registered", f"user:{user.pk}", form.cleaned_data["role"])

            login(request, user)

            messages.success(
                request,
                "Your account has been created successfully."
            )

            if form.cleaned_data["role"] in ("industry", "college") and not settings.AUTO_VERIFY_ACCOUNTS:
                messages.info(
                    request,
                    "Company and institution accounts are verified by a platform administrator. "
                    "You will be notified once your account is verified."
                )

            return redirect("dashboard")

    else:
        form = RegisterForm()

    return render(
        request,
        "registration/register.html",
        {"form": form}
    )


# ---------------- DASHBOARD ----------------

@login_required
def dashboard(request):

    profile = getattr(request.user, "profile", None)

    if profile is None and request.user.is_superuser:
        return redirect("admin_dashboard")

    if profile is None:
        messages.error(
            request,
            "Your profile is incomplete. Please contact the administrator."
        )
        return redirect("home")

    context = {
        "profile": profile
    }

    # STUDENT DASHBOARD
    if profile.role == "student":

        context.update({
            "my_skills": StudentSkill.objects.filter(
                student=request.user
            ),

            "applications": Application.objects.filter(
                student=request.user
            ),

            "recommended": visible_opportunities()[:5],

            "skill_count": StudentSkill.objects.filter(
                student=request.user
            ).count(),
        })

        return render(
            request,
            "collaboration/student_dashboard.html",
            context
        )

    # INDUSTRY DASHBOARD
    if profile.role == "industry":

        my_openings = list(Opportunity.objects.filter(company=request.user, is_archived=False))
        for item in my_openings:
            item.applicant_count = _applicant_count(item)

        context.update({
            "opportunities": my_openings,
            "published_count": sum(1 for o in my_openings if o.is_open),
            "draft_count": sum(1 for o in my_openings if o.is_draft),
            "application_count": Application.objects.filter(
                opportunity__company=request.user
            ).count(),
        })

        return render(
            request,
            "collaboration/industry_dashboard.html",
            context
        )

    # COLLEGE DASHBOARD
    context.update({
       "student_count": sum(
    1 for profile in UserProfile.objects.filter(role="student")
    if User.objects.filter(pk=profile.user_id).exists()
),

        "company_count": sum(
    1 for profile in UserProfile.objects.filter(role="industry")
    if User.objects.filter(pk=profile.user_id).exists()
),

        "opportunity_count": visible_opportunities().count(),

        "applications": Application.objects.exclude(status="Withdrawn")[:10],
        "openings": _openings_with_counts(visible_opportunities()[:8]),
    })

    return render(
        request,
        "collaboration/college_dashboard.html",
        context
    )


# ---------------- EDIT PROFILE ----------------

@login_required
def profile_edit(request):

    profile = getattr(request.user, "profile", None)
    if profile is None:
        messages.info(request, "Super admin accounts do not have a profile page.")
        return redirect("dashboard")

    if request.method == "POST":

        form = ProfileForm(request.POST, instance=profile)

        if form.is_valid():
            form.save()
            messages.success(request, "Profile updated successfully.")
            return redirect("profile_edit")
    else:
        form = ProfileForm(instance=profile)

    return render(
        request,
        "collaboration/profile.html",
        {"form": form, "profile": profile}
    )


# ---------------- STUDENT SKILLS (Skill Passport) ----------------

@login_required
@role_required("student")
def skills(request):

    if request.method == "POST":

        form = StudentSkillForm(request.POST)

        if form.is_valid():

            # Aliases are normalised: ReactJS / React.js -> React
            skill = get_or_create_skill(form.cleaned_data["skill_name"])

            student_skill, created = StudentSkill.objects.get_or_create(
                student=request.user,
                skill=skill,
                defaults={
                    "level": form.cleaned_data["level"],
                    "evidence": form.cleaned_data.get("evidence", ""),
                    "source": "self",
                }
            )

            if not created and student_skill.is_verified:
                messages.info(
                    request,
                    f"{skill.name} is already verified, so its level was not changed."
                )
                return redirect("skills")

            if not created:
                student_skill.level = form.cleaned_data["level"]
                student_skill.evidence = form.cleaned_data.get("evidence", "") or student_skill.evidence
                student_skill.source = "self"
                student_skill.save()

            messages.success(
                request,
                f"{skill.name} added to your skills."
            )

            return redirect("skills")

    else:
        form = StudentSkillForm()

    items = StudentSkill.objects.filter(
        student=request.user
    )

    return render(
        request,
        "collaboration/skills.html",
        {
            "form": form,
            "items": items
        }
    )

# ---------------- SKILL MAPPING (role gap + roadmap + opening matches) ----------------

@login_required
@role_required("student")
def skill_mapping(request):

    profile = request.user.profile

    if request.method == "POST":
        role = request.POST.get("role", "")
        if role in ROLE_REQUIREMENTS:
            profile.target_role = role
            profile.save(update_fields=["target_role"])
            messages.success(request, f"Target role set to {role}.")
        else:
            messages.error(request, "Please choose a valid target role.")
        return redirect(f"{reverse('skill_mapping')}?tab=gap")

    tab = request.GET.get("tab", "gap")
    if tab not in ("gap", "openings"):
        tab = "gap"

    analysis = analyse_role(request.user, profile.target_role) if profile.target_role else None

    steps, done = [], 0
    if analysis:
        steps = build_roadmap(analysis)
        for step in steps:
            skill = get_or_create_skill(step["skill"])
            item, _created = RoadmapItem.objects.get_or_create(student=request.user, skill=skill)
            step["item"] = item
        done = sum(1 for s in steps if s["item"].progress == "completed")

    results = []
    for opportunity in visible_opportunities():
        match = evaluate_match(request.user, opportunity)
        results.append({
            "opportunity": opportunity,
            "matched": match["matched"],
            "weaker": match["weaker"],
            "missing": match["missing"],
            "percent": match["percent"],
            "has_requirements": match["has_requirements"],
        })
    results.sort(key=lambda x: x["percent"], reverse=True)

    return render(
        request,
        "collaboration/skill_mapping.html",
        {
            "tab": tab,
            "roles": list(ROLE_REQUIREMENTS),
            "target": profile.target_role,
            "analysis": analysis,
            "steps": steps,
            "done": done,
            "results": results,
        }
    )


# ---------------- OPPORTUNITY LIST ----------------

def opportunity_list(request):

    opportunities = visible_opportunities()

    kind = request.GET.get("type")

    if kind in ("internship", "job"):

        opportunities = opportunities.filter(
            opportunity_type=kind
        )

    query = request.GET.get("q", "").strip()
    if query:
        opportunities = opportunities.filter(
            Q(title__iregex=re.escape(query))
            | Q(description__iregex=re.escape(query))
            | Q(location__iregex=re.escape(query))
        )

    sort = request.GET.get("sort", "new")
    ordering = {"new": "-created_at", "old": "created_at", "title": "title"}.get(sort, "-created_at")
    opportunities = opportunities.order_by(ordering)

    page_obj = Paginator(opportunities, 9).get_page(request.GET.get("page"))
    for item in page_obj.object_list:
        item.applicant_count = _applicant_count(item)

    extra = ""
    for key in ("type", "q", "sort"):
        if request.GET.get(key):
            extra += f"&{key}={request.GET.get(key)}"

    return render(
        request,
        "collaboration/opportunity_list.html",
        {
            "opportunities": page_obj,
            "page_obj": page_obj,
            "selected_type": kind,
            "q": query,
            "sort": sort,
            "extra_query": extra,
        }
    )


# ---------------- OPPORTUNITY DETAILS ----------------

def opportunity_detail(request, pk):

    opportunity = get_object_or_404(Opportunity, pk=pk)

    user = request.user
    is_owner = user.is_authenticated and opportunity.company_id == user.pk
    application = None
    if user.is_authenticated:
        application = Application.objects.filter(
            student=user,
            opportunity=opportunity
        ).first()

    # Drafts, closed, expired and removed openings are hidden from other people.
    if not opportunity.is_open and not (is_owner or user.is_superuser or application):
        raise Http404("Opportunity not found")

    context = {
        "opportunity": opportunity,
        "applied": application is not None,
        "application": application,
        "is_owner": is_owner,
        "applicant_count": _applicant_count(opportunity),
    }

    profile = getattr(user, "profile", None) if user.is_authenticated else None
    if profile is not None and profile.role == "student":
        context.update({
            "eligibility": check_eligibility(profile, opportunity),
            "match": evaluate_match(user, opportunity),
            "saved": SavedOpportunity.objects.filter(student=user, opportunity=opportunity).exists(),
            "reported": ListingReport.objects.filter(reporter=user, opportunity=opportunity).exists(),
        })

    return render(
        request,
        "collaboration/opportunity_detail.html",
        context
    )


# ---------------- CREATE OPPORTUNITY ----------------

def _save_opportunity(request, form, opportunity, creating):
    """Shared by create/edit: handles draft vs publish and company verification."""
    opportunity.skill_weights = form.weights_json()
    wants_draft = request.POST.get("action") == "draft"
    verified = request.user.profile.is_verified

    if wants_draft:
        opportunity.is_draft = True
        note = "Opportunity saved as a draft."
    elif not verified:
        opportunity.is_draft = True
        note = ("Saved as a draft. Your company must be verified by a platform "
                "administrator before openings can be published.")
    else:
        opportunity.is_draft = False
        note = "Opportunity published successfully." if creating else "Opportunity updated successfully."

    opportunity.full_clean()   # raises ValidationError, handled by the calling view
    opportunity.save()
    form.save_m2m()

    audit(
        request.user,
        "opportunity_created" if creating else "opportunity_updated",
        f"opportunity:{opportunity.pk}",
        f"{opportunity.title} ({'draft' if opportunity.is_draft else 'published'})",
    )
    if not wants_draft and not verified:
        messages.warning(request, note)
    else:
        messages.success(request, note)


@login_required
@role_required("industry")
def opportunity_create(request):

    if request.method == "POST":

        form = OpportunityForm(request.POST)

        if form.is_valid():

            opportunity = form.save(commit=False)

            opportunity.company = request.user

            try:
                _save_opportunity(request, form, opportunity, creating=True)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                return redirect("dashboard")

    else:
        form = OpportunityForm()

    return render(
        request,
        "collaboration/form_page.html",
        {
            "form": form,
            "heading": "Post an opportunity",
            "button": "Publish",
            "secondary_button": "Save as draft",
        }
    )


# ---------------- EDIT OPPORTUNITY ----------------

@login_required
@role_required("industry")
def opportunity_edit(request, pk):

    opportunity = get_object_or_404(
        Opportunity,
        pk=pk,
        company=request.user
    )

    if request.method == "POST":

        form = OpportunityForm(
            request.POST,
            instance=opportunity
        )

        if form.is_valid():

            opportunity = form.save(commit=False)

            try:
                _save_opportunity(request, form, opportunity, creating=False)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                return redirect("dashboard")

    else:
        form = OpportunityForm(instance=opportunity)

    return render(
        request,
        "collaboration/form_page.html",
        {
            "form": form,
            "heading": "Edit opportunity",
            "button": "Save changes",
            "secondary_button": "Save as draft",
        }
    )


# ---------------- PUBLISH / CLOSE / REOPEN / ARCHIVE ----------------

@login_required
@role_required("industry")
def opportunity_action(request, pk):

    opportunity = get_object_or_404(Opportunity, pk=pk, company=request.user)

    if request.method != "POST":
        return redirect("dashboard")

    action = request.POST.get("action")

    if opportunity.is_removed:
        messages.error(request, "This opportunity was removed by a platform administrator.")
    elif action == "publish":
        if not request.user.profile.is_verified:
            messages.warning(request, "Your company must be verified before openings can be published.")
        elif opportunity.is_expired:
            messages.error(request, "The deadline has passed. Edit the opportunity and set a new deadline first.")
        else:
            opportunity.is_draft = False
            opportunity.is_active = True
            opportunity.save()
            messages.success(request, "Opportunity published.")
            audit(request.user, "opportunity_published", f"opportunity:{opportunity.pk}", opportunity.title)
    elif action == "close":
        opportunity.is_active = False
        opportunity.save()
        messages.success(request, "Opportunity closed.")
        audit(request.user, "opportunity_closed", f"opportunity:{opportunity.pk}", opportunity.title)
    elif action == "reopen":
        opportunity.is_active = True
        opportunity.save()
        messages.success(request, "Opportunity reopened.")
    elif action == "archive":
        opportunity.is_archived = True
        opportunity.is_active = False
        opportunity.save()
        messages.success(request, "Opportunity archived.")
        audit(request.user, "opportunity_archived", f"opportunity:{opportunity.pk}", opportunity.title)
    else:
        messages.error(request, "Unknown action.")

    return redirect("dashboard")


# ---------------- MANAGE APPLICATIONS ----------------

@login_required
@role_required("industry")
def applications_manage(request):

    applications = Application.objects.filter(
        opportunity__company=request.user
    )

    selected_status = request.GET.get("status", "")
    if selected_status:
        applications = applications.filter(status=selected_status)

    selected_opening = request.GET.get("opportunity", "")
    if selected_opening:
        # only openings of this company can be used as a filter
        try:
            applications = applications.filter(opportunity__pk=selected_opening)
            list(applications[:0])
        except Exception:
            applications = applications.none()

    return render(
        request,
        "collaboration/applications_manage.html",
        {
            "applications": applications,
            "statuses": [s for s, _l in Application.STATUSES],
            "selected_status": selected_status,
        }
    )


# ---------------- UPDATE APPLICATION STATUS ----------------

@login_required
@role_required("industry")
def application_update(request, pk):

    application = get_object_or_404(
        Application,
        pk=pk,
        opportunity__company=request.user
    )

    if request.method == "POST":

        form = ApplicationStatusForm(
            request.POST,
            application=application
        )

        if form.is_valid():

            try:
                change_status(
                    application,
                    form.cleaned_data["status"],
                    request.user,
                    "industry",
                    note=form.cleaned_data.get("note", ""),
                    interview_at=form.cleaned_data.get("interview_at"),
                    interview_details=form.cleaned_data.get("interview_details", ""),
                )
                messages.success(
                    request,
                    "Application status updated successfully."
                )
            except TransitionError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, "Invalid status change. Please choose one of the allowed options.")

    if request.POST.get("next") == "detail":
        return redirect("application_detail", pk=pk)

    return redirect("applications_manage")


# ---------------- CANDIDATE DETAILS (recruiter) ----------------

def _latest_resume(student):
    resumes = list(Resume.objects.filter(student=student))
    confirmed = [r for r in resumes if r.status == "confirmed"]
    return (confirmed or resumes or [None])[0]


@login_required
@role_required("industry")
def application_detail(request, pk):

    application = get_object_or_404(
        Application,
        pk=pk,
        opportunity__company=request.user
    )

    student = application.student
    return render(
        request,
        "collaboration/application_detail.html",
        {
            "application": application,
            "student": student,
            "student_profile": getattr(student, "profile", None),
            "skills": StudentSkill.objects.filter(student=student),
            "history": application.history.all(),
            "resume": _latest_resume(student),
            "form": ApplicationStatusForm(application=application),
        }
    )


# ---------------- APPLY FOR OPPORTUNITY ----------------

@login_required
@role_required("student")
def apply_opportunity(request, pk):

    opportunity = get_object_or_404(
        Opportunity,
        pk=pk,
        is_draft=False,
        is_removed=False
    )

    if request.method == "POST":

        if Application.objects.filter(student=request.user, opportunity=opportunity).exists():
            messages.info(request, "You have already applied for this opportunity.")
            return redirect("opportunity_detail", pk=pk)

        # Hard eligibility is checked on the server, separately from the skill match score.
        eligibility = check_eligibility(request.user.profile, opportunity)
        if not eligibility["eligible"]:
            reasons = " ".join(msg for _label, ok, msg in eligibility["checks"] if not ok)
            messages.error(request, f"You cannot apply to this opportunity. {reasons}")
            return redirect("opportunity_detail", pk=pk)

        match = evaluate_match(request.user, opportunity)

        try:
            application = Application.objects.create(
                student=request.user,
                opportunity=opportunity,
                match_score=match["percent"],
                match_snapshot=json.dumps(match),
            )
        except IntegrityError:
            messages.info(request, "You have already applied for this opportunity.")
            return redirect("opportunity_detail", pk=pk)

        ApplicationStatusHistory.objects.create(
            application=application,
            from_status="",
            to_status="Applied",
            changed_by=request.user,
        )
        notify(
            opportunity.company,
            f"New application from {request.user.get_full_name() or request.user.username} for '{opportunity.title}'.",
            "/applications/manage/",
        )
        messages.success(
            request,
            "Application submitted successfully."
        )

    return redirect(
        "opportunity_detail",
        pk=pk
    )


# ---------------- COLLEGE REPORTS ----------------

@login_required
@role_required("college")
@verified_required
def reports(request):

    students = UserProfile.objects.filter(
        role="student"
    )

    student_data = []

    for profile in students:

        # Check whether the linked User actually exists
        try:
            user = profile.user
        except User.DoesNotExist:
            continue

        skill_count = StudentSkill.objects.filter(
            student=user
        ).count()

        application_count = Application.objects.filter(
            student=user
        ).count()

        student_data.append({
            "profile": profile,
            "user": user,
            "skill_count": skill_count,
            "application_count": application_count
        })

    return render(
        request,
        "collaboration/reports.html",
        {
            "student_data": student_data
        }
    )

@login_required
@role_required("student")
def delete_skill(request, pk):
    student_skill = get_object_or_404(
        StudentSkill,
        pk=pk,
        student=request.user
    )

    if request.method == "POST":
        student_skill.delete()
        messages.success(request, "Skill removed from your profile.")

    return redirect("skills")


# =====================================================================
# STUDENT: applications, saved openings, resume, skill gap, roadmap
# =====================================================================

@login_required
@role_required("student")
def my_applications(request):

    applications = Application.objects.filter(student=request.user)
    saved = SavedOpportunity.objects.filter(student=request.user)

    return render(
        request,
        "collaboration/my_applications.html",
        {"applications": applications, "saved": saved}
    )


@login_required
@role_required("student")
def application_respond(request, pk):
    """Student actions: withdraw, or accept/decline a recorded offer."""
    application = get_object_or_404(Application, pk=pk, student=request.user)

    if request.method == "POST":
        try:
            change_status(application, request.POST.get("status", ""), request.user, "student")
            messages.success(request, f"Application updated: {application.status}.")
        except TransitionError as exc:
            messages.error(request, str(exc))

    return redirect("my_applications")


@login_required
@role_required("student")
def toggle_saved(request, pk):
    opportunity = get_object_or_404(Opportunity, pk=pk, is_draft=False, is_removed=False)

    if request.method == "POST":
        existing = SavedOpportunity.objects.filter(student=request.user, opportunity=opportunity)
        if existing.exists():
            existing.delete()
            messages.info(request, "Removed from saved openings.")
        else:
            SavedOpportunity.objects.get_or_create(student=request.user, opportunity=opportunity)
            messages.success(request, "Opening saved.")

    return redirect("opportunity_detail", pk=pk)


@login_required
@role_required("student")
def report_listing(request, pk):
    opportunity = get_object_or_404(Opportunity, pk=pk, is_draft=False)

    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()
        if len(reason) < 5:
            messages.error(request, "Please describe the problem (at least 5 characters).")
        else:
            _report, created = ListingReport.objects.get_or_create(
                opportunity=opportunity,
                reporter=request.user,
                defaults={"reason": reason[:300]},
            )
            if created:
                messages.success(request, "Thank you. A platform administrator will review this listing.")
            else:
                messages.info(request, "You have already reported this listing.")

    return redirect("opportunity_detail", pk=pk)


# ---------------- RESUME UPLOAD / PARSE / CONFIRM ----------------

@login_required
@role_required("student")
def resume_upload(request):

    if request.method == "POST":
        form = ResumeUploadForm(request.POST, request.FILES)

        if form.is_valid():
            upload = form.cleaned_data["file"]
            try:
                draft = parse_pdf(upload.name, form.file_bytes)
            except ResumeParseError as exc:
                form.add_error("file", str(exc))
            else:
                resume = Resume.objects.create(
                    student=request.user,
                    file=upload,
                    original_name=upload.name[:255],
                    draft_json=json.dumps(draft),
                )
                messages.success(
                    request,
                    "Resume processed. Please review the extracted details before saving."
                )
                return redirect("resume_review", pk=resume.pk)
    else:
        form = ResumeUploadForm()

    return render(
        request,
        "collaboration/resume_upload.html",
        {"form": form, "resumes": Resume.objects.filter(student=request.user)}
    )


@login_required
@role_required("student")
def resume_review(request, pk):

    resume = get_object_or_404(Resume, pk=pk, student=request.user)

    if resume.status == "confirmed":
        messages.info(request, "This resume has already been confirmed.")
        return redirect("skills")

    draft = resume.draft
    profile = request.user.profile

    if request.method == "POST":
        form = ResumeReviewForm(request.POST, draft=draft)

        if form.is_valid():
            data = form.cleaned_data

            # Profile: only values the student reviewed; blank values never overwrite saved data.
            if data["phone"]:
                profile.phone = data["phone"]
            if data["cgpa"] is not None:
                profile.cgpa = data["cgpa"]
            if data["projects"].strip():
                profile.projects = data["projects"].strip()
            if data["certifications"].strip():
                profile.certifications = data["certifications"].strip()
            try:
                profile.full_clean()
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
                return render(
                    request,
                    "collaboration/resume_review.html",
                    {"form": form, "draft": draft, "resume": resume}
                )
            profile.save()

            # Skills: resume mentions get the level the student chose (default Beginner).
            added = 0
            planned = [(n, lvl, "resume") for n, lvl in form.chosen_skills()]
            planned += [(n, "Beginner", "self") for n in data["extra_skills"]]
            for raw_name, level, source in planned:
                skill = get_or_create_skill(raw_name)
                _row, created = StudentSkill.objects.get_or_create(
                    student=request.user,
                    skill=skill,
                    defaults={
                        "level": level,
                        "source": source,
                        "evidence": f"Resume: {resume.original_name}"[:255],
                    },
                )
                added += 1 if created else 0

            resume.status = "confirmed"
            resume.confirmed_at = timezone.now()
            resume.save()

            messages.success(
                request,
                f"Resume details saved. {added} new skill(s) added to your Skill Passport."
            )
            return redirect("skills")
    else:
        form = ResumeReviewForm(
            draft=draft,
            initial={
                "phone": draft.get("phone") or profile.phone,
                "cgpa": draft.get("cgpa") or profile.cgpa,
                "projects": "\n".join(draft.get("projects", [])),
                "certifications": "\n".join(draft.get("certifications", [])),
            },
        )

    return render(
        request,
        "collaboration/resume_review.html",
        {"form": form, "draft": draft, "resume": resume}
    )


@login_required
def resume_download(request, pk):
    """Resume files are private: only the owner or a recruiter who received an
    application from that student may open them."""
    resume = get_object_or_404(Resume, pk=pk)
    user = request.user

    allowed = resume.student_id == user.pk
    if not allowed:
        profile = getattr(user, "profile", None)
        if profile is not None and profile.role == "industry":
            allowed = Application.objects.filter(
                student=resume.student,
                opportunity__company=user,
            ).exists()
    if not allowed:
        raise PermissionDenied

    try:
        handle = resume.file.open("rb")
    except FileNotFoundError:
        raise Http404("The resume file is no longer available.")
    return FileResponse(handle, content_type="application/pdf", filename=resume.original_name or "resume.pdf")


# ---------------- OLD SKILL GAP / ROADMAP URLS -> merged into Skill Mapping ----------------

@login_required
@role_required("student")
def skill_gap(request):
    return redirect(f"{reverse('skill_mapping')}?tab=gap")


@login_required
@role_required("student")
def roadmap(request):
    return redirect(f"{reverse('skill_mapping')}?tab=gap")


@login_required
@role_required("student")
def roadmap_update(request, pk):
    item = get_object_or_404(RoadmapItem, pk=pk, student=request.user)

    if request.method == "POST":
        progress = request.POST.get("progress")
        if progress in dict(RoadmapItem.PROGRESS):
            item.progress = progress
            item.save()
            messages.success(request, f"{item.skill.name}: {item.get_progress_display()}.")

    return redirect(f"{reverse('skill_mapping')}?tab=gap")


# ---------------- NOTIFICATIONS ----------------

@login_required
def notifications(request):

    if request.method == "POST":
        for note in Notification.objects.filter(recipient=request.user, is_read=False):
            note.is_read = True
            note.save(update_fields=["is_read"])
        return redirect("notifications")

    return render(
        request,
        "collaboration/notifications.html",
        {"items": Notification.objects.filter(recipient=request.user)[:50]}
    )


# =====================================================================
# COLLEGE: student review + analytics
# =====================================================================

@login_required
@role_required("college")
@verified_required
def college_student_detail(request, pk):

    student = get_object_or_404(User, pk=pk)
    profile = getattr(student, "profile", None)
    if profile is None or profile.role != "student":
        raise Http404("Student not found")

    return render(
        request,
        "collaboration/college_student_detail.html",
        {
            "student": student,
            "student_profile": profile,
            "skills": StudentSkill.objects.filter(student=student),
            "applications": Application.objects.filter(student=student),
        }
    )


@login_required
@role_required("college")
@verified_required
def college_verify_skill(request, pk, skill_pk):
    """An authorised institution representative marks a student's skill as verified."""
    row = get_object_or_404(StudentSkill, pk=skill_pk, student_id=pk)

    if request.method == "POST":
        row.source = "institution"
        row.save()
        audit(request.user, "skill_verified", f"student:{pk}", row.skill.name)
        notify(row.student, f"Your skill '{row.skill.name}' was verified by {request.user.profile.organization}.", "/skills/")
        messages.success(request, f"{row.skill.name} marked as institution-verified.")

    return redirect("college_student_detail", pk=pk)


@login_required
@role_required("college")
@verified_required
def college_analytics(request):
    return render(request, "collaboration/college_analytics.html", {"data": institution_analytics()})


# =====================================================================
# PLATFORM ADMIN (/platform-admin/)
# =====================================================================

@superadmin_required
def admin_dashboard(request):
    stats = platform_stats()
    reports_open = ListingReport.objects.filter(status="open")[:5]
    return render(
        request,
        "collaboration/admin_dashboard.html",
        {"stats": stats, "reports_open": reports_open, "recent_logs": AuditLog.objects.all()[:8]}
    )


@superadmin_required
def admin_users(request):
    users = []
    for user in User.objects.all().order_by("-date_joined"):
        profile = getattr(user, "profile", None)
        users.append({
            "user": user,
            "role": "admin" if user.is_superuser else (profile.role if profile else "-"),
            "profile": profile,
        })
    return render(request, "collaboration/admin_users.html", {"rows": users})


@superadmin_required
def admin_toggle_user(request, pk):
    user = get_object_or_404(User, pk=pk)

    if request.method == "POST":
        if user.pk == request.user.pk:
            messages.error(request, "You cannot deactivate your own account.")
        else:
            user.is_active = not user.is_active
            user.save(update_fields=["is_active"])
            state = "activated" if user.is_active else "deactivated"
            audit(request.user, f"user_{state}", f"user:{user.pk}", user.username)
            messages.success(request, f"{user.username} {state}.")

    return redirect("admin_users")


@superadmin_required
def admin_verifications(request):
    rows = [
        p for p in UserProfile.objects.filter(role__in=["industry", "college"])
        if User.objects.filter(pk=p.user_id).exists()
    ]
    rows.sort(key=lambda p: (p.is_verified, p.role))
    return render(request, "collaboration/admin_verifications.html", {"profiles": rows})


@superadmin_required
def admin_verify(request, pk):
    profile = get_object_or_404(UserProfile, pk=pk, role__in=["industry", "college"])

    if request.method == "POST":
        approve = request.POST.get("decision") == "approve"
        profile.is_verified = approve
        profile.save()
        verb = "verified" if approve else "verification revoked"
        audit(request.user, "account_verified" if approve else "account_unverified",
              f"user:{profile.user_id}", profile.organization)
        notify(
            profile.user,
            "Your account has been verified. You can now use all features." if approve
            else "Your account verification was revoked by a platform administrator.",
            "/dashboard/",
        )
        messages.success(request, f"{profile.organization or profile.user.username}: {verb}.")

    return redirect("admin_verifications")


@superadmin_required
def admin_moderation(request):
    return render(
        request,
        "collaboration/admin_moderation.html",
        {
            "opportunities": Opportunity.objects.filter(is_draft=False),
            "reports": ListingReport.objects.all(),
        }
    )


@superadmin_required
def admin_moderate_opportunity(request, pk):
    opportunity = get_object_or_404(Opportunity, pk=pk)

    if request.method == "POST":
        remove = request.POST.get("decision") == "remove"
        opportunity.is_removed = remove
        opportunity.save()
        audit(request.user, "opportunity_removed" if remove else "opportunity_restored",
              f"opportunity:{opportunity.pk}", opportunity.title)
        notify(
            opportunity.company,
            f"Your opening '{opportunity.title}' was removed by a platform administrator." if remove
            else f"Your opening '{opportunity.title}' was restored.",
            "/dashboard/",
        )
        if remove:
            for report in ListingReport.objects.filter(opportunity=opportunity, status="open"):
                report.status = "resolved"
                report.save()
        messages.success(request, "Listing removed." if remove else "Listing restored.")

    return redirect("admin_moderation")


@superadmin_required
def admin_resolve_report(request, pk):
    report = get_object_or_404(ListingReport, pk=pk)

    if request.method == "POST":
        report.status = "resolved"
        report.save()
        audit(request.user, "report_resolved", f"report:{report.pk}", report.opportunity.title)
        messages.success(request, "Report marked as resolved.")

    return redirect("admin_moderation")


@superadmin_required
def admin_audit(request):
    page_obj = Paginator(AuditLog.objects.all(), 25).get_page(request.GET.get("page"))
    return render(request, "collaboration/admin_audit.html", {"page_obj": page_obj})
