from django.contrib import admin
from .models import Appointment, AppointmentPayment, AppointmentPaymentHistory, Favorite, Review, Notification, ConsultationSession, ConsultationMessage

admin.site.register([Favorite, Notification])


@admin.register(AppointmentPayment)
class AppointmentPaymentAdmin(admin.ModelAdmin):
    list_display = ("appointment", "amount", "currency", "status", "order_id", "transaction_id")
    list_filter = ("status", "currency")
    search_fields = ("transaction_id", "appointment__name", "appointment__phone", "appointment__email")
    readonly_fields = tuple(field.name for field in AppointmentPayment._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AppointmentPaymentHistory)
class AppointmentPaymentHistoryAdmin(admin.ModelAdmin):
    list_display = ("payment", "status", "amount", "currency", "transaction_id", "created")
    list_filter = ("status", "currency")
    search_fields = ("transaction_id", "payment__transaction_id", "payment__appointment__name")
    readonly_fields = tuple(field.name for field in AppointmentPaymentHistory._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "phone", "patient", "chamber", "start", "status", "fee", "priority")
    list_filter = ("status", "priority", "consultation", "gender")
    search_fields = ("patient__username", "patient__email", "chamber__name", "chamber__doctor__name", "name", "phone", "email")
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

