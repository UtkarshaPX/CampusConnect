"""Shared validators: phone numbers and password strength."""
import re

from django.core.exceptions import ValidationError

# 10 digits, or a country code (+1 / +91 ...) followed by 10 digits. The longest valid
# value is therefore 13 characters, e.g. +919876543210.
_PHONE_RE = re.compile(r"(?P<cc>\+\d{1,2})?(?P<num>\d{10})")


def normalize_phone(raw):
    """Return a clean phone string (spaces, dashes and brackets removed) or raise ValidationError."""
    value = re.sub(r"[\s\-()]", "", (raw or "").strip())
    match = _PHONE_RE.fullmatch(value)
    if not match:
        raise ValidationError(
            "Enter a 10-digit mobile number, or add a country code such as +91 "
            "(maximum 13 characters, digits only)."
        )
    cc, number = match.group("cc"), match.group("num")
    if cc in (None, "+91") and number[0] not in "6789":
        raise ValidationError("Indian mobile numbers must start with 6, 7, 8 or 9.")
    return (cc or "") + number


PASSWORD_RULES = [
    "At least 8 characters",
    "One uppercase letter (A-Z)",
    "One lowercase letter (a-z)",
    "One number (0-9)",
    "One special character (e.g. @ # $ % !)",
]


class StrongPasswordValidator:
    """Requires upper + lower case letters, a digit and a special character."""

    def validate(self, password, user=None):
        problems = []
        if len(password) > 128:
            problems.append("Password cannot be longer than 128 characters.")
        if not re.search(r"[A-Z]", password):
            problems.append("Password must contain at least one uppercase letter.")
        if not re.search(r"[a-z]", password):
            problems.append("Password must contain at least one lowercase letter.")
        if not re.search(r"\d", password):
            problems.append("Password must contain at least one number.")
        if not re.search(r"[^A-Za-z0-9]", password):
            problems.append("Password must contain at least one special character (e.g. @ # $ % !).")
        if problems:
            raise ValidationError(problems, code="password_too_weak")

    def get_help_text(self):
        return "Your password must contain an uppercase letter, a lowercase letter, a number and a special character."
