from datetime import timedelta
from uuid import uuid4
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.models import User
from .gateways import GatewayError, get_gateway
from .models import PatientPayment, PatientPlan, PatientSubscription, PaymentTransaction

FEATURES = ("booking", "history", "availability", "direct_contact", "enhanced_profile", "priority", "support")


def active_subscription(user):
    if not user.is_authenticated or not user.is_active or user.role != "patient":
        return None
    now = timezone.now()
    return (
        PatientSubscription.objects.filter(
            payment__patient=user, payment__status="settled", starts__lte=now, expires__gt=now
        )
        .select_related("payment__plan")
        .order_by("-expires")
        .first()
    )


def features(user):
    if not user or not user.is_authenticated or not user.is_active or user.role != "patient":
        return set()
    now = timezone.now()
    terms = PatientSubscription.objects.filter(
        payment__patient=user, payment__status="settled", starts__lte=now, expires__gt=now
    ).values_list(*(f"payment__plan__{key}" for key in FEATURES))
    return {key for row in terms for key, enabled in zip(FEATURES, row) if enabled}


def is_premium_patient(user):
    return active_subscription(user) is not None


def patient_tier(user):
    return "premium" if is_premium_patient(user) else "free"


class ReceiptForm(forms.ModelForm):
    plan = forms.ModelChoiceField(queryset=PatientPlan.objects.filter(active=True))
    class Meta:
        model = PatientPayment
        fields = ("plan", "provider", "reference")

    def clean_reference(self):
        return self.cleaned_data["reference"].strip().upper()


def submit_receipt(user, plan, provider, reference):
    if not user.is_authenticated or not user.is_active or user.role != "patient":
        raise PermissionDenied
    with transaction.atomic():
        User.objects.select_for_update().get(pk=user.pk)
        plan = get_object_or_404(PatientPlan.objects.select_for_update(), pk=plan.pk, active=True)
        if PatientPayment.objects.filter(patient=user, provider=provider, reference=reference, status__in=["pending","settled"]).exists():
            raise ValidationError("This receipt has already been submitted.")
        payment = PatientPayment.objects.create(patient=user, plan=plan, provider=provider, reference=reference, amount=plan.price_bdt, days=plan.days)
        PaymentTransaction.objects.create(payment=payment,status="pending",actor=user)
        from care.notifications import payment_notice
        payment_notice("patient", payment.pk, "payment_new")
        return payment


@transaction.atomic
def reconcile_patient(pk, actor, decision, verified_amount=None):
    if not actor.has_perm("billing.change_patientpayment"):
        raise PermissionDenied
    payment = PatientPayment.objects.select_for_update().get(pk=pk)
    User.objects.select_for_update().get(pk=payment.patient_id)
    if decision == "refunded":
        if payment.status != "settled":
            raise ValidationError("Only settled payments can be marked refunded.")
    elif decision not in ("settled","failed") or payment.status != "pending":
        raise ValidationError("This payment has already been reviewed.")
    if decision == "settled" and payment.amount != verified_amount:
        raise ValidationError("The verified amount must match the invoiced amount.")
    now = timezone.now()
    payment.status, payment.reviewer, payment.reviewed = decision, actor, now
    payment.save(update_fields=["status","reviewer","reviewed"])
    if decision == "settled":
        last = PatientSubscription.objects.filter(payment__patient=payment.patient, payment__status="settled", expires__gt=now).order_by("-expires").first()
        starts = last.expires if last else now
        PatientSubscription.objects.create(payment=payment, starts=starts, expires=starts + timedelta(days=payment.days))

    from care.notifications import notify, payment_notice
    PaymentTransaction.objects.create(payment=payment,status=decision,actor=actor)
    if decision in ("settled", "failed"):
        payment_notice("patient", payment.pk, "payment_success" if decision == "settled" else "payment_failed", payment.patient)
    else:
        notify(payment.patient, f"Your payment was marked {decision}.")


class SettlementForm(forms.Form):
    decision = forms.ChoiceField(choices=[("settled","Verify and activate"),("failed","Reject receipt"),("refunded","Record completed refund")])
    amount = forms.DecimalField(required=False, min_value=0, max_digits=10, decimal_places=2, label="Amount verified in merchant account (BDT)")
    checked = forms.BooleanField(label="I checked this transaction independently in the merchant account.")


