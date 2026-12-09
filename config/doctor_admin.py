from datetime import date

from django import forms
from django.contrib import messages
from django.contrib.admin.models import ADDITION, DELETION, LogEntry
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.db.models import BigIntegerField, Case, CharField, Exists, F, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Cast, Coalesce, Concat, NullIf, Trim
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import get_language, override
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.activity import record_admin_action
from accounts.models import User
from accounts.rbac import admin_required
from billing.forms import PlanRequestForm
from billing.models import Payment, Plan, PlanRequest, Subscription, WooDoctorOrder
from care.models import Appointment
from directory.models import Doctor, DoctorProfileCompletion
from directory.profile_completion import step_form
from directory.profile_forms import STEPS
from publishing.i18n import get_lang
from publishing.templatetags.admin_copy import ops_label
from .payment_admin import doctor_payments


LIST_FIELDS = ("profile_id", "account_id", "display_name", "bangla_name", "email_value",
               "phone_value", "registration", "approval", "plan_code")


def profile_rows(account, doctor=None, draft=None, lang="en"):
    personal = draft.details.get("personal", {}) if draft else {}
    address = draft.details.get("address", {}) if draft else {}

    def name(record):
        if record:
            return (record.name_bn or record.name) if lang == "bn" else record.name
        return ""

    rows = [("Profile and contact", (
        ("Account", account.username if account else ""),
        ("Name", (account.get_full_name() if account else "") or (doctor.name if doctor else "")),
        ("Email", (account.email if account else "") or (doctor.review_email if doctor else "")),
        ("Review email", doctor.review_email if doctor and account and doctor.review_email != account.email else ""),
        ("Phone", (account.phone if account else "") or (doctor.phone if doctor else "")),
        ("Public phone", doctor.phone if doctor and account and doctor.phone != account.phone else ""),
        ("Email verification", ops_label("Verified" if account.email_verified else "Unverified", lang) if account else ""),
        ("Phone verification", ops_label("Verified" if account.phone_verified else "Unverified", lang) if account else ""),
        ("Date of birth", personal.get("birth_date") or (account.date_of_birth if account else "")),
        ("Gender", (doctor.gender if doctor else "") or (account.gender if account else "")),
        ("Account created", account.date_joined if account else None),
    ))]
    if doctor:
        rows.extend([
            ("Professional information", (
                ("Registration number", doctor.registration_id), ("BMDC registration number", draft.bmdc_number if draft else ""),
                ("Specialty", name(doctor.specialty)), ("Department", name(doctor.department)),
                ("Degrees", doctor.degrees), ("Qualifications", doctor.qualifications), ("Experience", doctor.experience),
                ("Languages", doctor.languages), ("Website", doctor.website), ("About", doctor.about),
                ("Designation", doctor.designation), ("Tags", doctor.tags),
                ("Min fee", doctor.min_fee), ("Max fee", doctor.max_fee),
            )),
            ("Location", (
                ("Present address", address.get("present_address")), ("Permanent address", address.get("permanent_address")),
                ("District", name(doctor.location.district) if doctor.location_id else ""),
                ("City", name(doctor.location)), ("Postal code", address.get("postal_code")),
                ("Hospital", name(doctor.hospital)),
            )),
        ])
    return rows


def recent_doctor_activity(user, *, doctor=None, account=None):
    if not user.has_perm("admin.view_logentry"):
        return []
    subjects = Q(pk__in=())
    if doctor:
        subjects |= Q(content_type__app_label="directory", content_type__model="doctor", object_id=str(doctor.pk))
        plan_requests = PlanRequest.objects.filter(doctor=doctor).annotate(log_id=Cast("pk", CharField())).values("log_id")
        subjects |= Q(content_type__app_label="billing", content_type__model="planrequest", object_id__in=plan_requests)
    if account:
        subjects |= Q(content_type__app_label="accounts", content_type__model="user", object_id=str(account.pk))
    return LogEntry.objects.filter(subjects).select_related("user").order_by("-action_time", "-pk")[:10]


