from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from directory.models import Doctor
from .forms import PlanRequestForm
from .models import PlanRequest, Subscription, WooDoctorOrder, active_payment_methods
from . import woocommerce
from accounts.activity import record_admin_action
from accounts.rbac import admin_required
from care.notifications import payment_notice
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.cache import never_cache
from .forms import ReconciliationForm
from .reconciliation import reconcile


@admin_required("billing.change_planrequest", "billing.add_subscription", "billing.add_payment")
@transaction.atomic
def review_request(request, pk):
    obj = get_object_or_404(PlanRequest.objects.select_related("plan", "doctor"), pk=pk)
    form = ReconciliationForm(request.POST or None, initial={
        "reference": obj.checkout_reference,
    })
    if form.is_valid():
        try:
            reconcile(pk, request.user, form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            record_admin_action(request.user, obj, "billing_request_" + form.cleaned_data["decision"])
            messages.success(request, "Billing decision recorded.")
            return redirect("ops-list", "billing-requests")
    return render(request, "billing-review.html", {"form": form, "record": obj})


@login_required
@never_cache
@transaction.atomic
def doctor_checkout(request):
    refresh = request.method == "POST" and request.POST.get("action") == "check-status"
    requests = PlanRequest.objects.filter(
        doctor__owner=request.user, quoted_usd__isnull=False,
    ).select_related("plan", "subscription")
    if request.method == "POST" and not refresh:
        requests = requests.select_for_update(of=("self",))
    record = requests.order_by("-pk").first()
    if record is None:
        raise Http404
    order = WooDoctorOrder.objects.filter(request=record).first()
    if order:
        checkout_error = False
        status_error = False
        if refresh and record.status == "pending" and order.order_id and order.status in ("pending", "failed", "on-hold"):
            try:
                remote = woocommerce.request_order(order_id=order.order_id)
                woocommerce.record_order(order.order_id, remote)
                return redirect("doctor-checkout")
            except (woocommerce.WooCommerceError, IntegrityError):
                status_error = True
        elif not refresh and request.method == "POST" and record.status == "pending" and order.status in ("pending", "failed"):
            selected_method = request.POST.get("payment_method", "").strip()
            valid_methods = {m["code"] for m in active_payment_methods()}
            if selected_method in valid_methods and order.payment_method != selected_method:
                order.payment_method = selected_method
                order.save(update_fields=["payment_method"])
            if not woocommerce.is_configured():
                with transaction.atomic():
                    order.status = "on-hold"
                    order.amount = record.quoted_usd
                    order.paid_at = timezone.now()
                    order.save(update_fields=["status", "amount", "paid_at"])
                    payment_notice("doctor", record.pk, "payment_new")
                return redirect("doctor-checkout")
            else:
                try:
                    with transaction.atomic():
                        checkout_url = woocommerce.checkout_url(order, record.doctor)
                    return redirect(checkout_url)
                except (woocommerce.WooCommerceError, IntegrityError):
                    checkout_error = True
                    payment_notice("doctor-init", record.pk, "payment_failed")
        return render(request, "doctor-checkout.html", {
            "record": record, "woo_order": order, "checkout_error": checkout_error,
            "status_error": status_error,
            "woo_configured": woocommerce.is_configured(),
            "payment_methods": active_payment_methods(),
        })
    if refresh:
        return redirect("doctor-checkout")
    form = forms.Form(request.POST if request.method == "POST" else None)
    form.fields["reference"] = forms.CharField(max_length=120)
    if record.status == "pending" and form.is_valid():
        payment_notice("doctor", record.pk, "payment_new")
        record.checkout_reference = form.cleaned_data["reference"]
        record.save(update_fields=["checkout_reference"])
        return redirect("doctor-checkout")
    return render(request, "doctor-checkout.html", {
        "record": record,
        "checkout_url": settings.DOCTOR_PAYMENT_URLS.get(record.plan.code, "") if record.months == 1 else "",
        "reference_invalid": form.is_bound and bool(form.errors),
    })


@login_required
def manage(request):
    doctor = get_object_or_404(Doctor, owner=request.user, status="approved")
    form = PlanRequestForm(request.POST or None)
    if form.is_valid():
        plan = form.cleaned_data["plan"]
        defaults = dict(form.cleaned_data)
        if request.user.onboarding_plan_id and plan.monthly_usd and plan.code != "basic":
            defaults["quoted_usd"] = plan.monthly_usd * defaults["months"]
        pending, created = PlanRequest.objects.get_or_create(
            doctor=doctor, status="pending", defaults=defaults
        )
        if pending.quoted_usd is not None:
            return redirect("doctor-checkout")
        if created:
            messages.info(
                request,
                "Your billing request is pending review. A paid plan requires confirmed payment.",
            )
        else:
            messages.info(
                request,
                f"Your existing {pending.plan} request for {pending.months} month(s) is under review.",
            )
        return redirect("dashboard")
    return render(
        request,
        "subscription.html",
        {
            "form": form,
            "requests": PlanRequest.objects.filter(doctor=doctor)
            .select_related("plan")
            .order_by("-created"),
            "terms": Subscription.objects.filter(doctor=doctor)
            .select_related("plan")
            .order_by("-starts"),
        },
    )
