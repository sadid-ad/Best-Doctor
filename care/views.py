from django.core.exceptions import PermissionDenied, ValidationError
from django import forms
from billing.patients import features
from .services import reserve, submit_review, eligible_visits, update_booking
from .notifications import notify as alert
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from directory.models import Doctor
from .forms import BookingForm, ReviewForm
from .models import Appointment, Favorite, Review, Notification


def appointment_directory(request):
    doctors = (
        Doctor.public()
        .filter(chambers__active=True, chambers__schedules__isnull=False)
        .exclude(consultation_types=[])
        .distinct()
    )
    return render(request, "appointment-directory.html", {"doctors": doctors})


@login_required
def book(request, slug):
    doctor = get_object_or_404(Doctor.public(), slug=slug)
    if "booking" not in features(request.user):
        raise PermissionDenied
    form = BookingForm(request.POST or None, doctor=doctor)
    if form.is_valid():
        try:
            reserve(request.user, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            return redirect("dashboard")
    return render(
        request,
        "form.html",
        {"form": form, "heading": f"Request an appointment · {doctor}"},
    )


@login_required
def review(request, slug):
    doctor = get_object_or_404(Doctor.public(), slug=slug)
    form = ReviewForm(request.POST or None)
    visits = eligible_visits(request.user, doctor)
    if not visits.exists():
        raise PermissionDenied("A completed, unreviewed appointment is required.")
    form.fields["appointment"] = forms.ModelChoiceField(queryset=visits, required=False)
    if form.is_valid():
        values = form.cleaned_data.copy()
        visit = values.pop("appointment")
        try:
            submit_review(request.user, doctor, values, visit.pk if visit else None)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Review submitted for moderation.")
            return redirect(doctor)
    return render(request, "form.html", {"form": form, "heading": f"Review {doctor}"})


@login_required
@require_POST
def favorite(request, slug):
    doctor = get_object_or_404(Doctor.public(), slug=slug)
    obj, created = Favorite.objects.get_or_create(patient=request.user, doctor=doctor)
    if not created:
        obj.delete()
    return redirect(doctor)


@login_required
@require_POST
def report(request, pk):
    review = get_object_or_404(Review, pk=pk, approved=True)
    review.reported = True
    review.save(update_fields=["reported"])
    return redirect(review.doctor)


@login_required
@require_POST
def transition(request, pk, state):
    get_object_or_404(Appointment, pk=pk)
    start = None
    try:
        if state == "rescheduled":
            start = forms.DateTimeField().clean(request.POST.get("start"))
        update_booking(pk, request.user, state, start)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("dashboard")


@login_required
def consultation_session(request, pk):
    """Authorized online consultation session (text chat, WhatsApp, or configured meeting)."""
    import os
    from directory.contact import whatsapp_link
    from .models import ConsultationMessage, ConsultationSession

    appointment = get_object_or_404(
        Appointment.objects.select_related("chamber__doctor", "patient"), pk=pk
    )
    is_patient = appointment.patient_id == request.user.pk
    is_doctor = appointment.chamber.doctor.owner_id == request.user.pk
    from accounts.rbac import is_admin
    if not (is_patient or is_doctor or (is_admin(request.user) and request.user.has_perm("care.view_consultationsession"))):
        raise PermissionDenied
    if appointment.status not in ("confirmed", "completed"):
        messages.error(request, "Online consultation is available once the appointment is confirmed.")
        return redirect("dashboard")

    method_map = {
        "Online Video": "video_call",
        "Telehealth": "online_meeting",
    }
    default_method = method_map.get(appointment.consultation, "text_chat")
    session, _ = ConsultationSession.objects.get_or_create(
        appointment=appointment,
        defaults={"method": default_method},
    )
    if not session.meeting_url and os.getenv("VIDEO_MEETING_BASE_URL"):
        base = os.environ["VIDEO_MEETING_BASE_URL"].rstrip("/")
        session.meeting_url = f"{base}/bestdoctors-{appointment.pk}-{session.pk}"
        session.save(update_fields=["meeting_url"])

    if request.method == "POST":
        body = request.POST.get("body", "").strip()[:2000]
        if body:
            ConsultationMessage.objects.create(session=session, sender=request.user, body=body)
            return redirect("consultation-session", pk=appointment.pk)

    rights = features(request.user) if is_patient else {"direct_contact"}
    wa_url = whatsapp_link(appointment.chamber.doctor, rights)
    return render(
        request,
        "care/session.html",
        {
            "appointment": appointment,
            "session": session,
            "chat_messages": session.messages.select_related("sender"),
            "wa_url": wa_url,
            "is_doctor": is_doctor,
        },
    )