@admin_required("directory.view_doctor")
@never_cache
def doctors(request):
    query = request.GET.get("q", "").strip()[:200]
    status = request.GET.get("status", "")
    plan = request.GET.get("plan", "")
    active_plan = Subscription.active().filter(doctor=OuterRef("pk")).order_by("-starts", "-pk")
    profiles = Doctor.objects.order_by().annotate(
        profile_id=F("pk"), account_id=F("owner_id"), display_name=F("name"),
        bangla_name=F("name_bn"), email_value=Coalesce(NullIf("owner__email", Value("")), "review_email"),
        phone_value=Coalesce(NullIf("owner__phone", Value("")), "phone"), registration=F("registration_id"),
        approval=Case(
            When(Q(status="approved") & (Q(active=False) | Q(owner__is_active=False)), then=Value("inactive")),
            default=F("status"),
        ),
        plan_code=Coalesce(Subquery(active_plan.values("plan__code")[:1]), F("requested_plan")),
    )
    accounts = User.objects.filter(role="doctor", doctor__isnull=True).order_by().annotate(
        profile_id=Value(None, output_field=BigIntegerField()), account_id=F("pk"),
        display_name=Coalesce(NullIf(Trim(Concat("first_name", Value(" "), "last_name")), Value("")), "username"),
        bangla_name=Value("", output_field=CharField()), email_value=F("email"), phone_value=F("phone"),
        registration=Value("", output_field=CharField()), plan_code=F("onboarding_plan__code"),
        approval=Case(
            When(is_active=False, awaiting_activation=False, then=Value("inactive")),
            default=Value("onboarding"),
        ),
    )
    if not request.user.has_perm("accounts.view_user"):
        accounts = accounts.none()
    if query:
        profiles = profiles.filter(
            Q(name__icontains=query) | Q(name_bn__icontains=query) | Q(owner__email__icontains=query)
            | Q(review_email__icontains=query) | Q(owner__phone__icontains=query) | Q(phone__icontains=query)
            | Q(registration_id__icontains=query) | Q(profile_completion__bmdc_number__icontains=query)
        )
        accounts = accounts.filter(
            Q(display_name__icontains=query) | Q(email__icontains=query) | Q(phone__icontains=query)
        )
    if status:
        profiles = profiles.filter(approval=status)
        accounts = accounts.filter(approval=status)
    if plan:
        profiles = profiles.filter(plan_code=plan)
        accounts = accounts.filter(plan_code=plan)
    rows = profiles.values(*LIST_FIELDS).union(accounts.values(*LIST_FIELDS)).order_by("display_name", "profile_id", "account_id")
    return render(request, "admin_workspace/doctors.html", {
        "page": Paginator(rows, 25).get_page(request.GET.get("page")),
        "query": query, "selected_status": status, "selected_plan": plan,
        "plans": Plan.objects.filter(code__in=("basic", "standard", "pro")).order_by("code"),
        "statuses": ("pending", "approved", "rejected", "suspended", "inactive", "onboarding"),
    })


@admin_required("directory.view_doctor")
@never_cache
def doctor_registrations(request):
    query = request.GET.get("q", "").strip()[:200]
    rows = (
        Doctor.objects.filter(status__in=("pending", "inactive", "rejected"))
        .select_related("owner", "specialty", "hospital", "profile_completion")
        .order_by("-created", "-pk")
    )
    if query:
        rows = rows.filter(
            Q(name__icontains=query) | Q(owner__email__icontains=query) | Q(review_email__icontains=query)
        )
    page = Paginator(rows, 25).get_page(request.GET.get("page"))
    for doc in page:
        req = PlanRequest.objects.filter(doctor=doc).select_related("woo_order", "plan").order_by("-created").first()
        doc.latest_plan_request = req
        doc.payment_status_label = (
            req.woo_order.status if req and hasattr(req, "woo_order") and req.woo_order else ("free" if doc.requested_plan == "basic" else "pending")
        )
    return render(request, "admin_workspace/doctor_registrations.html", {
        "page": page,
        "query": query,
    })


