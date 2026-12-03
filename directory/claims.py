from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from accounts.activity import record_admin_action
from accounts.rbac import admin_required

from .models import Doctor, OwnershipClaim


class ClaimForm(forms.ModelForm):
    class Meta:
        model = OwnershipClaim
        fields = ["registration_number", "evidence"]
        labels = {"evidence": "Information for the verification team"}


@login_required
def claim(request, slug):
    doctor = get_object_or_404(Doctor.public(), slug=slug)
    form = ClaimForm(request.POST or None)
    if form.is_valid():
        OwnershipClaim.objects.get_or_create(
            doctor=doctor,
            applicant=request.user,
            status="pending",
            defaults=form.cleaned_data,
        )
        messages.success(
            request, "Your ownership claim has been sent for verification."
        )
        return redirect(doctor)
    return render(
        request, "form.html", {"heading": f"Claim profile · {doctor}", "form": form}
    )


@admin_required("directory.change_ownershipclaim")
@require_POST
@transaction.atomic
def decide(request, pk, decision):
    obj = get_object_or_404(
        OwnershipClaim.objects.select_for_update(), pk=pk, status="pending"
    )
    doctor = Doctor.objects.select_for_update().get(pk=obj.doctor_id)
    if decision == "approve":
        from accounts.models import User

        user = User.objects.select_for_update().get(pk=obj.applicant_id)
        if doctor.owner_id or Doctor.objects.filter(owner=user).exists():
            messages.error(
                request, "This profile or account already has an owner relationship."
            )
            return redirect("dashboard")
        doctor.owner = user
        doctor.save(update_fields=["owner"])
        if user.role == "patient":
            user.role = "doctor"
            user.save(update_fields=["role"])
        obj.status = "approved"
    elif decision == "reject":
        obj.status = "rejected"
    else:
        return redirect("dashboard")
    obj.save(update_fields=["status"])
    record_admin_action(request.user, doctor, f"claim_{obj.status}")
    messages.success(request, "Ownership decision recorded.")
    return redirect("dashboard")
