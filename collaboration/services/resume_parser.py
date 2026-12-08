"""Offline resume processing: PDF validation, text extraction (PyMuPDF), regex field
extraction, section detection and dictionary-based skill detection.

The result is only a *draft*. Missing values stay blank and nothing is invented;
the student must review and confirm everything before it is saved."""
import re

from .skill_catalog import alias_index, normalize_skill_name

MAX_RESUME_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_PAGES = 10


class ResumeParseError(Exception):
    """Raised with a user-friendly message when a resume cannot be processed."""


# ---------------------------------------------------------------- validation
def validate_pdf_bytes(filename, data):
    if not (filename or "").lower().endswith(".pdf"):
        raise ResumeParseError("Only PDF files are accepted.")
    if len(data) == 0:
        raise ResumeParseError("The uploaded file is empty.")
    if len(data) > MAX_RESUME_BYTES:
        raise ResumeParseError("The file is too large. Maximum size is 5 MB.")
    if not data.startswith(b"%PDF"):
        raise ResumeParseError("This file is not a valid PDF document.")


# ---------------------------------------------------------------- extraction
def extract_text_from_pdf(data):
    try:
        import pymupdf
    except ImportError:  # older PyMuPDF releases expose the module as fitz
        import fitz as pymupdf
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise ResumeParseError("The PDF could not be read. It may be corrupt.")
    try:
        if doc.needs_pass:
            raise ResumeParseError("Password-protected PDFs are not supported.")
        pages = []
        for index, page in enumerate(doc):
            if index >= MAX_PAGES:
                break
            pages.append(page.get_text("text"))
    except ResumeParseError:
        raise
    except Exception:
        raise ResumeParseError("The PDF could not be read. It may be corrupt.")
    finally:
        doc.close()
    text = "\n".join(pages).strip()
    if len(text) < 40:
        raise ResumeParseError(
            "No selectable text was found. Scanned/image-only PDFs are not supported yet - "
            "please upload a text-based PDF."
        )
    return text


# ---------------------------------------------------------------- parsing
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<![\d.])(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{2,5}\)?[\s-]?)?\d{3,5}[\s-]?\d{3,5}(?![\d.])")
CGPA_RE = re.compile(r"(?:CGPA|GPA)\s*[:\-]?\s*(\d{1,2}(?:\.\d{1,2})?)", re.I)

SECTION_NAMES = {
    "education": "education", "academic background": "education", "academics": "education",
    "skills": "skills", "technical skills": "skills", "key skills": "skills", "core skills": "skills",
    "projects": "projects", "academic projects": "projects", "personal projects": "projects",
    "certifications": "certifications", "certificates": "certifications", "courses": "certifications",
    "experience": "other", "work experience": "other", "internships": "other", "summary": "other",
    "objective": "other", "career objective": "other", "achievements": "other", "interests": "other",
    "hobbies": "other", "declaration": "other", "languages": "other",
}


def _heading_key(line):
    return re.sub(r"[^a-z ]", "", line.lower()).strip()


def split_sections(text):
    sections = {"education": [], "skills": [], "projects": [], "certifications": []}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        key = _heading_key(line)
        if len(line) <= 40 and key in SECTION_NAMES:
            current = SECTION_NAMES[key]
            continue
        if current in sections:
            sections[current].append(line)
    return sections


def _find_phone(text):
    for match in PHONE_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 10 <= len(digits) <= 13:
            return match.group().strip()
    return ""


def _find_name(text):
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        words = line.split()
        if (2 <= len(words) <= 4 and re.fullmatch(r"[A-Za-z .'-]{3,60}", line)
                and _heading_key(line) not in SECTION_NAMES):
            return line.title() if line.isupper() else line
        return ""  # only the very first non-empty line is considered
    return ""


def _find_skills(text, skills_section_lines):
    index = alias_index()
    found = []

    def add(canonical):
        if canonical not in found:
            found.append(canonical)

    # 1) names/aliases of 3+ characters anywhere in the resume (whole-word match)
    for alias, canonical in index.items():
        if len(alias) < 3:
            continue
        pattern = r"(?<![A-Za-z0-9+#.])" + re.escape(alias) + r"(?![A-Za-z0-9+#])"
        if re.search(pattern, text, re.I):
            add(canonical)
    # 2) short tokens (C, ML, JS ...) only when listed in the Skills section
    for line in skills_section_lines:
        for token in re.split(r"[,;|/\u2022\u00b7\n]+", line):
            token = token.strip(" :-")
            if 1 <= len(token) <= 2 and token.lower() in index:
                add(index[token.lower()])
    return sorted(found)


def parse_resume_text(text):
    sections = split_sections(text)
    emails = EMAIL_RE.findall(text)
    cgpa = ""
    match = CGPA_RE.search(text)
    if match:
        value = float(match.group(1))
        if 0 < value <= 10:
            cgpa = match.group(1)
    return {
        "name": _find_name(text),
        "email": emails[0] if emails else "",
        "phone": _find_phone(text),
        "cgpa": cgpa,
        "education": sections["education"][:12],
        "projects": sections["projects"][:25],
        "certifications": sections["certifications"][:15],
        "skills": _find_skills(text, sections["skills"]),
        "sections_found": [name for name, lines in sections.items() if lines],
    }


def parse_pdf(filename, data):
    """Full pipeline: validate -> extract text -> parse. Returns the draft dict."""
    validate_pdf_bytes(filename, data)
    return parse_resume_text(extract_text_from_pdf(data))


__all__ = ["ResumeParseError", "parse_pdf", "parse_resume_text", "normalize_skill_name"]
