"""Automated tests for the portal. Run with:  python manage.py test

TransactionTestCase is used because MongoDB (standalone) has no multi-document
transactions to roll back between tests."""
import json
import shutil
import tempfile
from datetime import timedelta

import pymupdf
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    Application, ApplicationStatusHistory, AuditLog, ListingReport, Notification,
    Opportunity, Resume, Skill, StudentSkill, UserProfile, visible_opportunities,
)
from .services.lifecycle import TransitionError, allowed_next, change_status
from .services.matching import check_eligibility, evaluate_match
from .services.resume_parser import ResumeParseError, parse_pdf, parse_resume_text
from .services.skill_catalog import get_or_create_skill, normalize_skill_name

TEST_MEDIA = tempfile.mkdtemp()


def make_user(name, role, verified=False, **profile):
    user = User.objects.create_user(name, f"{name}@example.com", "Str0ng-pass!", first_name=name.title())
    UserProfile.objects.create(user=user, role=role, organization=f"{name} org", phone="9876543210",
                               is_verified=verified, **profile)
    return user


def make_pdf(lines):
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for line in lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 18
    data = doc.tobytes()
    doc.close()
    return data


RESUME_LINES = [
    "Asha Verma", "Email: asha@example.com | Phone: +91 98765 43210", "EDUCATION",
    "B.Tech CSE, Sample University", "CGPA: 8.4", "SKILLS",
    "Python, ReactJS, Mongo DB, JS, SQL", "PROJECTS", "Placement portal built with Django",
    "CERTIFICATIONS", "Python for Everybody",
]


class PortalTestCase(TransactionTestCase):
    def setUp(self):
        self.student = make_user("asha", "student", course="B.Tech", branch="CSE", graduation_year=2026, cgpa=8.0)
        self.company = make_user("acme", "industry", verified=True)
        self.college = make_user("campus", "college", verified=True)
        self.admin = User.objects.create_superuser("root", "root@example.com", "Str0ng-pass!")
        self.python = get_or_create_skill("Python")
        self.sql = get_or_create_skill("SQL")

    def opening(self, **kwargs):
        defaults = dict(title="Backend Intern", company=self.company, opportunity_type="internship",
                        description="Build backend services with Python and SQL for our team.")
        defaults.update(kwargs)
        opp = Opportunity.objects.create(**defaults)
        opp.required_skills.set([self.python, self.sql])
        return opp

    def login(self, user):
        self.client.force_login(user)


class SkillCatalogTests(PortalTestCase):
    def test_aliases_are_normalised(self):
        for raw in ("ReactJS", "React.js", "react js"):
            self.assertEqual(normalize_skill_name(raw), "React")
        self.assertEqual(normalize_skill_name("JS"), "JavaScript")
        self.assertEqual(normalize_skill_name("Mongo DB"), "MongoDB")
        self.assertEqual(normalize_skill_name("Obscure Tool"), "Obscure Tool")

    def test_same_canonical_skill_row_is_reused(self):
        a = get_or_create_skill("ReactJS")
        b = get_or_create_skill("React.js")
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(Skill.objects.filter(name="React").count(), 1)


class ResumeParserTests(PortalTestCase):
    def test_extracts_fields_without_inventing(self):
        draft = parse_pdf("cv.pdf", make_pdf(RESUME_LINES))
        self.assertEqual(draft["email"], "asha@example.com")
        self.assertIn("98765", draft["phone"])
        self.assertEqual(draft["cgpa"], "8.4")
        self.assertEqual(draft["skills"], ["Django", "JavaScript", "MongoDB", "Python", "React", "SQL"])
        self.assertTrue(draft["projects"])

    def test_missing_sections_stay_blank(self):
        draft = parse_resume_text("Some Person\nJust a paragraph of text without any headings or contacts.")
        self.assertEqual(draft["email"], "")
        self.assertEqual(draft["cgpa"], "")
        self.assertEqual(draft["skills"], [])

    def test_invalid_files_fail_safely(self):
        with self.assertRaises(ResumeParseError):
            parse_pdf("cv.txt", b"%PDF-1.4")
        with self.assertRaises(ResumeParseError):
            parse_pdf("cv.pdf", b"not a pdf at all")
        with self.assertRaises(ResumeParseError):
            parse_pdf("cv.pdf", b"%PDF-1.4 corrupt")
        with self.assertRaises(ResumeParseError):
            parse_pdf("cv.pdf", b"%PDF" + b"0" * (6 * 1024 * 1024))
        with self.assertRaises(ResumeParseError):  # image-only / empty text
            parse_pdf("cv.pdf", make_pdf([]))


