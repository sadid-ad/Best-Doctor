from django.contrib.admin.models import LogEntry
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import CharField, DateTimeField, F, Q, Value
from django.db.models.functions import Coalesce, NullIf
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from accounts.rbac import admin_required
from billing.models import PatientPayment, Payment, WooDoctorOrder
from care.models import AppointmentPayment


PAYMENT_COLUMNS = (
    "entry_id", "kind", "payer", "plan_name", "transaction_ref", "method_label", "value",
    "unit", "state", "occurred", "term_start", "term_end",
)
PAYMENT_STATES = ("settled", "pending", "failed", "on-hold", "cancelled", "expired", "refund_required", "refunded")


def project_payments(rows, *, status="", query="", entry_id=None, **columns):
    rows = rows.order_by().annotate(entry_id=entry_id if entry_id is not None else F("pk"), state=F("status"), **columns)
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
        payer=F("subscription__doctor__name"), plan_name=F("subscription__plan__label"),
        transaction_ref=F("reference"), method_label=Value("Manual reconciliation"), value=F("amount"), unit=F("currency"),
        occurred=Coalesce("subscription__planrequest__reviewed_at", "subscription__starts"),
        term_start=F("subscription__starts"), term_end=F("subscription__expires"),
    )
    woo = project_payments(
        woo, status=status, query=query, kind=Value("woo"),
        payer=F("request__doctor__name"), plan_name=F("request__plan__label"),
        transaction_ref=F("transaction_id"),
        method_label=Coalesce(NullIf("payment_method", Value("")), Value("WooCommerce"), output_field=CharField()),
        value=Coalesce("amount", "request__quoted_usd"), unit=F("currency"),
        occurred=Coalesce("paid_at", "request__created"),
        term_start=F("request__subscription__starts"), term_end=F("request__subscription__expires"),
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
