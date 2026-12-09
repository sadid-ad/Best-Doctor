from django.apps import apps
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth.decorators import user_passes_test
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import override
from accounts.rbac import is_admin
from directory.moderation import finish_review
from publishing.i18n import get_lang
from publishing.templatetags.admin_copy import ops_label

# Explicit field lists keep passwords, private files and gateway settlement out of generic forms.
RESOURCES = {
    "patient-payments": ("billing.PatientPayment", []),
    "payment-transactions": ("billing.PaymentTransaction", []),
    "patient-subscriptions": ("billing.PatientSubscription", []),
    "accounts": ("accounts.User", ["first_name", "last_name", "phone", "is_active"]),
    "patient-profiles": ("accounts.PatientProfile", ["phone", "gender", "date_of_birth", "address", "blood_group", "emergency_contact"]),
    "doctors": (
        "directory.Doctor",
        ["status", "active", "verified", "featured", "department", "seo_title", "seo_description"],
    ),
    "departments": (
        "directory.Department",
        ["name", "name_bn", "slug", "description"],
    ),
    "consultation-sessions": (
        "care.ConsultationSession",
        ["method", "meeting_url", "is_active"],
    ),
    "appointments": ("care.Appointment", []),
    "navigation": (
        "publishing.NavigationLink",
        ["label", "path", "position", "placement", "active"],
    ),
    "hospitals": (
        "directory.Hospital",
        [
            "name",
            "name_bn",
            "slug",
            "kind",
            "location",
            "address",
            "description",
            "facilities",
            "departments",
            "email",
            "phone",
            "website",
            "map_url",
            "logo",
            "cover",
            "verified",
        ],
    ),
    "specialties": (
        "directory.Specialty",
        ["name", "name_bn", "slug", "department", "description", "image"],
    ),
    "divisions": ("directory.Division", ["name", "name_bn", "slug"]),
    "districts": ("directory.District", ["name", "name_bn", "slug", "division"]),
    "upazilas": ("directory.Upazila", ["name", "name_bn", "slug", "district"]),
    "areas": ("directory.Area", ["name", "name_bn", "slug", "upazila"]),
    "chambers": (
        "directory.Chamber",
        ["doctor", "name", "clinic_name", "hospital", "address", "location", "area", "map_url", "fee", "phone", "active", "whatsapp", "whatsapp_access"],
    ),
    "schedules": ("directory.Schedule", ["chamber", "weekday", "opens", "closes"]),
    "closures": ("directory.Closure", ["chamber", "date"]),
    "doctor-leave": ("directory.DoctorLeave", ["doctor", "date"]),
    "ownership-claims": ("directory.OwnershipClaim", []),
    "notifications": ("care.Notification", ["user", "message"]),
    "reviews": ("care.Review", ["approved", "reported"]),
    "content": (
        "publishing.Article",
        [
            "kind",
            "name",
            "name_bn",
            "slug",
            "body",
            "description",
            "category",
            "specialty",
            "author",
            "tags",
            "image",
            "published",
        ],
    ),
    "categories": ("publishing.Category", ["name", "name_bn", "slug"]),
    "contacts": ("publishing.Contact", []),
    "subscribers": ("publishing.Subscriber", ["active"]),
    "plans": ("billing.Plan", [
        "code", "label", "label_bn", "monthly_bdt", "monthly_usd", "display_currency",
        "term_months", "chamber_limit", "benefits_en", "benefits_bn",
    ]),
    "billing-requests": ("billing.PlanRequest", []),
    "payments": ("billing.Payment", []),
    "subscriptions": ("billing.Subscription", []),
    "diseases": ("directory.Disease", ["name", "name_bn", "slug", "synonyms", "urgent", "specialties", "symptoms"]),
    "symptoms": ("directory.Symptom", ["name", "name_bn", "slug", "synonyms", "urgent", "specialties"]),
    "patient-plans": ("billing.PatientPlan", ["label", "price_bdt", "days", "active", "instructions", "booking", "availability", "direct_contact", "enhanced_profile", "priority", "support", "history"]),
    "settings": ("publishing.Setting", ["key", "value"]),
    "activity": ("admin.LogEntry", []),
}


def allowed(user, model, action):
    return user.has_perm(f"{model._meta.app_label}.{action}_{model._meta.model_name}")