class EligibilityAndMatchTests(PortalTestCase):
    def test_hard_eligibility(self):
        opp = self.opening(min_cgpa=8.5, eligible_branches="CSE, IT", eligible_years="2026")
        result = check_eligibility(self.student.profile, opp)
        self.assertFalse(result["eligible"])  # CGPA 8.0 < 8.5
        opp.min_cgpa = 7.5
        self.assertTrue(check_eligibility(self.student.profile, opp)["eligible"])
        opp.eligible_branches = "ECE"
        self.assertFalse(check_eligibility(self.student.profile, opp)["eligible"])

    def test_expired_or_draft_is_not_eligible(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        self.assertFalse(check_eligibility(self.student.profile, self.opening(deadline=yesterday))["eligible"])
        self.assertFalse(check_eligibility(self.student.profile, self.opening(is_draft=True))["eligible"])

    def test_weighted_match_score(self):
        opp = self.opening(min_proficiency="Intermediate", skill_weights=json.dumps({"Python": 3, "SQL": 1}))
        StudentSkill.objects.create(student=self.student, skill=self.python, level="Advanced")
        StudentSkill.objects.create(student=self.student, skill=self.sql, level="Beginner")
        match = evaluate_match(self.student, opp)
        # Python s=1 (w3), SQL s=0.5 (w1) -> (3 + 0.5) / 4 = 87.5% -> 88
        self.assertEqual(match["percent"], 88)
        self.assertEqual(match["matched"], ["Python"])
        self.assertEqual(match["weaker"][0]["name"], "SQL")
        self.assertEqual(match["missing"], [])

    def test_missing_skills_score_zero(self):
        self.assertEqual(evaluate_match(self.student, self.opening())["percent"], 0)


class LifecycleTests(PortalTestCase):
    def setUp(self):
        super().setUp()
        self.app = Application.objects.create(student=self.student, opportunity=self.opening())

    def test_transition_table(self):
        self.assertEqual(allowed_next("Applied", "student"), ["Withdrawn"])
        self.assertNotIn("Selected", allowed_next("Applied", "industry"))
        self.assertEqual(allowed_next("Rejected", "industry"), [])

    def test_invalid_transition_rejected(self):
        with self.assertRaises(TransitionError):
            change_status(self.app, "Selected", self.company, "industry")
        with self.assertRaises(TransitionError):  # students cannot make recruiter decisions
            change_status(self.app, "Shortlisted", self.student, "student")

    def test_history_and_notification(self):
        change_status(self.app, "Shortlisted", self.company, "industry")
        h = ApplicationStatusHistory.objects.get(application=self.app)
        self.assertEqual((h.from_status, h.to_status, h.changed_by), ("Applied", "Shortlisted", self.company))
        self.assertTrue(Notification.objects.filter(recipient=self.student).exists())

    def test_interview_requires_future_time(self):
        change_status(self.app, "Shortlisted", self.company, "industry")
        with self.assertRaises(TransitionError):
            change_status(self.app, "Interview Scheduled", self.company, "industry")
        with self.assertRaises(TransitionError):
            change_status(self.app, "Interview Scheduled", self.company, "industry",
                          interview_at=timezone.now() - timedelta(hours=1))
        change_status(self.app, "Interview Scheduled", self.company, "industry",
                      interview_at=timezone.now() + timedelta(days=2), interview_details="Google Meet")
        self.assertEqual(self.app.status, "Interview Scheduled")

    def test_offer_response(self):
        for status in ("Shortlisted", "Selected"):
            change_status(self.app, status, self.company, "industry")
        change_status(self.app, "Offer Accepted", self.student, "student")
        self.assertEqual(self.app.status, "Offer Accepted")
        with self.assertRaises(TransitionError):
            change_status(self.app, "Rejected", self.company, "industry")


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class WorkflowViewTests(PortalTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEST_MEDIA, ignore_errors=True)

    def post_opening(self, **extra):
        data = {"title": "Python Intern", "opportunity_type": "internship", "min_proficiency": "Beginner",
                "description": "Work on Django services and APIs with our engineering team.",
                "required_skills": [self.python.pk], "is_active": "on", "action": "publish"}
        data.update(extra)
        return self.client.post(reverse("opportunity_create"), data)

    # ---- company publishing + visibility
    def test_unverified_company_cannot_publish(self):
        unverified = make_user("newco", "industry", verified=False)
        self.login(unverified)
        self.post_opening()
        opp = Opportunity.objects.get(company=unverified)
        self.assertTrue(opp.is_draft)
        self.assertNotIn(opp.pk, [o.pk for o in visible_opportunities()])

    def test_verified_company_publishes_and_student_sees_it(self):
        self.login(self.company)
        self.post_opening()
        opp = Opportunity.objects.get(company=self.company)
        self.assertFalse(opp.is_draft)
        self.login(self.student)
        response = self.client.get(reverse("opportunity_list"))
        self.assertContains(response, "Python Intern")

    def test_draft_closed_expired_removed_hidden(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        hidden = [self.opening(title="Draft one", is_draft=True), self.opening(title="Closed one", is_active=False),
                  self.opening(title="Expired one", deadline=yesterday), self.opening(title="Removed one", is_removed=True)]
        shown = self.opening(title="Visible one")
        self.login(self.student)
        listing = self.client.get(reverse("opportunity_list")).content.decode()
        self.assertIn("Visible one", listing)
        for opp in hidden:
            self.assertNotIn(opp.title, listing)
            self.assertEqual(self.client.get(reverse("opportunity_detail", args=[opp.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("opportunity_detail", args=[shown.pk])).status_code, 200)

    def test_search_and_pagination(self):
        for i in range(11):
            self.opening(title=f"Role number {i}")
        self.login(self.student)
        self.assertContains(self.client.get(reverse("opportunity_list")), "Page 1 of 2")
        self.assertContains(self.client.get(reverse("opportunity_list"), {"q": "number 7"}), "Role number 7")

    # ---- applications
    def test_apply_once_and_snapshot(self):
        opp = self.opening()
        self.login(self.student)
        self.client.post(reverse("apply_opportunity", args=[opp.pk]))
        self.client.post(reverse("apply_opportunity", args=[opp.pk]))
        self.assertEqual(Application.objects.filter(student=self.student, opportunity=opp).count(), 1)
        app = Application.objects.get(student=self.student)
        self.assertIsNotNone(app.match_score)
        self.assertEqual(app.history.count(), 1)
        self.assertTrue(Notification.objects.filter(recipient=self.company).exists())

    def test_ineligible_student_cannot_apply(self):
        opp = self.opening(min_cgpa=9.5)
        self.login(self.student)
        self.client.post(reverse("apply_opportunity", args=[opp.pk]))
        self.assertEqual(Application.objects.count(), 0)

    def test_recruiter_updates_status_and_student_is_notified(self):
        opp = self.opening()
        app = Application.objects.create(student=self.student, opportunity=opp)
        self.login(self.company)
        self.client.post(reverse("application_update", args=[app.pk]), {"status": "Shortlisted"})
        app.refresh_from_db()
        self.assertEqual(app.status, "Shortlisted")
        self.client.post(reverse("application_update", args=[app.pk]), {"status": "Applied"})  # invalid
        app.refresh_from_db()
        self.assertEqual(app.status, "Shortlisted")
        self.login(self.student)
        self.assertContains(self.client.get(reverse("notifications")), "Shortlisted")
        self.assertContains(self.client.get(reverse("my_applications")), "Shortlisted")

    def test_student_withdraw(self):
        app = Application.objects.create(student=self.student, opportunity=self.opening())
        self.login(self.student)
        self.client.post(reverse("application_respond", args=[app.pk]), {"status": "Withdrawn"})
        app.refresh_from_db()
        self.assertEqual(app.status, "Withdrawn")

    # ---- authorization
    def test_cross_role_and_cross_owner_access_blocked(self):
        other = make_user("othercorp", "industry", verified=True)
        app = Application.objects.create(student=self.student, opportunity=self.opening())
        self.login(other)
        self.assertEqual(self.client.get(reverse("application_detail", args=[app.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("application_update", args=[app.pk]), {"status": "Rejected"}).status_code, 404)
        self.login(self.student)
        self.assertEqual(self.client.get(reverse("applications_manage")).status_code, 302)  # redirected away
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)
        self.login(self.company)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)
        self.assertEqual(self.client.post(reverse("apply_opportunity", args=[app.opportunity.pk])).status_code, 302)
        self.assertEqual(Application.objects.count(), 1)

    # ---- resume
    def test_resume_upload_review_confirm(self):
        self.login(self.student)
        upload = SimpleUploadedFile("cv.pdf", make_pdf(RESUME_LINES), content_type="application/pdf")
        response = self.client.post(reverse("resume_upload"), {"file": upload})
        resume = Resume.objects.get(student=self.student)
        self.assertRedirects(response, reverse("resume_review", args=[resume.pk]))
        self.assertEqual(StudentSkill.objects.filter(student=self.student).count(), 0)  # nothing saved yet
        page = self.client.get(reverse("resume_review", args=[resume.pk]))
        self.assertContains(page, "Python")
        self.client.post(reverse("resume_review", args=[resume.pk]), {
            "phone": "9123456789", "cgpa": "8.4", "projects": "Placement portal", "certifications": "",
            "extra_skills": "Docker",
            # detected order: Django, JavaScript, MongoDB, Python, React, SQL
            "skill_1": "on", "skill_2": "on",
            **{f"level_{i}": "Beginner" for i in range(6)},
        })
        resume.refresh_from_db()
        self.assertEqual(resume.status, "confirmed")
        names = dict(StudentSkill.objects.filter(student=self.student).values_list("skill__name", "source"))
        self.assertEqual(names.get("JavaScript"), "resume")
        self.assertEqual(names.get("MongoDB"), "resume")
        self.assertEqual(names.get("Docker"), "self")
        self.assertNotIn("Python", names)  # not ticked -> not saved
        self.assertFalse(StudentSkill.objects.get(student=self.student, skill__name="MongoDB").is_verified)
        self.student.profile.refresh_from_db()
        self.assertEqual(self.student.profile.phone, "9123456789")

    def test_invalid_resume_upload_rejected(self):
        self.login(self.student)
        bad = SimpleUploadedFile("cv.pdf", b"this is not a pdf", content_type="application/pdf")
        self.client.post(reverse("resume_upload"), {"file": bad})
        self.assertEqual(Resume.objects.count(), 0)

    def test_resume_files_are_private(self):
        self.login(self.student)
        self.client.post(reverse("resume_upload"), {"file": SimpleUploadedFile("cv.pdf", make_pdf(RESUME_LINES))})
        resume = Resume.objects.get(student=self.student)
        url = reverse("resume_download", args=[resume.pk])
        self.assertEqual(self.client.get(url).status_code, 200)       # owner
        self.login(make_user("peer", "student"))
        self.assertEqual(self.client.get(url).status_code, 403)       # another student
        self.login(self.company)
        self.assertEqual(self.client.get(url).status_code, 403)       # recruiter without an application
        Application.objects.create(student=self.student, opportunity=self.opening())
        self.assertEqual(self.client.get(url).status_code, 200)       # recruiter with an application
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)       # anonymous -> login

    # ---- skill passport / gap
    def test_skill_form_normalises_and_keeps_verified_level(self):
        self.login(self.student)
        self.client.post(reverse("skills"), {"skill_name": "ReactJS", "level": "Beginner", "evidence": "college project"})
        row = StudentSkill.objects.get(student=self.student, skill__name="React")
        self.assertEqual((row.source, row.evidence), ("self", "college project"))
        row.source = "institution"
        row.save()
        self.client.post(reverse("skills"), {"skill_name": "React.js", "level": "Advanced"})
        row.refresh_from_db()
        self.assertEqual(row.level, "Beginner")

    def test_skill_gap_and_roadmap_live_inside_skill_mapping(self):
        self.login(self.student)
        StudentSkill.objects.create(student=self.student, skill=self.python, level="Beginner")
        self.client.post(reverse("skill_mapping"), {"role": "Backend Developer"})
        page = self.client.get(reverse("skill_mapping") + "?tab=gap")
        self.assertContains(page, "Backend Developer")
        self.assertContains(page, "Django")          # missing skill
        self.assertContains(page, "Improve Python")  # roadmap step on the same page
        # the old URLs still work and simply redirect to the merged page
        for name in ("skill_gap", "roadmap"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)

    # ---- college
    def test_college_verification_gate_and_skill_verification(self):
        StudentSkill.objects.create(student=self.student, skill=self.python, level="Intermediate")
        unverified = make_user("freshcollege", "college", verified=False)
        self.login(unverified)
        self.assertEqual(self.client.get(reverse("reports")).status_code, 302)
        self.assertEqual(self.client.get(reverse("college_analytics")).status_code, 302)
        self.login(self.college)
        self.assertEqual(self.client.get(reverse("reports")).status_code, 200)
        self.assertContains(self.client.get(reverse("college_analytics")), "Skill")
        row = StudentSkill.objects.get(student=self.student)
        self.client.post(reverse("college_verify_skill", args=[self.student.pk, row.pk]))
        row.refresh_from_db()
        self.assertTrue(row.is_verified)
        self.assertTrue(AuditLog.objects.filter(action="skill_verified").exists())

    def test_analytics_numbers_come_from_records(self):
        opp = self.opening()
        StudentSkill.objects.create(student=self.student, skill=self.python, level="Intermediate")
        Application.objects.create(student=self.student, opportunity=opp, status="Selected")
        from .services.analytics import institution_analytics
        data = institution_analytics()
        self.assertEqual(data["total_students"], 1)
        self.assertEqual(data["placed_students"], 1)
        gap = {g["skill"]: g for g in data["gaps"]}
        self.assertEqual(gap["SQL"]["lacking"], 1)
        self.assertEqual(gap["Python"]["lacking"], 0)

    # ---- platform admin
    def test_admin_login_requires_superuser(self):
        response = self.client.post(reverse("login"), {"username": "asha", "password": "Str0ng-pass!", "role": "admin"})
        self.assertEqual(response.status_code, 200)  # form re-rendered with error
        response = self.client.post(reverse("login"), {"username": "root", "password": "Str0ng-pass!", "role": "admin"})
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("admin_dashboard"), fetch_redirect_response=False)

    def test_admin_verifies_moderates_and_audits(self):
        newco = make_user("newco", "industry", verified=False)
        opp = self.opening()
        self.login(self.admin)
        self.client.post(reverse("admin_verify", args=[newco.profile.pk]), {"decision": "approve"})
        newco.profile.refresh_from_db()
        self.assertTrue(newco.profile.is_verified)
        ListingReport.objects.create(opportunity=opp, reporter=self.student, reason="Looks suspicious")
        self.client.post(reverse("admin_moderate_opportunity", args=[opp.pk]), {"decision": "remove"})
        opp.refresh_from_db()
        self.assertTrue(opp.is_removed)
        self.assertEqual(ListingReport.objects.get(opportunity=opp).status, "resolved")
        self.assertNotIn(opp.pk, [o.pk for o in visible_opportunities()])
        for name in ("admin_dashboard", "admin_users", "admin_verifications", "admin_moderation", "admin_audit"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertGreaterEqual(AuditLog.objects.count(), 2)
        self.client.post(reverse("admin_toggle_user", args=[self.student.pk]))
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_active)

    def test_student_report_listing(self):
        opp = self.opening()
        self.login(self.student)
        self.client.post(reverse("report_listing", args=[opp.pk]), {"reason": "Fake company"})
        self.client.post(reverse("report_listing", args=[opp.pk]), {"reason": "Fake company again"})
        self.assertEqual(ListingReport.objects.filter(opportunity=opp).count(), 1)

    def test_company_actions(self):
        opp = self.opening()
        self.login(self.company)
        self.client.post(reverse("opportunity_action", args=[opp.pk]), {"action": "close"})
        opp.refresh_from_db()
        self.assertFalse(opp.is_open)
        self.client.post(reverse("opportunity_action", args=[opp.pk]), {"action": "reopen"})
        opp.refresh_from_db()
        self.assertTrue(opp.is_open)
        self.client.post(reverse("opportunity_action", args=[opp.pk]), {"action": "archive"})
        opp.refresh_from_db()
        self.assertTrue(opp.is_archived)
        other = make_user("rival", "industry", verified=True)
        self.login(other)
        self.assertEqual(self.client.post(reverse("opportunity_action", args=[opp.pk]), {"action": "publish"}).status_code, 404)


class PageSmokeTests(PortalTestCase):
    """Every page renders for the role that owns it."""
    def test_pages_render(self):
        opp = self.opening()
        app = Application.objects.create(student=self.student, opportunity=opp)
        StudentSkill.objects.create(student=self.student, skill=self.python, level="Beginner")
        pages = {
            self.student: [("dashboard", []), ("profile_edit", []), ("skills", []), ("skill_mapping", []),
                           ("resume_upload", []), ("my_applications", []),
                           ("notifications", []), ("opportunity_detail", [opp.pk])],
            self.company: [("dashboard", []), ("profile_edit", []), ("opportunity_create", []),
                           ("opportunity_edit", [opp.pk]), ("applications_manage", []),
                           ("application_detail", [app.pk])],
            self.college: [("dashboard", []), ("reports", []), ("college_analytics", []),
                           ("college_student_detail", [self.student.pk])],
            self.admin: [("dashboard", [])],
        }
        for user, items in pages.items():
            self.login(user)
            for name, args in items:
                response = self.client.get(reverse(name, args=args), follow=True)
                self.assertEqual(response.status_code, 200, f"{user.username}:{name}")



class AuthUxTests(PortalTestCase):
    """Email login, role dropdown, phone and password rules."""
    PASSWORD = "Str0ng-pass!"

    def register_payload(self, **extra):
        data = {"role": "student", "full_name": "New Student", "email": "new@example.com", "phone": "9876543210",
                "organization": "Sample Univ", "course": "B.Tech", "graduation_year": "2027",
                "password1": self.PASSWORD, "password2": self.PASSWORD}
        data.update(extra)
        return data

    def test_login_with_email_any_case(self):
        response = self.client.post(reverse("login"), {"username": "ASHA@Example.com", "password": self.PASSWORD, "role": "student"})
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)

    def test_wrong_role_and_wrong_password_rejected(self):
        r = self.client.post(reverse("login"), {"username": "asha@example.com", "password": self.PASSWORD, "role": "industry"})
        self.assertContains(r, "does not match")
        r = self.client.post(reverse("login"), {"username": "asha@example.com", "password": "nope", "role": "student"})
        self.assertContains(r, "Incorrect email or password")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_role_is_required_dropdown(self):
        page = self.client.get(reverse("login"))
        self.assertContains(page, "<select")
        r = self.client.post(reverse("login"), {"username": "asha@example.com", "password": self.PASSWORD})
        self.assertContains(r, "select your account type")

    def test_login_lockout_after_repeated_failures(self):
        from django.core.cache import cache
        cache.clear()
        for _ in range(5):
            self.client.post(reverse("login"), {"username": "asha@example.com", "password": "bad", "role": "student"})
        r = self.client.post(reverse("login"), {"username": "asha@example.com", "password": self.PASSWORD, "role": "student"})
        self.assertContains(r, "Too many failed attempts")
        cache.clear()

    def test_phone_rules(self):
        from django.core.exceptions import ValidationError
        from .validators import normalize_phone
        self.assertEqual(normalize_phone("98765 43210"), "9876543210")
        self.assertEqual(normalize_phone("+91 98765-43210"), "+919876543210")
        self.assertEqual(len(normalize_phone("+919876543210")), 13)
        for bad in ("12345", "98765432101", "+9198765432101", "5876543210", "abcdefghij", "+9109876543210"):
            with self.assertRaises(ValidationError, msg=bad):
                normalize_phone(bad)

    def test_register_validates_phone_and_password(self):
        r = self.client.post(reverse("register"), self.register_payload(phone="123"))
        self.assertContains(r, "10-digit")
        for weak in ("password1", "Password1", "Password!", "passw0rd!", "Sh0rt!"):
            r = self.client.post(reverse("register"), self.register_payload(password1=weak, password2=weak))
            self.assertFalse(User.objects.filter(email="new@example.com").exists(), weak)
        r = self.client.post(reverse("register"), self.register_payload(phone="+91 98765 43210"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(User.objects.get(email="new@example.com").profile.phone, "+919876543210")

    def test_company_register_is_unverified_unless_flag(self):
        payload = self.register_payload(role="industry", email="hr@corp.com", designation="HR", website="https://corp.com")
        self.client.post(reverse("register"), payload)
        self.assertFalse(User.objects.get(email="hr@corp.com").profile.is_verified)

    def test_drawer_in_header_for_logged_in_user(self):
        self.login(self.student)
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, 'id="account-drawer"')
        self.assertContains(page, "Skill mapping")
        self.assertNotContains(page, "Skill Gap</a>")

    def test_profile_edit_changes_name_and_validates_phone(self):
        self.login(self.student)
        base = {"full_name": "Asha Renamed", "organization": "X Univ", "phone": "9123456789", "course": "B.Tech",
                "branch": "CSE", "graduation_year": "2026", "cgpa": "8.1", "target_role": ""}
        r = self.client.post(reverse("profile_edit"), dict(base, phone="12"))
        self.assertContains(r, "10-digit")
        r = self.client.post(reverse("profile_edit"), base)
        self.assertRedirects(r, reverse("profile_edit"), fetch_redirect_response=False)
        self.student.refresh_from_db()
        self.assertEqual(self.student.first_name, "Asha")
        self.assertEqual(self.student.last_name, "Renamed")

    def test_admin_without_profile_can_open_profile_page_safely(self):
        self.login(self.admin)
        self.assertEqual(self.client.get(reverse("profile_edit"), follow=True).status_code, 200)


class PublishVisibilityTests(PortalTestCase):
    def post_opening(self, action):
        return self.client.post(reverse("opportunity_create"), {
            "title": "Data Intern", "opportunity_type": "internship", "min_proficiency": "Beginner",
            "description": "Work on data pipelines with Python and SQL every day.",
            "action": action, "is_active": "on"})

    def test_unverified_company_publish_stays_draft_and_hidden(self):
        co = make_user("newco2", "industry", verified=False)
        self.login(co)
        self.post_opening("publish")
        self.assertTrue(Opportunity.objects.get(company=co).is_draft)
        self.assertEqual(visible_opportunities().filter(company=co).count(), 0)

    def test_verified_company_publish_visible_to_student_and_college_with_applicant_counts(self):
        self.login(self.company)
        self.post_opening("publish")
        opp = Opportunity.objects.get(company=self.company, title="Data Intern")
        self.assertFalse(opp.is_draft)
        self.login(self.student)
        self.assertContains(self.client.get(reverse("opportunity_list")), "Data Intern")
        self.client.post(reverse("apply_opportunity", args=[opp.pk]))
        self.assertContains(self.client.get(reverse("opportunity_detail", args=[opp.pk])), "1 student applied")
        self.login(self.college)
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Data Intern")
        self.assertContains(page, "1 applicant")
        self.login(self.company)
        self.assertContains(self.client.get(reverse("applications_manage") + f"?opportunity={opp.pk}"), "Asha")

    def test_invalid_opening_shows_errors_not_500(self):
        self.login(self.company)
        r = self.client.post(reverse("opportunity_create"), {"title": "x", "opportunity_type": "job", "description": "short", "action": "publish"})
        self.assertEqual(r.status_code, 200)

    def test_verify_accounts_command(self):
        from django.core.management import call_command
        co = make_user("pendingco", "industry", verified=False)
        call_command("verify_accounts", "--all")
        co.profile.refresh_from_db()
        self.assertTrue(co.profile.is_verified)


class SpecialCharacterTests(PortalTestCase):
    """Regression: names/emails with regex characters (C++, a+b@x.com) must not crash or duplicate."""

    def test_resume_review_with_cpp_skill_twice(self):
        from .services.skill_catalog import get_or_create_skill
        first = get_or_create_skill("C++")
        again = get_or_create_skill("c++")
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(Skill.objects.filter(name="C++").count(), 1)

    def test_resume_review_post_with_cpp(self):
        import json
        self.login(self.student)
        resume = Resume.objects.create(
            student=self.student, original_name="cv.pdf", file="resumes/cv.pdf",
            draft_json=json.dumps({"skills": ["C++", "Python"], "projects": [], "certifications": []}))
        Skill.objects.create(name="C++")
        r = self.client.post(reverse("resume_review", args=[resume.pk]), {
            "phone": "9876543210", "cgpa": "8", "projects": "", "certifications": "",
            "skill_0": "on", "level_0": "Intermediate", "skill_1": "on", "level_1": "Beginner",
            "extra_skills": "c++, Rust"})
        self.assertRedirects(r, reverse("skills"), fetch_redirect_response=False)
        self.assertEqual(Skill.objects.filter(name="C++").count(), 1)
        self.assertTrue(StudentSkill.objects.filter(student=self.student, skill__name="Rust").exists())

    def test_email_with_plus_can_login_and_is_unique(self):
        u = make_user("plusman", "student")
        u.email = "plus+tag@example.com"
        u.save()
        r = self.client.post(reverse("login"), {"username": "Plus+Tag@example.com", "password": "Str0ng-pass!", "role": "student"})
        self.assertRedirects(r, reverse("dashboard"), fetch_redirect_response=False)
        self.client.logout()
        r = self.client.post(reverse("register"), {
            "role": "student", "full_name": "Dup Person", "email": "plus+tag@example.com", "phone": "9876543210",
            "organization": "Univ", "course": "B.Tech", "graduation_year": "2027",
            "password1": "Str0ng-pass!", "password2": "Str0ng-pass!"})
        self.assertContains(r, "already")

    def test_search_with_special_characters(self):
        for q in ("c++", "(", "[", "a.b"):
            self.assertEqual(self.client.get(reverse("opportunity_list"), {"q": q}).status_code, 200, q)


class ApplyButtonTests(PortalTestCase):
    def test_eligible_student_sees_apply_button_and_can_apply(self):
        opp = self.opening()
        self.login(self.student)
        page = self.client.get(reverse("opportunity_detail", args=[opp.pk]))
        self.assertContains(page, "Apply now")
        r = self.client.post(reverse("apply_opportunity", args=[opp.pk]))
        self.assertRedirects(r, reverse("opportunity_detail", args=[opp.pk]), fetch_redirect_response=False)
        self.assertTrue(Application.objects.filter(student=self.student, opportunity=opp).exists())
        self.assertContains(self.client.get(reverse("opportunity_detail", args=[opp.pk])), "Applied")

    def test_ineligible_student_is_told_why_and_can_fix_profile(self):
        opp = self.opening()
        opp.min_cgpa = 9.5
        opp.save()
        self.login(self.student)
        page = self.client.get(reverse("opportunity_detail", args=[opp.pk]))
        self.assertNotContains(page, "Apply now")
        self.assertContains(page, "apply yet")
        self.assertContains(page, reverse("profile_edit"))
        r = self.client.post(reverse("apply_opportunity", args=[opp.pk]))
        self.assertFalse(Application.objects.filter(student=self.student, opportunity=opp).exists())

    def test_register_saves_branch_and_cgpa(self):
        self.client.post(reverse("register"), {
            "role": "student", "full_name": "Cgpa Kid", "email": "cg@example.com", "phone": "9876543210",
            "organization": "U", "course": "B.Tech", "branch": "CSE", "cgpa": "8.4", "graduation_year": "2027",
            "password1": "Str0ng-pass!", "password2": "Str0ng-pass!"})
        p = User.objects.get(email="cg@example.com").profile
        self.assertEqual((p.branch, p.cgpa), ("CSE", 8.4))
