from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.db.models import Q
import json
import re
import uuid
from django.contrib.auth.models import User
from .validators import normalize_phone

class UserProfile(models.Model):
    ROLE_CHOICES = [
        ("student", "Student"),
        ("college", "College/Admin"),
        ("industry", "Industry/Company"),
    ]
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    organization = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    designation = models.CharField(max_length=100, blank=True)
    website = models.URLField(blank=True)
    course = models.CharField(max_length=100, blank=True)
    graduation_year = models.PositiveIntegerField(null=True, blank=True)
    bio = models.TextField(blank=True)
    resume_link = models.URLField(blank=True)
    # --- added for SkillBridge proposal ---
    is_verified = models.BooleanField(default=False)  # used for industry / college accounts
    branch = models.CharField(max_length=100, blank=True)
    cgpa = models.FloatField(null=True, blank=True, validators=[MinValueValidator(0), MaxValueValidator(10)])
    location = models.CharField(max_length=100, blank=True)
    target_role = models.CharField(max_length=80, blank=True)
    projects = models.TextField(blank=True)
    certifications = models.TextField(blank=True)

    def clean(self):
        errors = {}
        if self.phone:
            try:
                normalize_phone(self.phone)
            except ValidationError as exc:
                errors["phone"] = exc.messages[0]
        if self.graduation_year and not 2000 <= self.graduation_year <= 2100:
            errors["graduation_year"] = "Enter a year between 2000 and 2100."
        if self.role == "student" and self.graduation_year is None:
            # Graduation year is optional while registering; profile completion can add it later.
            pass
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.user.username} ({self.role})"


class Skill(models.Model):
    name = models.CharField(max_length=80, unique=True)
    category = models.CharField(max_length=50, blank=True)
    aliases = models.TextField(blank=True, help_text="Comma separated alternative names, e.g. ReactJS, React.js")

    class Meta:
        ordering = ["name"]

    def clean(self):
        self.name = (self.name or "").strip()
        if len(self.name) < 2:
            raise ValidationError({"name": "Skill name must contain at least 2 characters."})
        if len(self.name) > 80:
            raise ValidationError({"name": "Skill name cannot exceed 80 characters."})

    def __str__(self):
        return self.name


class StudentSkill(models.Model):
    LEVELS = [("Beginner", "Beginner"), ("Intermediate", "Intermediate"), ("Advanced", "Advanced")]
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="student_skills")
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE)
    level = models.CharField(max_length=20, choices=LEVELS, default="Beginner")
    # --- Skill Passport fields ---
    SOURCES = [
        ("self", "Self-declared"),
        ("resume", "Resume-extracted"),
        ("assessment", "Assessment-verified"),
        ("institution", "Institution-verified"),
    ]
    source = models.CharField(max_length=20, choices=SOURCES, default="self")
    evidence = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def is_verified(self):
        return self.source in ("assessment", "institution")

    class Meta:
        unique_together = ("student", "skill")

    def clean(self):
        if self.student_id and getattr(getattr(self.student, "profile", None), "role", None) != "student":
            raise ValidationError({"student": "Only student accounts can add skills."})

    def __str__(self):
        return f"{self.student.username} - {self.skill.name}"


