from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from accounts.rbac import is_admin
from . import models
from .moderation import finish_review


@admin.register(models.Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ["name", "name_bn", "specialty", "status", "verified", "active"]
    list_filter = ["status", "verified", "active", "specialty", "department"]
    search_fields = ["name", "name_bn", "registration_id", "owner__username", "owner__email"]
    exclude = ["document"]
    readonly_fields = ["verification_file", "views", "created"]

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj and hasattr(obj, "profile_completion") and not is_admin(request.user):
            return (*fields, "status", "active", "verified")
        return fields

    def save_model(self, request, obj, form, change):
        previous = (
            models.Doctor.objects.select_for_update()
            .filter(pk=obj.pk)
            .values_list("status", flat=True)
            .first()
        )
        super().save_model(request, obj, form, change)
        if previous != obj.status and obj.status in ("approved", "rejected"):
            finish_review(obj, request.user)

    def verification_file(self, obj):
        if obj and hasattr(obj, "profile_completion"):
            return format_html('<a href="{}">Review submitted profile</a>', reverse("doctor-profile-review", args=[obj.pk]))
        if obj and obj.document:
            return format_html(
                '<a href="{}">Download verification document</a>',
                reverse("document", args=[obj.pk]),
            )
        return "—"


@admin.register(models.Chamber)
class ChamberAdmin(admin.ModelAdmin):
    list_display = ("name", "doctor", "hospital", "location", "fee", "active")
    list_filter = ("active", "location")
    search_fields = ("name", "doctor__name", "address")

    def get_readonly_fields(self, request, obj=None):
        return ("doctor",) if obj else ()


@admin.register(models.Schedule)
class ScheduleAdmin(admin.ModelAdmin):
    list_display = ("chamber", "weekday", "opens", "closes")
    list_filter = ("weekday",)
    search_fields = ("chamber__name", "chamber__doctor__name")


@admin.register(models.Hospital)
class HospitalAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "location", "verified")
    list_filter = ("kind", "verified")
    search_fields = ("name", "name_bn", "address")


@admin.register(models.Specialty)
class SpecialtyAdmin(admin.ModelAdmin):
    list_display = ("name", "name_bn", "department")
    list_filter = ("department",)
    search_fields = ("name", "name_bn")


@admin.register(models.Disease)
class DiseaseAdmin(admin.ModelAdmin):
    list_display = ("name", "name_bn", "urgent")
    list_filter = ("urgent",)
    search_fields = ("name", "name_bn", "synonyms")
    filter_horizontal = ("specialties", "symptoms")


@admin.register(models.Symptom)
class SymptomAdmin(admin.ModelAdmin):
    list_display = ("name", "name_bn", "urgent")
    list_filter = ("urgent",)
    search_fields = ("name", "name_bn", "synonyms")
    filter_horizontal = ("specialties",)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "synonyms":
            kwargs["help_text"] = "Separate Bangla and English synonyms with commas."
        return super().formfield_for_dbfield(db_field, request, **kwargs)


@admin.register(models.OwnershipClaim)
class OwnershipClaimAdmin(admin.ModelAdmin):
    list_display = ("doctor", "applicant", "status", "created")
    list_filter = ("status",)
    search_fields = ("doctor__name", "applicant__username", "applicant__email")


for model in (
    models.Closure,
    models.DoctorLeave,
    models.Division,
    models.District,
    models.Upazila,
    models.Area,
    models.Department,
    models.ProfileChange,
):
    admin.site.register(model)
