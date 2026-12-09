from django.contrib import messages
from django.contrib.admin.models import LogEntry
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import CharField, DateTimeField, F, IntegerField, Q, Value
from django.db.models.functions import Coalesce, NullIf
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.activity import record_admin_action
from accounts.rbac import admin_required
from billing.models import PatientPayment, Payment, PaymentGatewaySetting, PlanRequest, WooDoctorOrder
from billing.reconciliation import reconcile
from care.models import AppointmentPayment
from care.notifications import payment_notice
from directory.models import Doctor
from directory.moderation import finish_review


PAYMENT_COLUMNS = (
    "entry_id", "kind", "payer", "payer_email", "payer_phone", "plan_name",
    "transaction_ref", "method_label", "value", "unit", "state", "occurred",
    "registered_at", "term_start", "term_end", "request_status", "doctor_pk", "doctor_status",
)
PAYMENT_STATES = ("settled", "pending", "failed", "on-hold", "cancelled", "expired", "refund_required", "refunded")


def project_payments(rows, *, status="", query="", entry_id=None, **columns):
    defaults = {
        "payer_email": Value("", output_field=CharField()),
        "payer_phone": Value("", output_field=CharField()),
        "registered_at": Value(None, output_field=DateTimeField()),
        "request_status": Value("", output_field=CharField()),
        "doctor_pk": Value(None, output_field=IntegerField()),
        "doctor_status": Value("", output_field=CharField()),
    }
    defaults.update(columns)
    rows = rows.order_by().annotate(entry_id=entry_id if entry_id is not None else F("pk"), state=F("status"), **defaults)
    if status:
        rows = rows.filter(state=status)
    if query:
        rows = rows.filter(Q(transaction_ref__icontains=query) | Q(payer__icontains=query))
    return rows.values(*PAYMENT_COLUMNS)


def doctor_payments(doctor=None, status="", query=""):
    manual = Payment.objects.filter(subscription__planrequest__woo_order__isnull=True)
    woo = WooDoctorOrder.objects.all()
    if doctor:
        manual = manual.filter(subscription__doctor_id=doctor)
        woo = woo.filter(request__doctor_id=doctor)
    manual = project_payments(
        manual, status=status, query=query, kind=Value("doctor"),
        payer=F("subscription__doctor__name"),
        payer_email=F("subscription__doctor__review_email"),
        payer_phone=Coalesce(NullIf("subscription__doctor__owner__phone", Value("")), "subscription__doctor__phone"),
        plan_name=F("subscription__plan__label"),
        transaction_ref=F("reference"), method_label=Value("Manual reconciliation"), value=F("amount"), unit=F("currency"),
        occurred=Coalesce("subscription__planrequest__reviewed_at", "subscription__starts"),
        registered_at=F("subscription__doctor__created"),
        term_start=F("subscription__starts"), term_end=F("subscription__expires"),
        request_status=F("subscription__planrequest__status"),
        doctor_pk=F("subscription__doctor_id"),
        doctor_status=F("subscription__doctor__status"),
    )
    woo = project_payments(
        woo, status=status, query=query, kind=Value("woo"),
        payer=F("request__doctor__name"),
        payer_email=F("request__doctor__review_email"),
        payer_phone=Coalesce(NullIf("request__doctor__owner__phone", Value("")), "request__doctor__phone"),
        plan_name=F("request__plan__label"),
        transaction_ref=F("transaction_id"),
        method_label=Coalesce(NullIf("payment_method", Value("")), Value("WooCommerce"), output_field=CharField()),
        value=Coalesce("amount", "request__quoted_usd"), unit=F("currency"),
        occurred=Coalesce("paid_at", "request__created"),
        registered_at=F("request__doctor__created"),
        term_start=F("request__subscription__starts"), term_end=F("request__subscription__expires"),
        request_status=F("request__status"),
        doctor_pk=F("request__doctor_id"),
        doctor_status=F("request__doctor__status"),
    )
    return manual.union(woo, all=True)


