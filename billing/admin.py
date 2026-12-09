from django.contrib import admin
from .models import (
    PatientPayment,
    PatientPlan,
    PatientSubscription,
    Payment,
    PaymentTransaction,
    Plan,
    PlanRequest,
    Subscription,
    WooDoctorOrder,
    WooDoctorPaymentEvent,
)


@admin.register(PatientPlan)
class PatientPlanAdmin(admin.ModelAdmin):
    list_display = ("label", "price_bdt", "days", "active", "booking", "availability", "priority")
    list_filter = ("active", "booking", "availability", "priority")
    search_fields = ("label",)


@admin.register(PatientPayment)
class PatientPaymentAdmin(admin.ModelAdmin):
    list_display = ("id", "patient", "plan", "provider", "reference", "amount", "status", "created")
    list_filter = ("status", "provider", "plan")
    search_fields = ("reference", "patient__username", "patient__email")
    readonly_fields = ("patient", "plan", "reference", "provider", "amount", "days", "created", "reviewer", "reviewed")


@admin.register(PatientSubscription)
class PatientSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("id", "payment", "starts", "expires", "expiry_notified")
    list_filter = ("expiry_notified",)
    search_fields = ("payment__patient__username", "payment__reference")
    readonly_fields = ("payment", "starts", "expires")


@admin.register(PaymentTransaction)
class PaymentTransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "payment", "status", "actor", "created")
    list_filter = ("status",)
    search_fields = ("payment__reference", "actor__username")
    readonly_fields = ("payment", "status", "actor", "created")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register([Subscription, Payment, Plan, PlanRequest])


@admin.register(WooDoctorOrder)
class WooDoctorOrderAdmin(admin.ModelAdmin):
    list_display = ("request", "order_id", "status", "amount", "currency", "transaction_id", "paid_at")
    list_filter = ("status", "currency", "payment_method")
    search_fields = ("transaction_id", "order_id", "request__doctor__name", "request__doctor__review_email")
    readonly_fields = tuple(field.name for field in WooDoctorOrder._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(WooDoctorPaymentEvent)
class WooDoctorPaymentEventAdmin(admin.ModelAdmin):
    list_display = ("order", "status", "amount", "currency", "transaction_id", "occurred_at")
    list_filter = ("status", "currency")
    search_fields = ("order__transaction_id", "transaction_id", "order__request__doctor__name")
    readonly_fields = tuple(field.name for field in WooDoctorPaymentEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