class Opportunity(models.Model):
    TYPES = [("internship", "Internship"), ("job", "Placement / Job")]
    title = models.CharField(max_length=150)
    company = models.ForeignKey(User, on_delete=models.CASCADE, related_name="opportunities")
    opportunity_type = models.CharField(max_length=20, choices=TYPES)
    description = models.TextField()
    location = models.CharField(max_length=120, blank=True)
    stipend_or_salary = models.CharField(max_length=100, blank=True)
    duration = models.CharField(max_length=100, blank=True)
    required_skills = models.ManyToManyField(Skill, blank=True, related_name="opportunities")
    eligibility = models.TextField(blank=True)
    deadline = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # --- hard eligibility + weighted matching (SkillBridge) ---
    min_cgpa = models.FloatField(null=True, blank=True, validators=[MinValueValidator(0), MaxValueValidator(10)])
    eligible_branches = models.CharField(max_length=200, blank=True, help_text="Comma separated, e.g. CSE, IT. Leave blank for all branches.")
    eligible_years = models.CharField(max_length=100, blank=True, help_text="Comma separated graduation years, e.g. 2026, 2027. Leave blank for all.")
    min_proficiency = models.CharField(max_length=20, choices=StudentSkill.LEVELS, default="Beginner")
    skill_weights = models.TextField(blank=True, default="{}")  # JSON {"Python": 3}
    # --- publication lifecycle ---
    is_draft = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False)
    is_removed = models.BooleanField(default=False)  # taken down by a platform admin

    class Meta:
        ordering = ["-created_at"]

    @property
    def weights(self):
        try:
            data = json.loads(self.skill_weights or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    @property
    def branch_list(self):
        return [b.strip().lower() for b in self.eligible_branches.split(",") if b.strip()]

    @property
    def year_list(self):
        return [int(y) for y in re.findall(r"\d{4}", self.eligible_years or "")]

    @property
    def is_expired(self):
        return bool(self.deadline and self.deadline < timezone.localdate())

    @property
    def is_open(self):
        """Visible to students and accepting applications."""
        return (self.is_active and not self.is_draft and not self.is_archived
                and not self.is_removed and not self.is_expired)

    @property
    def state_label(self):
        if self.is_removed:
            return "Removed by admin"
        if self.is_archived:
            return "Archived"
        if self.is_draft:
            return "Draft"
        if not self.is_active:
            return "Closed"
        if self.is_expired:
            return "Expired"
        return "Active"

    def clean(self):
        errors = {}
        self.title = (self.title or "").strip()
        if len(self.title) < 4:
            errors["title"] = "Title must contain at least 4 characters."
        if len(self.description or "") < 30:
            errors["description"] = "Please provide at least 30 characters of description."
        if self.deadline and self.deadline < timezone.localdate():
            errors["deadline"] = "Deadline cannot be in the past."
        if self.company_id and getattr(getattr(self.company, "profile", None), "role", None) != "industry":
            errors["company"] = "Only industry accounts can publish opportunities."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.title


class Application(models.Model):
    STATUSES = [
        ("Applied", "Applied"),
        ("Under Review", "Under Review"),
        ("Shortlisted", "Shortlisted"),
        ("Interview Scheduled", "Interview Scheduled"),
        ("Rejected", "Rejected"),
        ("Selected", "Selected"),
        ("Offer Accepted", "Offer Accepted"),
        ("Offer Declined", "Offer Declined"),
        ("Withdrawn", "Withdrawn"),
    ]
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="applications")
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="applications")
    status = models.CharField(max_length=20, choices=STATUSES, default="Applied")
    applied_at = models.DateTimeField(auto_now_add=True)
    interview_at = models.DateTimeField(null=True, blank=True)
    interview_details = models.CharField(max_length=255, blank=True)
    match_score = models.FloatField(null=True, blank=True)
    match_snapshot = models.TextField(blank=True, default="{}")  # JSON explanation saved at apply time

    @property
    def snapshot(self):
        try:
            return json.loads(self.match_snapshot or "{}")
        except ValueError:
            return {}

    @property
    def recruiter_next_statuses(self):
        from .services.lifecycle import allowed_next
        return allowed_next(self.status, "industry")

    @property
    def student_next_statuses(self):
        from .services.lifecycle import allowed_next
        return allowed_next(self.status, "student")

    class Meta:
        unique_together = ("student", "opportunity")
        ordering = ["-applied_at"]

    def clean(self):
        errors = {}
        if self.student_id and getattr(getattr(self.student, "profile", None), "role", None) != "student":
            errors["student"] = "Only student accounts can apply."
        if self.opportunity_id and not self.opportunity.is_active:
            errors["opportunity"] = "This opportunity is closed."
        if self.student_id and self.opportunity_id and self.student_id == self.opportunity.company_id:
            errors["student"] = "A company cannot apply to its own opportunity."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.student.username} -> {self.opportunity.title}"



# =====================================================================
# SkillBridge additions
# =====================================================================

class ApplicationStatusHistory(models.Model):
    """Every status transition: actor, timestamp, previous and new state."""
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="history")
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    changed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["changed_at"]

    def __str__(self):
        return f"{self.application_id}: {self.from_status} -> {self.to_status}"


def resume_upload_path(instance, filename):
    # random file name: user supplied names are never used on disk
    return f"resumes/{instance.student_id}/{uuid.uuid4().hex}.pdf"


class Resume(models.Model):
    STATUSES = [("pending", "Awaiting review"), ("confirmed", "Confirmed")]
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="resumes")
    file = models.FileField(upload_to=resume_upload_path)
    original_name = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=STATUSES, default="pending")
    draft_json = models.TextField(blank=True, default="{}")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]

    @property
    def draft(self):
        try:
            return json.loads(self.draft_json or "{}")
        except ValueError:
            return {}

    def __str__(self):
        return f"{self.student.username} - {self.original_name}"


class Notification(models.Model):
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    message = models.CharField(max_length=255)
    link = models.CharField(max_length=200, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.recipient.username}: {self.message[:40]}"


class AuditLog(models.Model):
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_entries")
    action = models.CharField(max_length=60)
    target = models.CharField(max_length=200, blank=True)
    details = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} {self.target}"


class ListingReport(models.Model):
    STATUSES = [("open", "Open"), ("resolved", "Resolved")]
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name="listing_reports")
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=20, choices=STATUSES, default="open")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        unique_together = ("opportunity", "reporter")


class SavedOpportunity(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="saved_opportunities")
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="saved_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("student", "opportunity")
        ordering = ["-created_at"]


class RoadmapItem(models.Model):
    PROGRESS = [("not_started", "Not started"), ("in_progress", "In progress"), ("completed", "Completed")]
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="roadmap_items")
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE)
    progress = models.CharField(max_length=20, choices=PROGRESS, default="not_started")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "skill")


def visible_opportunities():
    """Published, active, non-expired, non-removed openings (what students may see)."""
    today = timezone.localdate()
    return Opportunity.objects.filter(
        is_active=True, is_draft=False, is_archived=False, is_removed=False,
    ).filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
