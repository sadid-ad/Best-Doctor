from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from copy import deepcopy
from .models import PatientProfile, PhoneOTP, User
from .views import send_activation


@admin.action(description="Resend activation email to selected pending accounts")
def resend_activation_action(modeladmin, request, queryset):
    sent_count = 0
    fail_count = 0
    for user in queryset.filter(is_active=False, awaiting_activation=True):
        ok, _err = send_activation(user)
        if ok:
            sent_count += 1
        else:
            fail_count += 1
    if sent_count:
        modeladmin.message_user(
            request, f"Sent activation email to {sent_count} account(s).", messages.SUCCESS
        )
    if fail_count:
        modeladmin.message_user(
            request, f"Failed to send activation email to {fail_count} account(s).", messages.ERROR
        )
    if not sent_count and not fail_count:
        modeladmin.message_user(
            request, "No selected accounts are awaiting activation.", messages.INFO
        )


@admin.register(User)
class AccountAdmin(UserAdmin):
    list_display = (
        "username",
        "email",
        "role",
        "is_active",
        "awaiting_activation",
        "email_verified",
        "phone_verified",
        "is_staff",
        "date_joined",
    )
    list_filter = (
        "role",
        "is_active",
        "awaiting_activation",
        "email_verified",
        "phone_verified",
        "is_staff",
    )
    search_fields = ("username", "email", "first_name", "last_name", "phone")
    actions = [resend_activation_action]
    fieldsets = UserAdmin.fieldsets + (
        (
            "Directory, Role & Verification",
            {
                "fields": (
                    "role",
                    "phone",
                    "gender",
                    "date_of_birth",
                    "awaiting_activation",
                    "email_verified",
                    "phone_verified",
                )
            },
        ),
    )

    def get_fieldsets(self, request, obj=None):
        fields = deepcopy(super().get_fieldsets(request, obj))
        if obj:
            restricted = {"is_staff", "is_superuser", "groups", "user_permissions", "role"}
            for _, options in fields:
                options["fields"] = tuple(field for field in options["fields"] if field not in restricted)
        return fields

    def has_change_permission(self, request, obj=None):
        if obj and (obj.role == "admin" or obj.is_staff or obj.is_superuser):
            return request.user.pk == obj.pk and super().has_change_permission(request, obj)
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj and (obj.role == "admin" or obj.is_staff or obj.is_superuser):
            return False
        return super().has_delete_permission(request, obj)


@admin.register(PatientProfile)
class PatientProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "phone", "gender", "blood_group", "created_at", "updated_at")
    list_filter = ("gender", "blood_group")
    search_fields = ("user__username", "user__email", "user__first_name", "user__last_name", "phone")
    readonly_fields = ("created_at", "updated_at")


@admin.register(PhoneOTP)
class PhoneOTPAdmin(admin.ModelAdmin):
    list_display = ("user", "phone", "attempts", "consumed", "expires_at", "created_at")
    list_filter = ("consumed",)
    search_fields = ("user__username", "phone")
    readonly_fields = ("user", "phone", "code_hash", "created_at", "expires_at", "attempts", "consumed")

    def has_add_permission(self, request):
        return False
