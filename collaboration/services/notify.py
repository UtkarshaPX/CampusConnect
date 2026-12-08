"""Small helpers for in-app notifications and the audit log."""


def notify(user, message, link=""):
    from collaboration.models import Notification
    if user is None:
        return None
    return Notification.objects.create(recipient=user, message=message[:255], link=link[:200])


def audit(actor, action, target="", details=""):
    from collaboration.models import AuditLog
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "pk", None) else None,
        action=action[:60], target=target[:200], details=details[:255],
    )
