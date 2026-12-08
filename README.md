<<<<<<< HEAD
# CampusConnect — Academia–Industry Collaboration Portal

A Django web application connecting students, colleges and industry partners through skill mapping, internships and placement management.

## Technology
- Python 3.10+
- Django 5.2
- Official MongoDB Django Backend (`django-mongodb-backend`)
- PyMongo (installed automatically by the backend)
- MongoDB local server or MongoDB Atlas
- HTML and custom CSS (Bootstrap is not used)

## Implemented modules

### Student
- Register/login with a student role.
- Manage academic profile, phone and resume link.
- Add skills with Beginner, Intermediate or Advanced proficiency.
- Compare skills with company requirements and see match percentage plus missing skills.
- Browse internships and placement openings.
- Apply and track application status.

### Industry / Company
- Register/login with an industry role.
- Publish internship and placement opportunities.
- Specify required skills, eligibility, location, compensation and deadline.
- Edit or close opportunities.
- Review applications and update status.

### College / Admin
- Register/login with a college role.
- Dashboard with student, company and opportunity counts.
- Student activity report with skill and application counts.
- Recent application overview.

### Admin
- Django admin at `/admin/` for managing users, profiles, skills, opportunities and applications.

## Validation included

- Required fields and Django password validators on registration.
- Unique email address and username format checks.
- First/last name character validation.
- Phone number format validation.
- Graduation year range validation (2000–2100).
- Resume URL validation.
- Skill name length and character validation.
- Opportunity title and description length validation.
- Opportunity deadline cannot be in the past.
- Role checks: only students can add skills/apply; only industry accounts can post opportunities.
- Ownership checks: companies can edit only their own opportunities and manage only their own applications.
- Duplicate applications are prevented by a unique model constraint.
- CSRF protection is enabled for POST forms.

## Setup on Windows (local MongoDB)

### 1. Start MongoDB
Install MongoDB Community Server and make sure the MongoDB service is running on `localhost:27017`.
You can verify the server using MongoDB Compass or `mongosh`.

### 2. Extract and open the project
Extract the ZIP and open the `academia_industry_portal` folder in VS Code.

### 3. Create and activate virtual environment

```powershell
py -m venv venv
.\venv\Scripts\activate
```

### 4. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 5. Configure MongoDB
The project defaults to:
- URI: `mongodb://localhost:27017`
- Database: `academia_industry_portal`

For a MongoDB Atlas database, copy `.env.example` to `.env` and set:

```env
MONGODB_URI=mongodb+srv://USERNAME:PASSWORD@YOUR-CLUSTER.mongodb.net/?retryWrites=true&w=majority
MONGODB_NAME=academia_industry_portal
```

Replace the placeholders with your Atlas credentials. Do not share or commit `.env`.

### 6. Generate and apply migrations
The official Django MongoDB backend uses MongoDB-compatible migration files for Django's built-in apps. Run:

```powershell
python manage.py makemigrations admin auth contenttypes
python manage.py makemigrations collaboration
python manage.py migrate
```

If Django reports that built-in migrations already exist, keep the generated files under the `mongo_migrations` directory and continue with `migrate`.

### 7. Create admin account (optional)

```powershell
python manage.py createsuperuser
```

### 8. Start the portal

```powershell
python manage.py runserver
```

Open `http://127.0.0.1:8000/`.

## Demo flow

1. Register an account with role **Industry/Company** and post an opportunity.
2. Register a **Student** account and add skills.
3. Open **Skill Mapping** to view matching and missing skills.
4. Apply to the opportunity.
5. Log in as the company and change the application status.
6. Register/login as **College/Admin** and inspect the student report.


## SkillBridge proposal additions

### Student
- **Resume parser**: upload a text-based PDF at `/resume/`; PyMuPDF + regex + a local skill dictionary extract email, phone, CGPA, projects, certifications and skills. The student reviews and edits the draft, and nothing is saved until confirmed. Resume mentions never get an automatic proficiency (default Beginner, chosen by the student).
- **Skill Passport** (`/skills/`): every skill has a source (self-declared, resume-extracted, assessment-verified, institution-verified), optional evidence and a last-updated date. Aliases are normalised (ReactJS / React.js -> React).
- **Skill gap** (`/skill-gap/`) against a target role and an offline **learning roadmap** (`/roadmap/`) with progress tracking.
- Academic profile now includes branch, CGPA, location, projects and certifications.
- Opportunity search, sorting, pagination, saved openings, eligibility explanation and an explainable weighted match score before applying; apply, withdraw, accept/decline offers and full status history at `/applications/`.
- In-app notifications (`/notifications/`).

