from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.forms import AuthenticationForm
from django.core.cache import cache
from django import forms
from django.utils import timezone
import json
import re

from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm

from .models import (
    UserProfile,
    StudentSkill,
    Opportunity,
    Skill,
    Application
)
from .validators import normalize_phone
from .services.resume_parser import ResumeParseError, validate_pdf_bytes
from .services.skill_catalog import ROLE_REQUIREMENTS, normalize_skill_name


# ==========================================
# REGISTRATION FORM
# ==========================================

class RegisterForm(UserCreationForm):

    full_name = forms.CharField(
        max_length=100,
        label="Full Name"
    )

    email = forms.EmailField(required=True)

    role = forms.ChoiceField(
        choices=UserProfile.ROLE_CHOICES,
        label="Register As"
    )

    phone = forms.CharField(
        max_length=16,
        required=True,
        label="Phone Number",
        help_text="10 digits, or with country code e.g. +91XXXXXXXXXX (max 13 characters).",
    )

    organization = forms.CharField(
        max_length=150,
        required=False,
        label="College / Company / Institution Name"
    )

    course = forms.CharField(
        max_length=100,
        required=False,
        label="Course"
    )

    graduation_year = forms.IntegerField(
        required=False,
        min_value=2000,
        max_value=2100,
        label="Graduation Year"
    )

    branch = forms.CharField(
        max_length=100,
        required=False,
        label="Branch / Department",
        help_text="e.g. CSE, IT, ECE. Many openings only accept certain branches.",
    )

    cgpa = forms.FloatField(
        required=False,
        min_value=0,
        max_value=10,
        label="CGPA (out of 10)",
        help_text="Many openings have a minimum CGPA. You can update it later in your profile.",
    )

    designation = forms.CharField(
        max_length=100,
        required=False,
        label="Designation"
    )

    website = forms.URLField(
        required=False,
        label="Website"
    )

    username = forms.CharField(
        required=False,
        widget=forms.HiddenInput()
    )

    class Meta:
        model = User
        fields = [
            "username",
            "email",
            "full_name",
            "role",
            "phone",
            "organization",
            "course",
            "branch",
            "cgpa",
            "graduation_year",
            "designation",
            "website",
            "password1",
            "password2",
        ]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if User.objects.filter(email=email).exists():
            raise forms.ValidationError(
                "An account with this email already exists."
            )

        return email

    def clean_full_name(self):
        name = self.cleaned_data["full_name"].strip()

        if len(name) < 2 or not re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[ .'\-])*", name):
            raise forms.ValidationError(
                "Enter a valid full name (letters, spaces, . ' - only)."
            )

        return name

    def clean_phone(self):
        return normalize_phone(self.cleaned_data.get("phone", ""))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["full_name"].widget.attrs.update({"autocomplete": "name", "placeholder": "e.g. Asha Verma"})
        self.fields["email"].widget.attrs.update({"autocomplete": "email", "placeholder": "you@example.com"})
        self.fields["phone"].widget.attrs.update({
            "type": "tel", "inputmode": "tel", "maxlength": "13", "autocomplete": "tel",
            "placeholder": "9876543210 or +919876543210",
        })
        self.fields["password1"].widget.attrs.update({"autocomplete": "new-password"})
        self.fields["password2"].widget.attrs.update({"autocomplete": "new-password"})
        self.fields["role"].choices = [("", "Select your role")] + list(UserProfile.ROLE_CHOICES)

    def clean(self):
        cleaned_data = super().clean()

        role = cleaned_data.get("role")
        organization = cleaned_data.get("organization", "").strip()
        phone = cleaned_data.get("phone", "").strip()
        course = cleaned_data.get("course", "").strip()
        graduation_year = cleaned_data.get("graduation_year")
        designation = cleaned_data.get("designation", "").strip()
        website = cleaned_data.get("website")

        # Common validation
        if role and not phone:
            self.add_error(
                "phone",
                "Phone number is required."
            )

        # Student validation
        if role == "student":

            if not organization:
                self.add_error(
                    "organization",
                    "College name is required."
                )

            if not course:
                self.add_error(
                    "course",
                    "Course is required."
                )

            if not graduation_year:
                self.add_error(
                    "graduation_year",
                    "Graduation year is required."
                )

        # Industry validation
        elif role == "industry":

            if not organization:
                self.add_error(
                    "organization",
                    "Company name is required."
                )

            if not designation:
                self.add_error(
                    "designation",
                    "Designation is required."
                )

            if not website:
                self.add_error(
                    "website",
                    "Company website is required."
                )

        # College validation
        elif role == "college":

            if not organization:
                self.add_error(
                    "organization",
                    "Institution name is required."
                )

            if not website:
                self.add_error(
                    "website",
                    "Institution website is required."
                )

        # Generate unique username from email
        email = cleaned_data.get("email")

        if email:
            base = re.sub(
                r"[^A-Za-z0-9_.@+-]",
                "",
                email.split("@")[0]
            )[:25]

            base = base or "user"
            username = base
            counter = 1

            while User.objects.filter(username=username).exists():
                username = f"{base}{counter}"
                counter += 1

            cleaned_data["username"] = username

        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)

        full_name = self.cleaned_data["full_name"].strip()
        name_parts = full_name.split(maxsplit=1)

        user.first_name = name_parts[0]
        user.last_name = (
            name_parts[1] if len(name_parts) > 1 else ""
        )

        if commit:
            user.save()

        return user