@admin_required()
@never_cache
def payments(request):
    status = request.GET.get("status", "")
    query = request.GET.get("q", "").strip()[:200]
    source = request.GET.get("source", "")
    doctor = request.GET.get("doctor", "")
    doctor_id = int(doctor) if doctor.isascii() and doctor.isdigit() and len(doctor) <= 18 else None
    rows = None
    can_view_doctors = request.user.has_perm("billing.view_payment")
    can_view_patients = request.user.has_perm("billing.view_patientpayment")
    can_view_appointments = request.user.has_perm("care.view_appointment")
    if not (can_view_doctors or can_view_patients or can_view_appointments):
        raise PermissionDenied
    if can_view_doctors and source in ("", "doctor"):
        rows = doctor_payments(doctor_id, status=status, query=query)
    if can_view_patients and source in ("", "patient") and not doctor_id:
        patients = project_payments(
            PatientPayment.objects.all(), status=status, query=query, kind=Value("patient"),
            payer=F("patient__email"), plan_name=F("plan__label"), transaction_ref=F("reference"),
            method_label=F("provider"), value=F("amount"), unit=Value("BDT"), occurred=F("created"),
            term_start=F("patientsubscription__starts"), term_end=F("patientsubscription__expires"),
        )
        rows = patients.union(rows, all=True) if rows is not None else patients
    if can_view_appointments and source in ("", "appointment") and not doctor_id:
        appointments = project_payments(
            AppointmentPayment.objects.all(), status=status, query=query, kind=Value("appointment"),
            payer=F("appointment__name"), plan_name=Value("Appointment"), transaction_ref=F("transaction_id"),
            method_label=Coalesce(NullIf("method", Value("")), Value("WooCommerce")),
            value=Coalesce("received_amount", "amount"),
            unit=Coalesce(NullIf("received_currency", Value("")), "currency"),
            occurred=Coalesce("paid_at", "hold_until"),
            term_start=Value(None, output_field=DateTimeField()),
            term_end=Value(None, output_field=DateTimeField()),
            entry_id=F("appointment_id"),
        )
        rows = appointments.union(rows, all=True) if rows is not None else appointments
    page = Paginator(rows.order_by("-occurred", "kind", "-entry_id") if rows is not None else [], 30)
    return render(request, "admin_workspace/payments.html", {
        "page": page.get_page(request.GET.get("page")), "states": PAYMENT_STATES,
        "query": query, "selected_status": status, "source": source,
        "doctor_id": doctor_id,
    })


@admin_required("admin.view_logentry")
@never_cache
def activity(request):
    rows = LogEntry.objects.select_related("user", "content_type").order_by("-action_time", "-pk")
    return render(request, "admin_workspace/activity.html", {
        "page": Paginator(rows, 35).get_page(request.GET.get("page")),
    })


@require_POST
@admin_required("billing.change_planrequest", "billing.add_subscription", "billing.add_payment", "directory.change_doctor")
@transaction.atomic
def verify_doctor_payment(request, pk, decision):
    order = get_object_or_404(WooDoctorOrder.objects.select_for_update(), pk=pk)
    plan_request = PlanRequest.objects.select_for_update().select_related("plan").get(pk=order.request_id)
    doctor = Doctor.objects.select_for_update().get(pk=plan_request.doctor_id)
    if plan_request.status != "pending":
        messages.error(request, "This payment request has already been decided.")
        return redirect("admin-payments")
    if decision == "accept":
        if order.status not in ("settled", "on-hold"):
            messages.error(request, "Only settled or submitted transactions can be accepted.")
            return redirect("admin-payments")
        if order.status == "on-hold":
            order.status = "settled"
            order.save(update_fields=["status"])
        if doctor.status in ("inactive", "pending"):
            doctor.status = "approved"
            doctor.verified = True
            doctor.active = True
            doctor.review_note = ""
            doctor.review_note_type = ""
            doctor.review_note_updated = None
            doctor.save(update_fields=[
                "status", "verified", "active", "review_note", "review_note_type", "review_note_updated",
            ])
            finish_review(doctor, request.user)
        else:
            try:
                reconcile(plan_request.pk, request.user, {}, verified_woo=True)
            except ValidationError as error:
                messages.error(request, error.message)
                return redirect("admin-payments")
        record_admin_action(request.user, order, "doctor_payment_accepted")
        messages.success(request, f"Payment verified and doctor '{doctor.name}' approved.")
    elif decision == "reject":
        if order.status not in ("pending", "on-hold", "settled"):
            messages.error(request, "This transaction cannot be rejected in its current state.")
            return redirect("admin-payments")
        order.status = "failed"
        order.save(update_fields=["status"])
        if doctor.status == "pending":
            doctor.status = "inactive"
            doctor.save(update_fields=["status"])
        payment_notice("doctor", plan_request.pk, "payment_failed", doctor.owner)
        record_admin_action(request.user, order, "doctor_payment_rejected")
        messages.warning(request, f"Transaction rejected for '{doctor.name}'. The doctor can resubmit payment.")
    else:
        messages.error(request, "Invalid verification decision.")
    return redirect("admin-payments")