@admin_required("directory.view_doctor")
@never_cache
def doctor_detail(request, pk):
    if request.method == "POST":
        from .operations import operations
        return operations(request, resource="doctors", pk=pk)
    doctor = get_object_or_404(Doctor.objects.select_related(
        "owner", "specialty", "department", "location__district", "hospital", "profile_completion",
    ), pk=pk)
    draft = getattr(doctor, "profile_completion", None)
    lang = get_lang(request)
    payment_pending = doctor.awaiting_woo_payment()
    reviewable_draft = draft if request.user.has_perm("directory.change_doctor") else None
    context = {"doctor": doctor, "account": doctor.owner, "draft": reviewable_draft,
               "plan": Plan.objects.filter(code=doctor.requested_plan).first(),
               "inactive": not doctor.active or bool(doctor.owner and not doctor.owner.is_active),
               "payment_pending": payment_pending, "public_listing": Doctor.public().filter(pk=pk).exists(),
               "groups": profile_rows(doctor.owner, doctor, reviewable_draft, lang),
               "doctor_activity": recent_doctor_activity(request.user, doctor=doctor, account=doctor.owner)}
    if request.user.has_perm("directory.view_chamber"):
        context["chambers"] = doctor.chambers.select_related("hospital", "location", "area").prefetch_related("schedules")
    if request.user.has_perm("care.view_appointment"):
        context["appointment_page"] = Paginator(
            Appointment.objects.filter(chamber__doctor=doctor).select_related("patient", "chamber").order_by("-start", "-pk"), 15,
        ).get_page(request.GET.get("appointments"))
    if request.user.has_perm("billing.view_subscription"):
        context["current_term"] = Subscription.active().filter(doctor=doctor).select_related("plan").order_by("-starts").first()
        from django.utils import timezone
        now = timezone.now()
        terms = Subscription.objects.filter(doctor=doctor).select_related("plan").annotate(
            settled=Exists(Payment.objects.filter(subscription_id=OuterRef("pk"), status="settled"))
        )
        context["terms"] = terms.annotate(state=Case(
            When(~Q(plan__code="basic") & Q(settled=False), then=Value("revoked")),
            When(starts__gt=now, then=Value("scheduled")),
            When(expires__lte=now, then=Value("expired")),
            default=Value("active"),
        )).order_by("-starts", "-pk")
        context["requests"] = PlanRequest.objects.filter(doctor=doctor).select_related("plan", "woo_order").order_by("-created")
    if request.user.has_perm("billing.view_payment"):
        context["payments"] = doctor_payments(doctor.pk).order_by("-occurred", "-entry_id")[:15]
    return render(request, "admin_workspace/doctor_detail.html", context)


@admin_required("directory.view_doctor", "accounts.view_user")
@never_cache
def doctor_account(request, pk):
    account = get_object_or_404(User.objects.select_related("onboarding_plan"), pk=pk, role="doctor")
    profile_id = Doctor.objects.filter(owner=account).values_list("pk", flat=True).first()
    if profile_id:
        return redirect("admin-doctor-detail", pk=profile_id)
    lang = get_lang(request)
    draft = None
    sections = []
    if request.user.has_perm("directory.change_doctor"):
        draft = DoctorProfileCompletion.objects.filter(owner=account).first()
        if draft:
            for key, labels in STEPS.items():
                form = step_form(draft, key, lang, partial=True, check_saved=True)
                form.full_clean()
                rows = [(label, value) for label, value, upload in form.review_rows() if not upload]
                if rows:
                    sections.append((labels[lang == "bn"], rows))
    return render(request, "admin_workspace/doctor_detail.html", {
        "account": account, "plan": account.onboarding_plan, "draft": draft, "draft_sections": sections,
        "inactive": not account.is_active and not account.awaiting_activation,
        "groups": profile_rows(account, lang=lang),
        "doctor_activity": recent_doctor_activity(request.user, account=account),
    })


