from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.contrib.admin.models import ADDITION, DELETION
from django.core.exceptions import PermissionDenied
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from directory.moderation import finish_review
from django.db.models import Count, Prefetch, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.forms.models import model_to_dict
from django.http import FileResponse, Http404
from django.utils.text import slugify
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from accounts.models import User
from accounts.onboarding import needs_onboarding, onboarding_route
from accounts.rbac import admin_required, is_admin
from accounts.activity import record_admin_action
from billing.models import PlanRequest
from billing.models import PatientPayment, PatientSubscription, Subscription
from care.models import Appointment, AppointmentStatusHistory, Favorite, Notification, Review
from care.models import ConsultationSession
from directory.models import Chamber, Department, Doctor, Hospital, OwnershipClaim, ProfileChange, Specialty, Upazila
from care.views import alert


@login_required
@never_cache
def dashboard(request):
    user = request.user
    if is_admin(user):
        return admin_dashboard(request)
    doctor = Doctor.objects.filter(owner=user).first()
    if user.role == "doctor" and doctor is None and (user.awaiting_activation or needs_onboarding(user)):
        return render(request, "dashboard.html", {"doctor_next_step": onboarding_route(user)})
    from billing.patients import features
    from care.services import visible_appointments
    rights = features(user)
    appointments = (
        visible_appointments(user, rights, include_history=True)
        .select_related("chamber__doctor", "payment")
        .order_by("-start")
    )
    if "history" in rights:
        appointments = appointments.prefetch_related(
            Prefetch("history", queryset=AppointmentStatusHistory.objects.order_by("created", "pk"))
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
        "doctor_review_note": doctor.review_note if doctor else "",
        "doctor_review_note_type": doctor.review_note_type if doctor else "",
        "doctor_application_payment_pending": bool(
            doctor and doctor.status == "inactive" and doctor.awaiting_woo_payment()
        ),
        "has_doctor_checkout": bool(doctor and PlanRequest.objects.filter(
            doctor=doctor, quoted_usd__isnull=False
        ).exists()),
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
    return render(request, "dashboard.html", context)


def admin_dashboard(request):
    user = request.user
    context = {"metrics": {}}
    metrics = context["metrics"]
    if user.has_perm("directory.view_doctor"):
        registrations = User.objects.filter(role="doctor", doctor__isnull=True)
        if user.has_perm("accounts.view_user"):
            context["pending_doctor_registrations"] = registrations.filter(
                Q(is_active=True) | Q(awaiting_activation=True)
            ).order_by("-date_joined", "-pk")[:12]
        pending = Doctor.objects.filter(status="pending")
        context["pending_count"] = pending.count()
        context["applications"] = pending.order_by("-created")[:12]
        totals = Doctor.objects.aggregate(
            total=Count("pk"),
            approved=Count("pk", filter=Q(status="approved", active=True)),
            rejected=Count("pk", filter=Q(status="rejected")),
        )
        metrics.update({
            "Total doctors": totals["total"] + registrations.count(),
            "Approved doctors": totals["approved"], "Rejected doctors": totals["rejected"],
        })
    if user.has_perm("accounts.view_user"):
        metrics["Total patients"] = User.objects.filter(role="patient").count()
    if user.has_perm("directory.view_hospital"):
        metrics["Total hospitals"] = Hospital.objects.count()
    if user.has_perm("care.view_appointment"):
        totals = Appointment.objects.aggregate(
            total=Count("pk"), completed=Count("pk", filter=Q(status="completed")),
            pending=Count("pk", filter=Q(status="pending")),
        )
        metrics.update({"Total appointments": totals["total"], "Completed appointments": totals["completed"], "Pending appointments": totals["pending"]})
    if user.has_perm("billing.view_patientpayment"):
        totals = PatientPayment.objects.aggregate(
            total=Count("pk"), revenue=Sum("amount", filter=Q(status="settled"), default=0),
        )
        metrics.update({"Patient payments": totals["total"], "Patient revenue (BDT)": f"৳{totals['revenue']}"})
    if user.has_perm("directory.change_doctor"):
        context["changes"] = ProfileChange.objects.select_related("doctor").order_by("-pk")[:15]
    if user.has_perm("billing.change_patientpayment"):
        context["pending_payments"] = PatientPayment.objects.filter(status="pending").select_related("patient")[:15]
    if user.has_perm("directory.change_ownershipclaim"):
        context["claims"] = OwnershipClaim.objects.filter(status="pending").select_related("applicant", "doctor")[:15]
    return render(request, "admin_workspace/home.html", context)


@require_POST
@admin_required("directory.change_doctor")
@transaction.atomic
def moderate(request, pk, action):
    if action in ("reject", "request-corrections"):
        doctor = get_object_or_404(Doctor.objects.select_for_update(), pk=pk, status="pending")
        note = request.POST.get("reason", "").strip()
        if not note or len(note) > 3000:
            messages.error(request, "Enter a reason (up to 3,000 characters).")
            return redirect("admin-doctor-detail", pk=pk)
        doctor.review_note = note
        doctor.review_note_type = "rejection" if action == "reject" else "correction"
        doctor.review_note_updated = timezone.now()
        update_fields = ["review_note", "review_note_type", "review_note_updated"]
        if action == "reject":
            doctor.status = "rejected"
            doctor.save(update_fields=["status", *update_fields])
            finish_review(doctor, request.user)
        else:
            doctor.save(update_fields=update_fields)
            if doctor.owner_id:
                from care.notifications import notify
                notify(doctor.owner, event="profile_corrections_requested", reference=doctor.pk)
                from django.core.mail import send_mail
                transaction.on_commit(lambda: send_mail(
                    "Best Doctor profile corrections requested",
                    f"Please review and respond to the requested profile corrections:\n\n{note}",
                    None, [doctor.owner.email], fail_silently=True,
                ))
        record_admin_action(request.user, doctor, "doctor_" + action.replace("-", "_"))
        return redirect("admin-doctor-detail", pk=pk)
    if action in ("approve", "reject"):
        doctor = get_object_or_404(
            Doctor.objects.select_for_update(), pk=pk, status="pending"
        )
        if action == "approve" and doctor.awaiting_woo_payment():
            messages.error(request, "WooCommerce payment must be verified before approval.")
            return redirect("dashboard")
        doctor.status = "approved" if action == "approve" else "rejected"
        if action == "approve":
            doctor.verified = True
            doctor.review_note = ""
            doctor.review_note_type = ""
            doctor.review_note_updated = None
        doctor.save(update_fields=["status", "verified", "review_note", "review_note_type", "review_note_updated"])
        finish_review(doctor, request.user)
        record_admin_action(request.user, doctor, f"doctor_{action}")
    elif action in ("suspend", "reactivate", "deactivate", "verify", "unverify"):
        doctor = get_object_or_404(Doctor.objects.select_for_update(), pk=pk)
        if action == "deactivate":
            deactivate_doctor(doctor)
        elif action in ("verify", "unverify"):
            if action == "verify" and (doctor.status != "approved" or not doctor.active):
                raise Http404
            doctor.verified = action == "verify"
            doctor.save(update_fields=["verified"])
        else:
            if action == "suspend" and doctor.status != "approved":
                raise Http404
            if action == "reactivate" and (
                doctor.awaiting_woo_payment()
                or not (
                    doctor.status == "suspended" or doctor.status == "approved"
                    and (not doctor.active or doctor.owner_id and not doctor.owner.is_active)
                )
            ):
                raise Http404
            doctor.status = "suspended" if action == "suspend" else "approved"
            doctor.active = action == "reactivate"
            doctor.save(update_fields=["status", "active"])
            finish_review(doctor, request.user)
        record_admin_action(request.user, doctor, f"doctor_{action}")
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
        record_admin_action(request.user, change.doctor, "profile_" + action.replace("-", "_"))
        change.delete()
    else:
        raise Http404
    if request.POST.get("return_to") == "doctor" and action not in ("accept-change", "decline-change"):
        return redirect("admin-doctor-detail", pk=pk)
    return redirect("dashboard")


@admin_required("directory.change_doctor")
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


class AdminDoctorCreateForm(forms.Form):
    full_name = forms.CharField(max_length=200, label="Doctor Full Name")
    username = forms.CharField(max_length=150, label="Login Username")
    email = forms.EmailField(label="Email Address")
    phone = forms.CharField(max_length=32, label="Phone Number")
    password = forms.CharField(
        widget=forms.PasswordInput, label="Initial Password", min_length=8
    )
    specialty = forms.ModelChoiceField(
        queryset=Specialty.objects.all(), label="Primary Specialty"
    )
    department = forms.ModelChoiceField(
        queryset=Department.objects.all(), required=False, label="Department"
    )
    hospital = forms.ModelChoiceField(
        queryset=Hospital.objects.all(), required=False, label="Primary Hospital"
    )
    location = forms.ModelChoiceField(
        queryset=Upazila.objects.select_related("district").all(),
        required=False,
        label="Location (Upazila/Area)",
    )
    designation = forms.CharField(max_length=300, required=False, label="Designation")
    degrees = forms.CharField(max_length=300, label="Medical Degrees")
    experience = forms.IntegerField(min_value=0, max_value=80, label="Experience (Years)")
    registration_id = forms.CharField(
        max_length=100, required=False, label="BMDC Registration Number"
    )
    min_fee = forms.IntegerField(min_value=0, required=False, label="Consultation Fee (Min BDT)")
    max_fee = forms.IntegerField(min_value=0, required=False, label="Consultation Fee (Max BDT)")
    about = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False, label="About Doctor")
    services = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False, label="Services Offered")

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email already has an account.")
        return email

    def clean_registration_id(self):
        reg = (self.cleaned_data.get("registration_id") or "").strip()
        if reg and Doctor.objects.filter(registration_id__iexact=reg).exists():
            raise forms.ValidationError("This BMDC registration number is already registered.")
        return reg or None

    def clean_password(self):
        pw = self.cleaned_data.get("password")
        if pw:
            validate_password(pw)
        return pw

    @transaction.atomic
    def save_doctor(self):
        data = self.cleaned_data
        full_name = data["full_name"].strip()
        parts = full_name.split(None, 1)
        user = User(
            username=data["username"],
            email=data["email"],
            first_name=parts[0],
            last_name=parts[1] if len(parts) > 1 else "",
            phone=data["phone"].strip(),
            role="doctor",
            is_active=True,
            awaiting_activation=False,
            email_verified=True,
        )
        user.set_password(data["password"])
        user.save()

        base_slug = slugify(full_name) or f"doctor-{user.pk}"
        slug = base_slug
        counter = 1
        while Doctor.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1

        hospital = data.get("hospital")
        location = data.get("location") or (hospital.location if hospital else None)
        doctor = Doctor.objects.create(
            owner=user,
            name=full_name,
            slug=slug,
            specialty=data["specialty"],
            department=data.get("department"),
            hospital=hospital,
            location=location,
            designation=data.get("designation", "").strip(),
            degrees=data["degrees"].strip(),
            experience=data["experience"],
            phone=data["phone"].strip(),
            registration_id=data.get("registration_id"),
            min_fee=data.get("min_fee"),
            max_fee=data.get("max_fee"),
            about=data.get("about", "").strip(),
            services=data.get("services", "").strip(),
            consultation_types=["In-Clinic Visit"],
            review_name=full_name,
            review_email=data["email"],
            status="approved",
            active=True,
            verified=True,
        )
        if hospital:
            hospital.departments.add(data["specialty"])
            Chamber.objects.create(
                doctor=doctor,
                hospital=hospital,
                name=f"{hospital.name} — Consultation Chamber",
                address=hospital.address or hospital.name,
                phone=data["phone"].strip(),
                fee=data.get("min_fee"),
                location=location,
                active=True,
            )
        return doctor


