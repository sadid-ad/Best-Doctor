from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from .models import Plan, PlanRequest
from directory.models import Doctor


def catalog(request):
    return render(request, "plans.html", {"plans": Plan.objects.order_by("pk")})


def cart(request):
    if request.method == "POST":
        if request.POST.get("remove"):
            request.session.pop("listing_plan", None)
        else:
            plan = get_object_or_404(Plan, code=request.POST.get("plan"))
            request.session["listing_plan"] = plan.code
        return redirect("cart")
    plan = Plan.objects.filter(code=request.session.get("listing_plan")).first()
    return render(
        request, "plan-selection.html", {"plan": plan, "heading": "Your selected plan"}
    )


def checkout(request):
    plan = Plan.objects.filter(code=request.session.get("listing_plan")).first()
    if request.method == "POST" and plan:
        doctor = (
            Doctor.objects.filter(owner=request.user).first()
            if request.user.is_authenticated
            else None
        )
        if not doctor:
            return redirect("apply")
        if doctor.status != "approved":
            messages.info(request, "Your application is awaiting a profile decision.")
        else:
            obj, created = PlanRequest.objects.get_or_create(
                doctor=doctor, status="pending", defaults={"plan": plan, "months": 1}
            )
            messages.info(request, f"Your {obj.plan} request is pending review.")
        request.session.pop("listing_plan", None)
        return redirect("dashboard")
    return render(
        request,
        "plan-selection.html",
        {"plan": plan, "heading": "Review listing request", "checkout": True},
    )
