from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from . import models
from .moderation import finish_review


@admin.register(models.Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ["name", "name_bn", "specialty", "status", "verified"]
    list_filter = ["status", "verified", "active", "specialty"]
    search_fields = ["name", "name_bn", "registration_id"]
    exclude = ["document"]
    readonly_fields = ["verification_file"]

    def save_model(self, request, obj, form, change):
        previous = (
            models.Doctor.objects.select_for_update()
            .filter(pk=obj.pk)
            .values_list("status", flat=True)
            .first()
        )
        super().save_model(request, obj, form, change)
        if previous == "pending" and obj.status in ("approved", "rejected"):
            finish_review(obj)

    def verification_file(self, obj):
        if obj and obj.document:
            return format_html(
                '<a href="{}">Download verification document</a>',
                reverse("document", args=[obj.pk]),
            )
        return "—"


for model in (
    models.Disease,
    models.Symptom,
    models.Closure,
    models.DoctorLeave,
    models.Specialty,
    models.Hospital,
    models.Division,
    models.District,
    models.Upazila,
    models.Area,
    models.Chamber,
    models.Schedule,
    models.Department,
):
    admin.site.register(model)
