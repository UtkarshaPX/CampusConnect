from django.urls import path
from . import views

urlpatterns = [
    path("register/", views.register, name="register"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("profile/edit/", views.profile_edit, name="profile_edit"),

    path("skills/", views.skills, name="skills"),
    path("skill-mapping/", views.skill_mapping, name="skill_mapping"),
    path("skill-gap/", views.skill_gap, name="skill_gap"),
    path("roadmap/", views.roadmap, name="roadmap"),
    path("roadmap/<str:pk>/update/", views.roadmap_update, name="roadmap_update"),

    # Resume upload / parsing
    path("resume/", views.resume_upload, name="resume_upload"),
    path("resume/<str:pk>/review/", views.resume_review, name="resume_review"),
    path("resume/<str:pk>/download/", views.resume_download, name="resume_download"),

    # Opportunity URLs
    path("opportunities/", views.opportunity_list, name="opportunity_list"),
    path("opportunities/create/", views.opportunity_create, name="opportunity_create"),
    path("opportunities/<str:pk>/edit/", views.opportunity_edit, name="opportunity_edit"),
    path("opportunities/<str:pk>/action/", views.opportunity_action, name="opportunity_action"),
    path("opportunities/<str:pk>/apply/", views.apply_opportunity, name="apply_opportunity"),
    path("opportunities/<str:pk>/save/", views.toggle_saved, name="toggle_saved"),
    path("opportunities/<str:pk>/report/", views.report_listing, name="report_listing"),
    path("opportunities/<str:pk>/", views.opportunity_detail, name="opportunity_detail"),

    # Application URLs
    path("applications/", views.my_applications, name="my_applications"),
    path("applications/manage/", views.applications_manage, name="applications_manage"),
    path("applications/<str:pk>/update/", views.application_update, name="application_update"),
    path("applications/<str:pk>/respond/", views.application_respond, name="application_respond"),
    path("applications/<str:pk>/", views.application_detail, name="application_detail"),

    path("notifications/", views.notifications, name="notifications"),

    # College URLs
    path("college/reports/", views.reports, name="reports"),
    path("college/analytics/", views.college_analytics, name="college_analytics"),
    path("college/students/<str:pk>/", views.college_student_detail, name="college_student_detail"),
    path("college/students/<str:pk>/verify/<str:skill_pk>/", views.college_verify_skill, name="college_verify_skill"),
    path("skills/delete/<str:pk>/", views.delete_skill, name="delete_skill"),

    # Platform admin (superusers only)
    path("platform-admin/", views.admin_dashboard, name="admin_dashboard"),
    path("platform-admin/users/", views.admin_users, name="admin_users"),
    path("platform-admin/users/<str:pk>/toggle/", views.admin_toggle_user, name="admin_toggle_user"),
    path("platform-admin/verifications/", views.admin_verifications, name="admin_verifications"),
    path("platform-admin/verifications/<str:pk>/", views.admin_verify, name="admin_verify"),
    path("platform-admin/moderation/", views.admin_moderation, name="admin_moderation"),
    path("platform-admin/moderation/<str:pk>/", views.admin_moderate_opportunity, name="admin_moderate_opportunity"),
    path("platform-admin/reports/<str:pk>/resolve/", views.admin_resolve_report, name="admin_resolve_report"),
    path("platform-admin/audit/", views.admin_audit, name="admin_audit"),
]