@admin_required("care.view_appointment")
@never_cache
def patient_payments(request):
    query = request.GET.get("q", "").strip()[:200]
    status = request.GET.get("status", "").strip()
    method = request.GET.get("method", "").strip()
    paid_date = request.GET.get("date", "").strip()

    rows = AppointmentPayment.objects.select_related(
        "appointment", "appointment__chamber__doctor", "appointment__chamber__hospital"
    ).order_by("-paid_at", "-hold_until", "-pk")

    if query:
        rows = rows.filter(
            Q(appointment__name__icontains=query) | Q(transaction_id__icontains=query)
        )
    if status:
        rows = rows.filter(status=status)
    if method:
        rows = rows.filter(method__iexact=method)
    if paid_date:
        rows = rows.filter(Q(paid_at__date=paid_date) | Q(paid_at__isnull=True, hold_until__date=paid_date))

    page = Paginator(rows, 30).get_page(request.GET.get("page"))
    return render(request, "admin_workspace/patient_payments.html", {
        "page": page,
        "states": PAYMENT_STATES,
        "query": query,
        "selected_status": status,
        "selected_method": method,
        "selected_date": paid_date,
    })


@admin_required("billing.view_payment")
@never_cache
def doctor_payments_list(request):
    query = request.GET.get("q", "").strip()[:200]
    status = request.GET.get("status", "").strip()
    method = request.GET.get("method", "").strip()
    paid_date = request.GET.get("date", "").strip()

    rows = WooDoctorOrder.objects.select_related(
        "request", "request__doctor", "request__doctor__owner", "request__plan"
    ).order_by("-paid_at", "-request__created", "-pk")

    if query:
        rows = rows.filter(
            Q(request__doctor__name__icontains=query) | Q(transaction_id__icontains=query)
        )
    if status:
        rows = rows.filter(status=status)
    if method:
        rows = rows.filter(payment_method__iexact=method)
    if paid_date:
        rows = rows.filter(Q(paid_at__date=paid_date) | Q(paid_at__isnull=True, request__created__date=paid_date))

    page = Paginator(rows, 30).get_page(request.GET.get("page"))
    return render(request, "admin_workspace/doctor_payments.html", {
        "page": page,
        "states": PAYMENT_STATES,
        "query": query,
        "selected_status": status,
        "selected_method": method,
        "selected_date": paid_date,
    })


@admin_required("billing.change_payment")
@never_cache
@transaction.atomic
def payment_settings(request):
    for code, label in PaymentGatewaySetting.CODE_CHOICES:
        PaymentGatewaySetting.objects.get_or_create(code=code, defaults={"label": label})
    settings_list = list(PaymentGatewaySetting.objects.all())
    if request.method == "POST":
        for item in settings_list:
            prefix = f"gw_{item.code}_"
            item.account_name = request.POST.get(prefix + "account_name", "").strip()[:120]
            item.account_number = request.POST.get(prefix + "account_number", "").strip()[:64]
            item.account_type = request.POST.get(prefix + "account_type", "").strip()[:40]
            item.gateway_note = request.POST.get(prefix + "gateway_note", "").strip()[:200]
            item.enabled = request.POST.get(prefix + "enabled") == "on"
            item.updated_by = request.user
            item.save()
            record_admin_action(request.user, item, "payment_setting_updated")
        messages.success(request, "Payment settings saved.")
        return redirect("admin-payment-settings")
    return render(request, "admin_workspace/payment_settings.html", {
        "settings_list": settings_list,
    })


@require_POST
@admin_required("care.change_appointment")
@transaction.atomic
def verify_patient_payment(request, pk, decision):
    payment = get_object_or_404(AppointmentPayment.objects.select_for_update(), pk=pk)
    appt = payment.appointment
    if decision == "accept":
        if payment.status not in ("pending", "on-hold"):
            messages.error(request, "This patient payment cannot be confirmed in its current state.")
            return redirect("admin-patient-payments")
        payment.status = "settled"
        payment.paid_at = payment.paid_at or timezone.now()
        payment.received_amount = payment.received_amount or payment.amount
        payment.received_currency = payment.received_currency or payment.currency
        payment.save(update_fields=["status", "paid_at", "received_amount", "received_currency"])
        if appt.status == "pending":
            appt.status = "confirmed"
            appt.save(update_fields=["status"])
        record_admin_action(request.user, payment, "patient_payment_accepted")
        messages.success(request, f"Payment confirmed and Appointment #{appt.pk} approved.")
    elif decision == "reject":
        if payment.status not in ("pending", "on-hold"):
            messages.error(request, "This patient payment cannot be rejected in its current state.")
            return redirect("admin-patient-payments")
        payment.status = "failed"
        payment.save(update_fields=["status"])
        record_admin_action(request.user, payment, "patient_payment_rejected")
        messages.warning(request, f"Payment rejected for Appointment #{appt.pk}. Patient can resubmit.")
    else:
        messages.error(request, "Invalid verification decision.")
    return redirect("admin-patient-payments")