@user_passes_test(is_admin)
@transaction.atomic
def operations(request, resource=None, pk=None, new=False):
    if resource is None:
        keys = [
            key
            for key, (label, _) in RESOURCES.items()
            if allowed(request.user, apps.get_model(label), "view")
        ]
        return render(request, "operations.html", {"keys": keys})
    if resource not in RESOURCES:
        raise Http404
    label, fields = RESOURCES[resource]
    model = apps.get_model(label)
    if not allowed(request.user, model, "view"):
        raise PermissionDenied
    can_add = (
        bool(fields)
        and resource
        not in ("accounts", "doctors", "reviews", "subscribers", "billing-requests")
        and allowed(request.user, model, "add")
    )
    if pk is None and not new:
        rows = model.objects.order_by("-pk")
        if resource == "accounts" and request.GET.get("role") == "patient":
            rows = rows.filter(role="patient")
        page = Paginator(rows, 30).get_page(
            request.GET.get("page")
        )
        return render(
            request,
            "operations.html",
            {"page": page, "resource": resource, "can_add": can_add},
        )
    if new and not can_add:
        raise PermissionDenied
    rows = model.objects.select_for_update() if resource == "doctors" and request.method == "POST" else model.objects
    obj = None if new else get_object_or_404(rows, pk=pk)
    if resource == "chambers" and obj:
        fields = [field for field in fields if field != "doctor"]
    old_doctor_status = obj.status if resource == "doctors" else None
    can_edit = fields and (can_add if new else allowed(request.user, model, "change"))
    if resource == "accounts" and obj.role == "patient" and request.user.has_perm("accounts.manage_patient_accounts"):
        can_edit = True
    if resource == "accounts" and (
        obj.role == "admin" or obj.is_staff or obj.is_superuser or obj.awaiting_activation
    ):
        can_edit = False
    if not can_edit:
        if request.method == "POST":
            raise PermissionDenied
        names = {
            "accounts": ["username", "email", "role", "is_active"],
            "doctors": ["name", "name_bn", "status", "verified", "active", "specialty"],
            "appointments": ["id", "patient", "chamber", "start", "name", "phone", "email", "age", "gender", "consultation", "visit", "message", "fee", "status"],
        }.get(resource, [f.name for f in model._meta.fields])
        values = [
            (model._meta.get_field(name).verbose_name, getattr(obj, name))
            for name in names
        ]
        return render(
            request,
            "operations.html",
            {"resource": resource, "values": values, "record": obj,
             "appointment_payment": getattr(obj, "payment", None) if resource == "appointments" else None,
             "appointment_payment_history": obj.payment.history.all() if resource == "appointments" and hasattr(obj, "payment") else []},
        )
    # Build the form; patch boolean fields to be non-required so an
    # unchecked checkbox (absent POST key / empty string) saves as False.
    # Also patch CharField/required fields that have existing instance values
    # so partial POST updates don't fail validation.
    from django import forms as _forms
    BaseFormClass = modelform_factory(model, fields=fields)
    _bool_fields = []
    _char_fields = []
    for _fname in fields:
        try:
            _mf = model._meta.get_field(_fname)
            itype = _mf.get_internal_type() if hasattr(_mf, 'get_internal_type') else ''
            if itype == 'BooleanField':
                _bool_fields.append(_fname)
            elif obj and itype in ('CharField', 'TextField') and not _mf.blank:
                # For char fields where instance has a valid value, allow empty post
                _char_fields.append(_fname)
        except Exception:
            pass

    class _PatchedForm(BaseFormClass):
        def full_clean(self):
            if resource == "plans" and self.is_bound:
                omitted = {
                    field: getattr(self.instance, field)
                    for field in ("label_bn", "display_currency", "term_months")
                    if field not in self.data
                }
                if omitted:
                    self.data = self.data.copy()
                    self.data.update(omitted)
            # For char fields not supplied in POST, restore from instance
            if self.instance and self.instance.pk and self.data:
                _data = self.data.copy()
                for _fn in _char_fields:
                    if _fn not in _data or not _data.get(_fn):
                        _inst_val = getattr(self.instance, _fn, None)
                        if _inst_val:
                            _data[_fn] = str(_inst_val)
                self.data = _data
            super().full_clean()

    for _fname in _bool_fields:
        if _fname in _PatchedForm.base_fields:
            _PatchedForm.base_fields[_fname].required = False

    form = _PatchedForm(
        request.POST or None, request.FILES or None, instance=obj
    )
    lang = get_lang(request)
    with override(lang):
        for field in form.fields.values():
            field.label = ops_label(str(field.label), lang)
        valid = form.is_valid()
    if valid:
        if (resource == "doctors" and hasattr(obj, "profile_completion")
                and {"status", "verified", "active"}.intersection(form.changed_data)
                and not is_admin(request.user)):
            raise PermissionDenied
        if resource == "notifications" and new:
            from care.notifications import notify
            obj = notify(form.cleaned_data["user"], form.cleaned_data["message"])
        else:
            obj = form.save()
        if resource == "doctors" and hasattr(obj, "profile_completion") and (
            obj.status != old_doctor_status and obj.status in ("approved", "rejected")
        ):
            finish_review(obj, request.user)
        entry = LogEntry.objects.create(
            user=request.user,
            content_type=ContentType.objects.get_for_model(model),
            object_id=str(obj.pk),
            object_repr=str(obj)[:200],
            action_flag=ADDITION if new else CHANGE,
            change_message=", ".join(form.changed_data),
        )
        if resource == "accounts":
            from care.notifications import notify_admins
            notify_admins("account_activity", key=f"admin-log:{entry.pk}", reference=entry.pk)
        return redirect("ops-list", resource)
    with override(lang):
        return render(request, "admin_workspace/operation_form.html", {"form": form, "resource": resource})
