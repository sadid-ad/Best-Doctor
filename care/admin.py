from django.contrib import admin
from .models import Appointment, Favorite, Review, Notification, ConsultationSession, ConsultationMessage

admin.site.register([Favorite, Notification])

@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("id", "chamber", "start", "status", "priority")
    list_filter = ("status", "priority")
    readonly_fields = tuple(field.name for field in Appointment._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    readonly_fields = tuple(field.name for field in Review._meta.fields if field.name not in ("approved","reported"))
    list_filter = ("reported", "approved")

    def has_add_permission(self, request):
        return False


@admin.register(ConsultationSession)
class ConsultationSessionAdmin(admin.ModelAdmin):
    list_display = ("id", "appointment", "method", "is_active")
    list_filter = ("method", "is_active")


admin.site.register(ConsultationMessage)

