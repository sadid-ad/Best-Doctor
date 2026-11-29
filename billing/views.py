from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from directory.models import Doctor
from .forms import PlanRequestForm
from .models import PlanRequest, Subscription
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from .forms import ReconciliationForm
from .reconciliation import reconcile


@permission_required(
    ("billing.change_planrequest", "billing.add_subscription", "billing.add_payment"),
    raise_exception=True,
)
def review_request(request, pk):
    if not request.user.is_staff:
        raise PermissionDenied
    obj = get_object_or_404(PlanRequest.objects.select_related("plan", "doctor"), pk=pk)
    form = ReconciliationForm(request.POST or None)
    if form.is_valid():
        try:
            reconcile(pk, request.user, form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "Billing decision recorded.")
            return redirect("ops-list", "billing-requests")
    return render(request, "billing-review.html", {"form": form, "record": obj})


@login_required
def manage(request):
    doctor = get_object_or_404(Doctor, owner=request.user, status="approved")
    form = PlanRequestForm(request.POST or None)
    if form.is_valid():
        pending, created = PlanRequest.objects.get_or_create(
            doctor=doctor, status="pending", defaults=form.cleaned_data
        )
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