def plans(request):
    form = ReceiptForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            submit_receipt(request.user, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Receipt submitted for independent verification.")
            return redirect("patient-plans")
    patient = request.user if request.user.is_authenticated else None
    return render(request, "patient-plans.html", {
        "plans": PatientPlan.objects.filter(active=True), "form": form,
        "payments": PatientPayment.objects.filter(patient=patient).select_related("plan","patientsubscription")[:100],
    })


from accounts.activity import record_admin_action
from accounts.rbac import admin_required


@admin_required("billing.change_patientpayment")
@transaction.atomic
def payment_review(request, pk):
    payment = get_object_or_404(PatientPayment, pk=pk)
    form = SettlementForm(request.POST or None)
    if form.is_valid():
        try:
            reconcile_patient(pk, request.user, form.cleaned_data["decision"], form.cleaned_data["amount"])
        except (ValidationError, IntegrityError):
            form.add_error(None, "Check the amount, receipt uniqueness and current payment status.")
        else:
            record_admin_action(request.user, payment, "patient_payment_" + form.cleaned_data["decision"])
            return redirect("ops-list", "patient-payments")
    return render(request, "form.html", {"form": form, "heading": f"{payment.provider} · {payment.reference} · ৳{payment.amount} · {payment.status}"})


@login_required
def support(request):
    from publishing.views import ContactForm
    if "support" not in features(request.user):
        raise PermissionDenied
    form = ContactForm(request.POST or None, initial={"name": request.user.get_full_name() or request.user.username, "email": request.user.email, "subject": "Membership support"})
    if form.is_valid():
        obj = form.save(commit=False)
        obj.subject = ("[Premium] " + obj.subject)[:150]
        obj.save()
        messages.success(request, "Your support request is with the operations team.")
        return redirect("dashboard")
    return render(request, "form.html", {"form": form, "heading": "Premium patient support"})


@login_required
@require_POST
def initiate_gateway(request):
    """Initiate an online gateway payment if the chosen provider is configured."""
    if request.user.role != "patient" or not request.user.is_active:
        raise PermissionDenied
    plan = get_object_or_404(PatientPlan, pk=request.POST.get("plan"), active=True)
    provider = request.POST.get("provider", "")
    try:
        gateway = get_gateway(provider)
    except GatewayError as exc:
        messages.error(request, str(exc))
        return redirect("patient-plans")
    if not gateway.is_configured():
        messages.error(request, f"{provider} online checkout is not configured yet. Please submit a manual receipt.")
        return redirect("patient-plans")
    reference = f"GW-{uuid4().hex[:12].upper()}"
    with transaction.atomic():
        payment = PatientPayment.objects.create(
            patient=request.user,
            plan=plan,
            provider=provider,
            reference=reference,
            amount=plan.price_bdt,
            days=plan.days,
        )
        PaymentTransaction.objects.create(payment=payment, status="pending", actor=request.user)
        from care.notifications import payment_notice
        payment_notice("patient", payment.pk, "payment_new")
    callback_url = request.build_absolute_uri(reverse("gateway-callback", args=[provider]))
    cancel_url = request.build_absolute_uri(reverse("patient-plans"))
    try:
        result = gateway.initiate(payment, callback_url, cancel_url)
    except GatewayError as exc:
        payment_notice("patient-init", payment.pk, "payment_failed")
        messages.error(request, str(exc))
        return redirect("patient-plans")
    return redirect(result.redirect_url)


@csrf_exempt
@require_POST
def gateway_callback(request, provider):
    """Verify server-to-server gateway callback before settling a subscription."""
    try:
        gateway = get_gateway(provider)
        result = gateway.verify_callback(request.POST.dict(), request.headers.get("Stripe-Signature", ""))
    except GatewayError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    if not result.verified:
        return JsonResponse({"error": "Payment could not be verified."}, status=400)
    with transaction.atomic():
        payment = get_object_or_404(
            PatientPayment.objects.select_for_update(),
            provider=provider,
            reference=result.reference,
        )
        if payment.status == "settled":
            return JsonResponse({"status": "already_settled"})
        if payment.status != "pending" or payment.amount != result.amount:
            return JsonResponse({"error": "Amount or status mismatch."}, status=400)
        now = timezone.now()
        payment.status = "settled"
        payment.reviewed = now
        payment.save(update_fields=["status", "reviewed"])
        last = (
            PatientSubscription.objects.filter(
                payment__patient=payment.patient, payment__status="settled", expires__gt=now
            )
            .order_by("-expires")
            .first()
        )
        starts = last.expires if last else now
        PatientSubscription.objects.create(
            payment=payment, starts=starts, expires=starts + timedelta(days=payment.days)
        )
        PaymentTransaction.objects.create(
            payment=payment, status="settled", actor=payment.patient
        )
        from care.notifications import payment_notice
        payment_notice("patient", payment.pk, "payment_success", payment.patient)
    return JsonResponse({"status": "settled"})