# ==========================================
# PROFILE EDIT FORM
# ==========================================

class ProfileForm(forms.ModelForm):

    full_name = forms.CharField(max_length=100, label="Full name")
    field_order = ["full_name"]

    def clean_full_name(self):
        name = self.cleaned_data["full_name"].strip()
        if len(name) < 2 or not re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[ .'\-])*", name):
            raise forms.ValidationError("Enter a valid full name (letters, spaces, . ' - only).")
        return name

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()
        return normalize_phone(phone) if phone else ""

    def save(self, commit=True):
        profile = super().save(commit=commit)
        parts = self.cleaned_data["full_name"].split(maxsplit=1)
        user = profile.user
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ""
        if commit:
            user.save(update_fields=["first_name", "last_name"])
        return profile

    def clean_graduation_year(self):
        year = self.cleaned_data.get("graduation_year")

        if year and not 2000 <= year <= 2100:
            raise forms.ValidationError(
                "Enter a valid graduation year."
            )

        return year

    def clean_resume_link(self):
        value = self.cleaned_data.get("resume_link", "").strip()

        if value and not value.startswith(("https://", "http://")):
            raise forms.ValidationError(
                "Resume link must start with http:// or https://."
            )

        return value

    target_role = forms.ChoiceField(
        required=False,
        label="Target role",
        choices=[("", "-- Select a target role --")] + [(r, r) for r in ROLE_REQUIREMENTS],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["full_name"].initial = self.instance.user.get_full_name()
        self.fields["phone"].widget.attrs.update({"type": "tel", "maxlength": "13", "placeholder": "10 digits or +91XXXXXXXXXX"})
        role = getattr(self.instance, "role", "")
        if role != "student":
            # student-only academic fields are not shown to companies / colleges
            for name in ("course", "graduation_year", "resume_link", "branch", "cgpa",
                         "location", "target_role", "projects", "certifications"):
                self.fields.pop(name, None)
        else:
            self.fields["cgpa"].help_text = "Out of 10"
            self.fields["branch"].help_text = "e.g. CSE, IT, ECE (used for eligibility checks)"
        if role == "student":
            self.fields.pop("website", None)
            self.fields.pop("designation", None)

    def clean_cgpa(self):
        value = self.cleaned_data.get("cgpa")
        if value is not None and not 0 <= value <= 10:
            raise forms.ValidationError("CGPA must be between 0 and 10.")
        return value

    class Meta:
        model = UserProfile
        fields = [
            "organization",
            "phone",
            "designation",
            "website",
            "course",
            "branch",
            "graduation_year",
            "cgpa",
            "location",
            "target_role",
            "projects",
            "certifications",
            "bio",
            "resume_link"
        ]

        widgets = {
            "bio": forms.Textarea(attrs={"rows": 3}),
            "projects": forms.Textarea(attrs={"rows": 4}),
            "certifications": forms.Textarea(attrs={"rows": 3}),
        }


# ==========================================
# STUDENT SKILL FORM
# ==========================================

class StudentSkillForm(forms.ModelForm):

    skill_name = forms.CharField(
        max_length=80,
        label="Skill"
    )

    class Meta:
        model = StudentSkill
        fields = ["level", "evidence"]

    def clean_skill_name(self):
        value = self.cleaned_data["skill_name"].strip()

        if len(value) < 2 or len(value) > 80:
            raise forms.ValidationError(
                "Skill name must be between 2 and 80 characters."
            )

        if not re.fullmatch(r"[A-Za-z0-9+#. /_-]+", value):
            raise forms.ValidationError(
                "Use letters, numbers and common skill symbols only."
            )

        return value


# ==========================================
# OPPORTUNITY FORM
# ==========================================

class OpportunityForm(forms.ModelForm):

    required_skills = forms.ModelMultipleChoiceField(
        queryset=Skill.objects.all(),
        required=False,
        widget=forms.CheckboxSelectMultiple
    )

    skill_weights_text = forms.CharField(
        required=False,
        label="Skill importance (optional)",
        help_text="Give each key skill a weight from 1 to 5, e.g. Python:5, SQL:3. Unlisted skills count as 1.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["skill_weights_text"].initial = ", ".join(
                f"{k}:{v}" for k, v in self.instance.weights.items()
            )

    def clean_eligible_years(self):
        value = self.cleaned_data.get("eligible_years", "").strip()
        if value and not re.fullmatch(r"\s*\d{4}(\s*,\s*\d{4})*\s*", value):
            raise forms.ValidationError("Enter years like 2026, 2027.")
        return value

    def clean_min_cgpa(self):
        value = self.cleaned_data.get("min_cgpa")
        if value is not None and not 0 <= value <= 10:
            raise forms.ValidationError("Minimum CGPA must be between 0 and 10.")
        return value

    def clean(self):
        cleaned = super().clean()
        text = (cleaned.get("skill_weights_text") or "").strip()
        selected = {s.name.lower() for s in (cleaned.get("required_skills") or [])}
        weights = {}
        if text:
            for part in text.split(","):
                if not part.strip():
                    continue
                if ":" not in part:
                    self.add_error("skill_weights_text", "Use the format Skill:weight, e.g. Python:5.")
                    break
                name, _, weight = part.rpartition(":")
                name = normalize_skill_name(name)
                if not weight.strip().isdigit() or not 1 <= int(weight) <= 5:
                    self.add_error("skill_weights_text", f"Weight for '{name}' must be a number from 1 to 5.")
                    break
                if name.lower() not in selected:
                    self.add_error("skill_weights_text", f"'{name}' is not among the selected required skills.")
                    break
                weights[name] = int(weight)
        self._weights = weights
        return cleaned

    def weights_json(self):
        return json.dumps(getattr(self, "_weights", {}))

    def clean_title(self):
        title = self.cleaned_data["title"].strip()

        if len(title) < 4 or len(title) > 150:
            raise forms.ValidationError(
                "Title must be between 4 and 150 characters."
            )

        return title

    def clean_description(self):
        description = self.cleaned_data["description"].strip()

        if len(description) < 30:
            raise forms.ValidationError(
                "Description must contain at least 30 characters."
            )

        return description

    def clean_deadline(self):
        deadline = self.cleaned_data.get("deadline")

        if deadline and deadline < timezone.localdate():
            raise forms.ValidationError(
                "Deadline cannot be in the past."
            )

        return deadline

    class Meta:
        model = Opportunity

        fields = [
            "title",
            "opportunity_type",
            "description",
            "location",
            "stipend_or_salary",
            "duration",
            "required_skills",
            "min_proficiency",
            "eligibility",
            "min_cgpa",
            "eligible_branches",
            "eligible_years",
            "deadline",
            "is_active"
        ]

        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "eligibility": forms.Textarea(attrs={"rows": 3}),
            "deadline": forms.DateInput(attrs={"type": "date"}),
        }


# ==========================================
# APPLICATION STATUS FORM
# ==========================================

class ApplicationStatusForm(forms.Form):
    """Recruiter status change. Only valid next statuses are offered."""
    status = forms.ChoiceField()
    interview_at = forms.DateTimeField(
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
    )
    interview_details = forms.CharField(max_length=255, required=False)
    note = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, application=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.application = application
        allowed = application.recruiter_next_statuses if application else []
        self.fields["status"].choices = [(s, s) for s in allowed]


class RoleBasedAuthenticationForm(AuthenticationForm):
    """Login with e-mail (or username, e.g. for the super admin), password and account type."""

    username = forms.CharField(
        label="Email address",
        max_length=254,
        widget=forms.TextInput(attrs={
            "autofocus": True, "autocomplete": "username", "placeholder": "you@example.com",
        }),
    )

    role = forms.ChoiceField(
        choices=[
            ("", "Select account type"),
            ("student", "Student"),
            ("industry", "Company / Industry"),
            ("college", "College / Institution"),
            ("admin", "Super Admin"),
        ],
        required=True,
        label="Login as",
        error_messages={"required": "Please select your account type."},
    )

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Incorrect email or password. Please check and try again.",
    }

    field_order = ["role", "username", "password"]

    # --- brute-force protection -------------------------------------------------
    def _throttle_key(self, identifier):
        ip = (self.request.META.get("REMOTE_ADDR", "") if self.request else "")
        return f"login-fail:{identifier.lower()}:{ip}"

    def _candidates(self, identifier):
        """Accounts the typed identifier may refer to (email first, username as fallback)."""
        from django.contrib.auth.models import User
        if "@" in identifier:
            lowered = identifier.lower()
            found = list(User.objects.filter(email=lowered))
            if lowered != identifier:
                found += [u for u in User.objects.filter(email=identifier) if u not in found]
            return found
        return list(User.objects.filter(username=identifier))

    def clean(self):
        identifier = (self.cleaned_data.get("username") or "").strip()
        password = self.cleaned_data.get("password")
        selected_role = self.cleaned_data.get("role")

        if not (identifier and password):
            return self.cleaned_data

        key = self._throttle_key(identifier)
        limit = getattr(settings, "LOGIN_MAX_ATTEMPTS", 5)
        if cache.get(key, 0) >= limit:
            raise forms.ValidationError(
                "Too many failed attempts. Please wait a few minutes and try again.",
                code="locked",
            )

        user = None
        for candidate in self._candidates(identifier):
            user = authenticate(self.request, username=candidate.get_username(), password=password)
            if user is not None:
                break

        if user is None:
            cache.set(key, cache.get(key, 0) + 1, getattr(settings, "LOGIN_LOCKOUT_SECONDS", 300))
            raise self.get_invalid_login_error()

        self.confirm_login_allowed(user)
        cache.delete(key)

        if selected_role:
            if selected_role == "admin":
                if not user.is_superuser:
                    self.add_error("role", "This account is not a platform administrator.")
                    return self.cleaned_data
            else:
                profile = getattr(user, "profile", None)
                if profile is None or profile.role != selected_role:
                    self.add_error("role", "The selected account type does not match your registered account.")
                    return self.cleaned_data

        self.user_cache = user
        return self.cleaned_data


