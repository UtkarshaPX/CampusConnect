"""Application status lifecycle. The backend enforces valid transitions and records
actor, timestamp, previous state and new state for every change."""
from django.utils import timezone

from .notify import audit, notify

# who may move an application from a given status, and to which statuses
RECRUITER_TRANSITIONS = {
    "Applied": ["Under Review", "Shortlisted", "Rejected"],
    "Under Review": ["Shortlisted", "Rejected"],
    "Shortlisted": ["Interview Scheduled", "Selected", "Rejected"],
    "Interview Scheduled": ["Selected", "Rejected"],
}
STUDENT_TRANSITIONS = {
    "Applied": ["Withdrawn"],
    "Under Review": ["Withdrawn"],
    "Shortlisted": ["Withdrawn"],
    "Interview Scheduled": ["Withdrawn"],
    "Selected": ["Offer Accepted", "Offer Declined"],
}


class TransitionError(Exception):
    pass


def allowed_next(status, role):
    table = RECRUITER_TRANSITIONS if role == "industry" else STUDENT_TRANSITIONS if role == "student" else {}
    return table.get(status, [])


def change_status(application, new_status, actor, role, note="", interview_at=None, interview_details=""):
    """Validate and apply a transition. `role` is 'industry' (recruiter) or 'student'."""
    from collaboration.models import ApplicationStatusHistory

    if new_status not in allowed_next(application.status, role):
        raise TransitionError(f"Cannot change status from '{application.status}' to '{new_status}'.")
    if new_status == "Interview Scheduled":
        if not interview_at:
            raise TransitionError("Please provide the interview date and time.")
        if interview_at < timezone.now():
            raise TransitionError("The interview time cannot be in the past.")
        application.interview_at = interview_at
        application.interview_details = (interview_details or "")[:255]

    previous = application.status
    application.status = new_status
    application.save()
    ApplicationStatusHistory.objects.create(
        application=application, from_status=previous, to_status=new_status,
        changed_by=actor, note=(note or "")[:255],
    )
    opp = application.opportunity
    if role == "industry":
        notify(application.student, f"Your application for '{opp.title}' is now: {new_status}.", "/applications/")
        audit(actor, "application_status", f"application:{application.pk}", f"{previous} -> {new_status}")
    else:
        notify(opp.company, f"{application.student.get_full_name() or application.student.username} "
                            f"changed an application for '{opp.title}' to: {new_status}.", "/applications/manage/")
        audit(actor, "application_status", f"application:{application.pk}", f"{previous} -> {new_status}")
    return application