@login_required
@admin_required("directory.add_doctor")
@transaction.atomic
def add_doctor(request):
    form = AdminDoctorCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            doctor = form.save_doctor()
        except IntegrityError:
            form.add_error(None, "A doctor with matching username, email, or BMDC ID already exists.")
        else:
            messages.success(
                request,
                f"Doctor '{doctor.name}' added and approved successfully.",
            )
            record_admin_action(request.user, doctor, "doctor_created", flag=ADDITION)
            return redirect("dashboard")
    return render(request, "dashboard_add_doctor.html", {"form": form})


@require_POST
@admin_required("directory.delete_doctor")
@transaction.atomic
def delete_doctor(request, pk):
    doctor = get_object_or_404(Doctor.objects.select_for_update(), pk=pk)
    doc_name = doctor.name
    owner = doctor.owner
    delete_owner = owner and owner.role == "doctor" and not owner.is_staff and not owner.is_superuser
    if delete_owner and not request.user.has_perm("accounts.delete_user"):
        raise PermissionDenied
    try:
        with transaction.atomic():
            record_admin_action(request.user, doctor, "doctor_deleted", flag=DELETION)
            doctor.delete()
            if delete_owner:
                owner.delete()
        messages.success(request, f"Doctor '{doc_name}' has been deleted.")
    except ProtectedError:
        doctor = Doctor.objects.select_for_update().get(pk=pk)
        deactivate_doctor(doctor)
        record_admin_action(request.user, doctor, "doctor_deactivate")
        messages.warning(
            request,
            f"Doctor '{doc_name}' has existing appointments or billing records, so the profile was deactivated instead of hard-deleted.",
        )
    return redirect("admin-doctors" if request.POST.get("return_to") == "doctor" else "dashboard")


def deactivate_doctor(doctor):
    doctor.active = False
    doctor.save(update_fields=["active"])
    if doctor.owner_id:
        User.objects.filter(pk=doctor.owner_id, role="doctor", is_staff=False).update(
            is_active=False, awaiting_activation=False,
        )