@require_POST
@admin_required("directory.change_doctor", "accounts.change_user")
@transaction.atomic
def doctor_account_action(request, pk, action):
    account = get_object_or_404(User.objects.select_for_update(), pk=pk, role="doctor", is_staff=False)
    if Doctor.objects.filter(owner=account).exists():
        raise PermissionDenied
    if action == "delete":
        if not request.user.has_perms(("directory.delete_doctor", "accounts.delete_user")):
            raise PermissionDenied
        try:
            with transaction.atomic():
                record_admin_action(request.user, account, "doctor_deleted", flag=DELETION)
                account.delete()
        except ProtectedError:
            account.is_active = False
            account.awaiting_activation = False
            account.save(update_fields=["is_active", "awaiting_activation"])
            record_admin_action(request.user, account, "doctor_deactivate")
        return redirect("admin-doctors")
    if action not in ("deactivate", "reactivate") or (action == "reactivate" and account.awaiting_activation):
        raise PermissionDenied
    account.is_active = action == "reactivate" and account.email_verified
    account.awaiting_activation = action == "reactivate" and not account.email_verified
    account.save(update_fields=["is_active", "awaiting_activation"])
    record_admin_action(request.user, account, f"doctor_{action}")
    return redirect("admin-doctor-account", pk=pk)


class EditDoctorForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = getattr(self.instance, "profile_completion", None)
        if self.profile:
            personal = self.profile.details.get("personal", {})
            address = self.profile.details.get("address", {})
            self.fields["birth_date"] = forms.DateField(
                label="Date of birth", required=False, initial=personal.get("birth_date", ""),
                widget=forms.DateInput(attrs={"type": "date"}),
            )
            self.fields["bmdc_number"] = forms.CharField(
                label="BMDC registration number", max_length=100, required=False, initial=self.profile.bmdc_number,
            )
            for field, label in (("present_address", "Present address"), ("permanent_address", "Permanent address")):
                self.fields[field] = forms.CharField(
                    label=label, max_length=500, required=False, initial=address.get(field, ""), widget=forms.Textarea,
                )
            self.fields["postal_code"] = forms.RegexField(
                label="Postal code", regex=r"^\d{4}$", max_length=4,
                required=False, initial=address.get("postal_code", ""),
            )

    def clean(self):
        values = super().clean()
        lang = get_language()
        registration = values.get("registration_id")
        others = Doctor.objects.exclude(pk=self.instance.pk)
        if registration and others.filter(
            Q(registration_id__iexact=registration) | Q(profile_completion__bmdc_number__iexact=registration)
        ).exists():
            self.add_error("registration_id", ops_label("This registration number is already in use.", lang))
        bmdc = (values.get("bmdc_number") or "").upper()
        if bmdc and self.profile:
            if (
                len(bmdc) > 100
                or others.filter(registration_id__iexact=bmdc).exists()
                or DoctorProfileCompletion.objects.exclude(pk=self.profile.pk).filter(bmdc_number__iexact=bmdc).exists()
            ):
                self.add_error("bmdc_number", ops_label("Enter a unique BMDC registration number.", lang))
            else:
                values["bmdc_number"] = bmdc
        if values.get("birth_date") and not date(1900, 1, 1) <= values["birth_date"] < date.today():
            self.add_error("birth_date", ops_label("Enter a valid date of birth.", lang))
        low, high = values.get("min_fee"), values.get("max_fee")
        if low is not None and high is not None and low > high:
            self.add_error("max_fee", ops_label("Maximum fee must cover the minimum fee.", lang))
        return values

    def save_profile(self):
        doctor = self.save()
        if self.profile:
            values = self.cleaned_data
            birth_date = values["birth_date"]
            self.profile.details.setdefault("personal", {}).update(birth_date=birth_date.isoformat() if birth_date else "")
            address = self.profile.details.setdefault("address", {})
            address.update({name: values[name] for name in ("present_address", "permanent_address", "postal_code")})
            self.profile.details.setdefault("professional", {}).update(bmdc=values["bmdc_number"])
            self.profile.bmdc_number = values["bmdc_number"] or None
            self.profile.save(update_fields=["details", "bmdc_number"])
        return doctor

    class Meta:
        model = Doctor
        fields = (
            "name", "name_bn", "review_email", "phone", "gender", "registration_id",
            "degrees", "qualifications", "specialty", "department", "experience", "about",
            "location", "hospital", "languages", "website", "tags", "min_fee", "max_fee",
        )