### Company
- Save drafts, publish, close, reopen and archive openings. **Only verified companies can publish.**
- Hard eligibility (minimum CGPA, branches, graduation years, deadline) is checked separately from the skill match. Optional skill weights (1-5) and minimum proficiency.
- Candidate detail page with Skill Passport, match explanation, private resume access, interview scheduling and status history. Only valid status transitions are accepted.

### College
- Reports/analytics need a **verified** institution account. Student detail page, institution skill verification, skill supply vs. industry demand, common skill gaps, department-wise distribution, outcomes and company participation. All numbers are calculated from stored records.

### Platform admin (`/platform-admin/`, superusers only)
- Dashboard, user activate/deactivate, company/institution verification, listing moderation (remove/restore, student reports) and audit log. Log in with the **Super Admin** option (create one with `createsuperuser`).

### Status lifecycle
Applied -> Under Review -> Shortlisted -> Interview Scheduled -> Selected -> Offer Accepted / Offer Declined, plus Rejected and Withdrawn. Each change stores actor, time, previous and new status.

### Extra setup after pulling these changes
```powershell
pip install -r requirements.txt
python manage.py makemigrations collaboration   # only if Django reports pending model changes
python manage.py migrate
python manage.py seed_skills                    # loads the skill catalogue
python manage.py createsuperuser                # platform admin
python manage.py test                           # automated tests
```
Resume PDFs are stored in `private_media/` (not publicly served; opened only through a permission-checked view). A text-based sample resume is in `sample_data/sample_resume.pdf`.
After migrating, existing company/college accounts are *unverified*: log in as Super Admin -> Verifications to approve them.

## Notes

- MongoDB is the configured database; SQLite is not used by this version.
- MongoDB must be running and reachable before starting the application.
- This is an academic demonstration project. Before production deployment, set a strong secret key, disable debug mode, configure allowed hosts, enforce HTTPS, and review authentication and operational security.
- Database schema and validation rules may need further refinement to match your institution's final evaluation rubric.


## Latest updates (login, header, skill mapping, publishing)

- **Login** uses your **email address** (the username is auto-generated internally; the super admin can still type the username). The **account type is a dropdown** (Student / Company / College / Super Admin). 5 wrong attempts lock that login for 5 minutes.
- **Registration rules** (shown live on the form):
  - Password: min 8 characters, with uppercase, lowercase, a number and a special character.
  - Phone: 10 digits (Indian numbers start with 6-9), or country code + 10 digits (e.g. `+919876543210`, max 13 characters).
- **Header**: only brand, Opportunities, Dashboard, notifications bell and a **profile avatar**. Tap the avatar to open the side drawer (profile, resume, skills, skill mapping, applications / company and college links / admin links, logout). It works for every role.
- **Skill Mapping** now contains the skill gap, the learning roadmap and the matching openings (tabs). The old `/skill-gap/` and `/roadmap/` URLs redirect there.
- **Profile** page: edit your name, phone and details (`/profile/edit/`).
- **Publishing**: an opening is public only when it is *published* **and** the company is *verified*. Unverified companies always get a draft. Verify a company via Platform Admin -> Verifications, or run
  `python manage.py verify_accounts --all` (or `--email hr@company.com`), or set `AUTO_VERIFY_ACCOUNTS=True` in `.env` for a local demo only.
- Published openings appear to students and colleges; applicant counts are shown on openings, the company sees full applicant lists, the college dashboard shows openings and recent applications.
- `.env` is now loaded automatically (MongoDB Atlas URI, `DJANGO_DEBUG`, `DJANGO_SECRET_KEY`). When `DJANGO_DEBUG=False` a secret key is mandatory and HTTPS/secure cookies are enforced.
=======
# CampusConnect
>>>>>>> 912cbf151a99c96061294ce1fe5664e39cc29b34
