"""Central skill catalogue: canonical names, aliases, categories, target roles and
the offline learning-resource catalogue. Everything here is plain Python data so
that it works offline (no external API)."""
import re

from django.db import IntegrityError

LEVEL_VALUE = {"Beginner": 1, "Intermediate": 2, "Advanced": 3}

# canonical name -> (category, [aliases])
SKILL_CATALOG = {
    "Python": ("Programming", ["py", "python3", "python 3"]),
    "Java": ("Programming", ["core java", "java se"]),
    "C": ("Programming", ["c language"]),
    "C++": ("Programming", ["cpp", "c plus plus"]),
    "JavaScript": ("Web", ["js", "java script", "ecmascript", "es6"]),
    "TypeScript": ("Web", ["ts"]),
    "HTML": ("Web", ["html5"]),
    "CSS": ("Web", ["css3"]),
    "Bootstrap": ("Web", ["bootstrap 5"]),
    "React": ("Web", ["reactjs", "react.js", "react js"]),
    "Node.js": ("Web", ["nodejs", "node js", "node"]),
    "Django": ("Web", ["django framework"]),
    "Flask": ("Web", []),
    "Laravel": ("Web", []),
    "PHP": ("Programming", []),
    "REST API": ("Web", ["rest", "restful api", "restful apis", "rest apis"]),
    "SQL": ("Database", ["structured query language"]),
    "MySQL": ("Database", ["my sql"]),
    "PostgreSQL": ("Database", ["postgres", "postgre sql"]),
    "MongoDB": ("Database", ["mongo db", "mongo"]),
    "Git": ("Tools", ["git version control"]),
    "GitHub": ("Tools", ["git hub"]),
    "Linux": ("Tools", ["ubuntu"]),
    "Docker": ("Tools", []),
    "Data Structures": ("Computer Science", ["dsa", "data structures and algorithms", "data structure"]),
    "Algorithms": ("Computer Science", ["algorithm"]),
    "OOP": ("Computer Science", ["object oriented programming", "object-oriented programming"]),
    "Operating Systems": ("Computer Science", ["os"]),
    "Computer Networks": ("Computer Science", ["networking"]),
    "Machine Learning": ("AI/ML", ["ml"]),
    "Deep Learning": ("AI/ML", ["dl"]),
    "NLP": ("AI/ML", ["natural language processing"]),
    "Pandas": ("Data", []),
    "NumPy": ("Data", ["numpy"]),
    "Data Analysis": ("Data", ["data analytics"]),
    "Excel": ("Data", ["ms excel", "microsoft excel"]),
    "Power BI": ("Data", ["powerbi"]),
    "Figma": ("Design", []),
    "UI/UX Design": ("Design", ["ui ux", "ui/ux", "ux design", "ui design"]),
    "Communication": ("Soft Skills", ["communication skills"]),
    "Problem Solving": ("Soft Skills", ["problem-solving"]),
    "Teamwork": ("Soft Skills", ["team work"]),
}

# Role -> {skill: minimum level}. Dict order = foundational first (used by roadmap).
ROLE_REQUIREMENTS = {
    "Backend Developer": {
        "Python": "Intermediate", "Data Structures": "Intermediate", "SQL": "Intermediate",
        "Git": "Beginner", "Django": "Intermediate", "REST API": "Intermediate", "MongoDB": "Beginner",
    },
    "Full Stack Developer": {
        "HTML": "Intermediate", "CSS": "Intermediate", "JavaScript": "Intermediate", "Git": "Beginner",
        "SQL": "Beginner", "Django": "Beginner", "React": "Beginner", "REST API": "Beginner",
    },
    "Data Analyst": {
        "Excel": "Intermediate", "SQL": "Intermediate", "Python": "Beginner", "Pandas": "Intermediate",
        "Data Analysis": "Intermediate", "Power BI": "Beginner",
    },
    "Machine Learning Engineer": {
        "Python": "Intermediate", "NumPy": "Intermediate", "Pandas": "Intermediate",
        "Machine Learning": "Intermediate", "Deep Learning": "Beginner", "Git": "Beginner",
    },
    "UI/UX Designer": {
        "Figma": "Intermediate", "UI/UX Design": "Intermediate", "HTML": "Beginner",
        "CSS": "Beginner", "Communication": "Intermediate",
    },
    "Java Developer": {
        "Java": "Intermediate", "OOP": "Intermediate", "Data Structures": "Intermediate",
        "SQL": "Beginner", "Git": "Beginner",
    },
}