# ==========================================
# RESUME UPLOAD + REVIEW
# ==========================================

class ResumeUploadForm(forms.Form):
    file = forms.FileField(label="Resume (PDF, max 5 MB)")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        data = upload.read()
        upload.seek(0)
        try:
            validate_pdf_bytes(upload.name, data)
        except ResumeParseError as exc:
            raise forms.ValidationError(str(exc))
        self.file_bytes = data
        return upload


class ResumeReviewForm(forms.Form):
    """Editable review of the parsed draft. Nothing is saved until the student confirms."""
    LEVELS = [("Beginner", "Beginner"), ("Intermediate", "Intermediate"), ("Advanced", "Advanced")]

    phone = forms.CharField(max_length=20, required=False)
    cgpa = forms.FloatField(required=False, min_value=0, max_value=10, label="CGPA")
    projects = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 5}))
    certifications = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))
    extra_skills = forms.CharField(required=False, label="Other skills (comma separated)")

    def __init__(self, *args, draft=None, **kwargs):
        super().__init__(*args, **kwargs)
        draft = draft or {}
        self.detected = list(draft.get("skills", []))
        for i, name in enumerate(self.detected):
            self.fields[f"skill_{i}"] = forms.BooleanField(required=False, initial=True, label=name)
            self.fields[f"level_{i}"] = forms.ChoiceField(choices=self.LEVELS, initial="Beginner", label=f"{name} level")

    def skill_rows(self):
        return [(name, self[f"skill_{i}"], self[f"level_{i}"]) for i, name in enumerate(self.detected)]

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()
        return normalize_phone(phone) if phone else ""

    def clean_extra_skills(self):
        names = [n.strip() for n in self.cleaned_data.get("extra_skills", "").split(",") if n.strip()]
        for name in names:
            if len(name) > 80 or not re.fullmatch(r"[A-Za-z0-9+#. /_-]+", name):
                raise forms.ValidationError(f"'{name}' is not a valid skill name.")
        return names

    def chosen_skills(self):
        """[(raw skill name, level)] ticked by the student."""
        chosen = []
        for i, name in enumerate(self.detected):
            if self.cleaned_data.get(f"skill_{i}"):
                chosen.append((name, self.cleaned_data.get(f"level_{i}") or "Beginner"))
        return chosen
