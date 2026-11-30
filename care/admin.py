from django.contrib import admin
from .models import Appointment, Favorite, Review, Notification, ConsultationSession, ConsultationMessage

admin.site.register([Favorite, Notification])

@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("id", "patient", "chamber", "start", "status", "fee", "priority")
    list_filter = ("status", "priority", "consultation")
    search_fields = ("patient__username", "patient__email", "chamber__name", "chamber__doctor__name", "name", "phone")
    readonly_fields = tuple(field.name for field in Appointment._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("id", "doctor", "patient", "rating", "approved", "reported", "created")
    readonly_fields = tuple(field.name for field in Review._meta.fields if field.name not in ("approved","reported"))
    list_filter = ("reported", "approved", "rating")
    search_fields = ("doctor__name", "patient__username", "body")

    def has_add_permission(self, request):
        return False


@admin.register(ConsultationSession)
class ConsultationSessionAdmin(admin.ModelAdmin):
    list_display = ("id", "appointment", "method", "is_active")
    list_filter = ("method", "is_active")


admin.site.register(ConsultationMessage)