# Offline resource catalogue: skill -> list of (title, type, hours, url)
RESOURCE_CATALOG = {
    "Python": [("Python Official Tutorial", "Docs", 10, "https://docs.python.org/3/tutorial/")],
    "Django": [("Django Official Tutorial", "Docs", 8, "https://docs.djangoproject.com/en/5.2/intro/tutorial01/")],
    "HTML": [("MDN Learn Web Development", "Docs", 6, "https://developer.mozilla.org/en-US/docs/Learn")],
    "CSS": [("MDN Learn Web Development", "Docs", 6, "https://developer.mozilla.org/en-US/docs/Learn")],
    "JavaScript": [("MDN JavaScript Guide", "Docs", 10, "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide")],
    "Git": [("Pro Git Book", "Book", 6, "https://git-scm.com/book")],
    "MongoDB": [("MongoDB Manual", "Docs", 6, "https://www.mongodb.com/docs/manual/")],
    "SQL": [("Practice basic SELECT/JOIN/GROUP BY queries", "Practice", 8, "")],
    "Data Structures": [("Implement arrays, linked lists, stacks, queues, trees", "Practice", 20, "")],
    "REST API": [("Build and test a small CRUD API", "Project", 8, "")],
    "Excel": [("Practice pivot tables, lookups and charts", "Practice", 6, "")],
    "Pandas": [("Pandas Getting Started", "Docs", 8, "https://pandas.pydata.org/docs/getting_started/index.html")],
    "NumPy": [("NumPy Quickstart", "Docs", 4, "https://numpy.org/doc/stable/user/quickstart.html")],
    "Machine Learning": [("Build a small scikit-learn classification project", "Project", 20, "")],
    "Figma": [("Recreate three existing app screens in Figma", "Practice", 10, "")],
}
DEFAULT_RESOURCE = ("Build a small project using this skill", "Project", 10, "")

_ALIAS_INDEX = None


def _build_index():
    index = {}
    for canonical, (_cat, aliases) in SKILL_CATALOG.items():
        index[canonical.lower()] = canonical
        for alias in aliases:
            index[alias.lower()] = canonical
    return index


def alias_index():
    global _ALIAS_INDEX
    if _ALIAS_INDEX is None:
        _ALIAS_INDEX = _build_index()
    return _ALIAS_INDEX


def normalize_skill_name(raw):
    """ReactJS / React.js -> React. Unknown names are returned cleaned but unchanged."""
    cleaned = re.sub(r"\s+", " ", (raw or "").strip())
    if not cleaned:
        return ""
    key = cleaned.lower()
    found = alias_index().get(key)
    if found:
        return found
    # Also check aliases stored in the database (added by an admin)
    from collaboration.models import Skill
    for skill in Skill.objects.exclude(aliases=""):
        names = [a.strip().lower() for a in skill.aliases.split(",") if a.strip()]
        if key in names:
            return skill.name
    return cleaned


def category_for(canonical):
    entry = SKILL_CATALOG.get(canonical)
    return entry[0] if entry else ""


def _find_skill(name):
    """Case-insensitive lookup done safely (names like C++ or .NET contain regex characters,
    so the database-side iexact lookup cannot be trusted on MongoDB)."""
    from collaboration.models import Skill
    skill = Skill.objects.filter(name=name).first()
    if skill is not None:
        return skill
    wanted = name.casefold()
    for candidate in Skill.objects.all():
        if candidate.name.casefold() == wanted:
            return candidate
    return None


def get_or_create_skill(raw_name):
    """Return the canonical Skill row for any alias, creating it if needed."""
    from collaboration.models import Skill
    name = normalize_skill_name(raw_name)
    skill = _find_skill(name)
    if skill is None:
        try:
            skill = Skill.objects.create(name=name, category=category_for(name))
        except IntegrityError:
            # Someone (or an earlier row in the same request) created it first - just reuse it.
            skill = _find_skill(name)
            if skill is None:
                raise
    elif not skill.category and category_for(skill.name):
        skill.category = category_for(skill.name)
        skill.save(update_fields=["category"])
    return skill
