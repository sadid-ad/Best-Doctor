from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from directory.moderation import finish_review
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.forms.models import model_to_dict
from django.http import FileResponse, Http404
from django.views.decorators.http import require_POST
from accounts.models import User
from billing.models import PatientPayment, PatientSubscription, Subscription
from care.models import Appointment, Favorite, Notification, Review
from care.models import ConsultationSession
from directory.models import Doctor, Hospital, OwnershipClaim, ProfileChange, Specialty
from care.views import alert


@login_required
def dashboard(request):
    user = request.user
    doctor = Doctor.objects.filter(owner=user).first()
    from billing.patients import features
    from care.services import visible_appointments
    rights = features(user)
    appointments = (
        visible_appointments(user, rights)
        .select_related("chamber__doctor")
        .order_by("-start")
    )
    from django.utils import timezone
    now = timezone.now()
    active_membership = (
        PatientSubscription.objects.filter(
            payment__patient=user, payment__status="settled", starts__lte=now, expires__gt=now
        )
        .select_related("payment__plan")
        .order_by("-expires")
        .first()
    )
    context = {
        "rights": rights,
        "active_membership": active_membership,
        "patient_payments": PatientPayment.objects.filter(patient=user).select_related("plan")[:10]
        if user.role == "patient"
        else [],
        "upcoming": appointments.filter(status__in=["pending","confirmed"], start__gt=now).order_by("-priority","start")[:20],
        "doctor": doctor,
        "appointments": appointments,
        "favorites": Favorite.objects.filter(
            patient=user, doctor__status="approved", doctor__active=True
        ).select_related("doctor"),
        "notifications": Notification.objects.filter(user=user).order_by("-created")[
            :30
        ],
        "reviews": Review.objects.filter(Q(patient=user) | Q(doctor__owner=user)),
        "subscriptions": Subscription.active().filter(doctor__owner=user),
    }
    # Add online consultation sessions for the doctor's upcoming confirmed appointments
    if doctor and doctor.status == "approved":
        from django.db.models import Q as _Q
        context["consultation_sessions"] = (
            ConsultationSession.objects
            .select_related("appointment__chamber__doctor", "appointment__patient")
            .filter(
                appointment__chamber__doctor=doctor,
                appointment__status__in=["confirmed"],
                is_active=True,
            )
            .order_by("-appointment__start")[:10]
        )
    if user.is_staff and user.has_perm("directory.view_doctor"):
        from django.db.models import Sum

        revenue = (
            PatientPayment.objects.filter(status="settled").aggregate(total=Sum("amount"))["total"]
            or 0
        )
        context["stats"] = {
            "Total Patients": User.objects.filter(role="patient").count(),
            "Total Doctors": Doctor.objects.count(),
            "Pending Applications": Doctor.objects.filter(status="pending").count(),
            "Approved Doctors": Doctor.objects.filter(status="approved").count(),
            "Rejected Applications": Doctor.objects.filter(status="rejected").count(),
            "Total Hospitals": Hospital.objects.count(),
            "Total Appointments": Appointment.objects.count(),
            "Completed Appointments": Appointment.objects.filter(status="completed").count(),
            "Pending Appointments": Appointment.objects.filter(status="pending").count(),
            "Total Transactions": PatientPayment.objects.count(),
            "Total Revenue (BDT)": f"৳{revenue}",
        }
        context["applications"] = Doctor.objects.filter(status="pending")
        context["changes"] = ProfileChange.objects.select_related("doctor")
        if user.has_perm("billing.change_patientpayment"):
            context["pending_payments"] = PatientPayment.objects.filter(status="pending").select_related("patient", "plan")[:20]
        if user.has_perm("directory.change_ownershipclaim"):
            context["claims"] = OwnershipClaim.objects.filter(
                status="pending"
            ).select_related("applicant", "doctor")
    return render(request, "dashboard.html", context)


@require_POST
@permission_required("directory.change_doctor", raise_exception=True)
@transaction.atomic
def moderate(request, pk, action):
    if action in ("approve", "reject"):
        doctor = get_object_or_404(
            Doctor.objects.select_for_update(), pk=pk, status="pending"
        )
        doctor.status = "approved" if action == "approve" else "rejected"
        if action == "approve":
            doctor.verified = True
        doctor.save(update_fields=["status", "verified"])
        finish_review(doctor)
    elif action in ("suspend", "reactivate"):
        doctor = get_object_or_404(Doctor.objects.select_for_update(), pk=pk)
        doctor.status = "suspended" if action == "suspend" else "approved"
        doctor.save(update_fields=["status"])
        finish_review(doctor)
    elif action in ("accept-change", "decline-change"):
        change = get_object_or_404(ProfileChange.objects.select_for_update(), pk=pk)
        if action == "accept-change":
            from directory.views import EditForm

            doctor = Doctor.objects.select_for_update().get(pk=change.doctor_id)
            values = model_to_dict(doctor, fields=EditForm.Meta.fields)
            form = EditForm({**values, **change.changes}, instance=doctor)
            if form.is_valid():
                form.save()
                if change.photo:
                    from PIL import Image, ImageOps
                    from django.core.files.base import ContentFile
                    from io import BytesIO
                    from uuid import uuid4

                    with change.photo.open("rb") as stream, Image.open(
                        stream
                    ) as source:
                        image = ImageOps.exif_transpose(source).convert("RGB")
                        image.thumbnail((1000, 1000))
                        out = BytesIO()
                        image.save(out, format="JPEG", quality=88)
                    doctor.photo.save(uuid4().hex + ".jpg", ContentFile(out.getvalue()))
            else:
                messages.error(request, "The pending changes require correction.")
                return redirect("dashboard")
        if change.photo:
            storage, name = change.photo.storage, change.photo.name
            transaction.on_commit(lambda: storage.delete(name))
        change.delete()
    return redirect("dashboard")


@permission_required("directory.change_doctor", raise_exception=True)
def photo_review(request, pk):
    change = get_object_or_404(ProfileChange, pk=pk)
    if not change.photo:
        raise Http404
    return FileResponse(
        change.photo.open("rb"),
        as_attachment=True,
        filename="proposed-portrait"
        + change.photo.name[change.photo.name.rfind(".") :],
    )
