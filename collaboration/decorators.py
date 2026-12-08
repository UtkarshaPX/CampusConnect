from functools import wraps
from django.contrib import messages
from django.shortcuts import redirect

def role_required(*roles):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            profile = getattr(request.user, "profile", None)
            if not request.user.is_authenticated:
                return redirect("login")
            if profile is None or profile.role not in roles:
                messages.error(request, "You do not have permission to access that page.")
                return redirect("dashboard")
            return view_func(request, *args, **kwargs)
        return wrapped
    return decorator


def superadmin_required(view_func):
    """Platform admin pages: superusers only (checked on the server for every request)."""
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if not request.user.is_superuser:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        return view_func(request, *args, **kwargs)
    return wrapped


def verified_required(view_func):
    """College accounts must be verified by a platform admin before seeing student data."""
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        profile = getattr(request.user, "profile", None)
        if profile is None or not profile.is_verified:
            messages.warning(request, "Your account is awaiting verification by a platform administrator.")
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)
    return wrapped
