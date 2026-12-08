from django.contrib import admin
from .models import (
    UserProfile, Skill, StudentSkill, Opportunity, Application,
    ApplicationStatusHistory, Resume, Notification, AuditLog,
    ListingReport, SavedOpportunity, RoadmapItem,
)

@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "organization", "is_verified")
    list_filter = ("role", "is_verified")
    search_fields = ("user__username", "organization")

@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("name", "category")
    search_fields = ("name", "aliases")

@admin.register(StudentSkill)
class StudentSkillAdmin(admin.ModelAdmin):
    list_display = ("student", "skill", "level", "source")
    list_filter = ("source", "level")

@admin.register(Opportunity)
class OpportunityAdmin(admin.ModelAdmin):
    list_display = ("title", "company", "opportunity_type", "is_active", "is_draft", "is_removed", "created_at")
    list_filter = ("opportunity_type", "is_active", "is_draft", "is_removed")
    search_fields = ("title", "company__username")

@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("student", "opportunity", "status", "match_score", "applied_at")
    list_filter = ("status",)

admin.site.register(ApplicationStatusHistory)
admin.site.register(Resume)
admin.site.register(Notification)
admin.site.register(AuditLog)
admin.site.register(ListingReport)
admin.site.register(SavedOpportunity)
admin.site.register(RoadmapItem)