@admin_required("directory.view_doctor", "directory.change_doctor")
@never_cache
@transaction.atomic
def edit_doctor(request, pk):
    doctor = get_object_or_404(Doctor.objects.select_for_update(), pk=pk)
    lang = get_lang(request)
    with override(lang):
        form = EditDoctorForm(request.POST or None, instance=doctor)
        for field in form.fields.values():
            field.label = ops_label(str(field.label), lang)
            if isinstance(field, forms.ModelChoiceField):
                field.label_from_instance = lambda item: (item.name_bn or item.name) if lang == "bn" else item.name
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    if form.changed_data:
                        form.save_profile()
                        record_admin_action(request.user, doctor, "doctor_edited")
            except IntegrityError:
                form.add_error(None, ops_label("This registration number is already in use.", lang))
            else:
                return redirect("admin-doctor-detail", pk=pk)
        return render(request, "admin_workspace/form.html", {
            "doctor": doctor, "form": form, "heading": "Edit doctor", "button": "Save",
        })


@admin_required("directory.view_doctor", "directory.change_doctor", "billing.add_planrequest")
@transaction.atomic
def change_doctor_plan(request, pk):
    doctor = get_object_or_404(Doctor.objects.select_for_update(), pk=pk, status="approved")
    lang = get_lang(request)
    with override(lang):
        form = PlanRequestForm(request.POST or None)
        form.fields["plan"].label = ops_label("Subscription plan", lang)
        form.fields["plan"].label_from_instance = lambda plan: ops_label(plan.label, lang)
        form.fields["months"].label = ops_label("Billing duration (months)", lang)
        if form.is_valid():
            plan = form.cleaned_data["plan"]
            months = form.cleaned_data["months"]
            online = plan.code != "basic" and hasattr(doctor, "profile_completion")
            if plan.chamber_limit is not None and doctor.chambers.filter(active=True).count() > plan.chamber_limit:
                form.add_error("plan", ops_label("This plan does not cover the doctor's current chambers.", lang))
            elif online and (not plan.monthly_usd or plan.monthly_usd <= 0):
                form.add_error("plan", ops_label("Configure the plan price first.", lang))
            else:
                record, created = PlanRequest.objects.get_or_create(
                    doctor=doctor, status="pending", defaults={
                        "plan": plan, "months": months,
                        "quoted_usd": plan.monthly_usd * months if online else None,
                    },
                )
                if created:
                    if online:
                        WooDoctorOrder.objects.create(request=record, requires_profile_review=False)
                    record_admin_action(request.user, doctor, "doctor_plan_requested", flag=ADDITION)
                    messages.success(request, ops_label("Plan request saved.", lang))
                    return redirect("admin-doctor-detail", pk=pk)
                form.add_error(None, ops_label("A plan request is already pending.", lang))
        return render(request, "admin_workspace/form.html", {
            "doctor": doctor, "form": form, "heading": "Change subscription plan", "button": "Submit request",
        })
