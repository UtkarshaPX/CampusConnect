ROLE_LABELS = {
    "student": "Student",
    "industry": "Company / Industry",
    "college": "College / Institution",
}


def notifications(request):
    """Navigation data: unread count plus the avatar/drawer details of the signed-in user."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    from .models import Notification

    profile = getattr(user, "profile", None)
    name = user.get_full_name() or user.username
    parts = [p for p in name.replace("@", " ").split() if p]
    initials = "".join(p[0] for p in parts[:2]).upper() or "U"
    if user.is_superuser:
        role_label = "Super Admin"
    else:
        role_label = ROLE_LABELS.get(getattr(profile, "role", ""), "Member")
    return {
        "unread_count": Notification.objects.filter(recipient=user, is_read=False).count(),
        "nav_name": name,
        "nav_initials": initials,
        "nav_role_label": role_label,
    }
