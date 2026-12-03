from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from accounts.rbac import role_required
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Exists, F, OuterRef, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from publishing.models import Article
from care.forms import BookingForm
from care.models import Appointment
from accounts.views import Signup, _attach_dev_activation_hint, send_activation
from accounts.onboarding import listing_plans, needs_onboarding
from billing.models import PlanRequest
from care.channels import SMSClient
from django.db import IntegrityError, transaction
from .forms import ApplicationForm, TYPES
from .models import (
    Department,
    Doctor,
    HOSPITAL_CATEGORIES,
    Specialty,
    Hospital,
    Division,
    District,
    Upazila,
    ProfileChange,
)
from .search import search


def home(request):
    from .conditions import recommendations
    symptoms, diseases, _ = recommendations(request.GET.get('q', '').strip()[:150])
    qs = search(request.GET)
    public = Q(doctor__status="approved", doctor__active=True)
    extra = Q(
        additional_doctors__status="approved", additional_doctors__active=True
    ) & ~Q(additional_doctors__specialty=F("pk"))
    specialties = Specialty.objects.annotate(
        total=Count("doctor", filter=public, distinct=True)
        + Count("additional_doctors", filter=extra, distinct=True)
    )
    hospitals = Hospital.objects.annotate(total=Count("doctor", filter=public))
    tags = {}
    for values in Doctor.public().values_list("tags", flat=True):
        for tag in {t.strip() for t in values.split(",") if t.strip()}:
            tags[tag] = tags.get(tag, 0) + 1
    return render(
        request,
        "directory/home.html",
        {
            "urgent": symptoms.filter(urgent=True).exists() or diseases.filter(urgent=True).exists(),
            "page": Paginator(qs, 9).get_page(request.GET.get("page")),
            "specialties": specialties,
            "hospitals": hospitals,
            "departments": Department.objects.prefetch_related("specialties").all(),
            "divisions": Division.objects.all(),
            "districts": District.objects.select_related("division"),
            "upazilas": Upazila.objects.select_related("district"),
            "tags": sorted(tags.items(), key=lambda t: -t[1])[:14],
            "designations": Doctor.public()
            .exclude(designation="")
            .order_by("designation")
            .values_list("designation", flat=True)
            .distinct(),
            "genders": Doctor.public()
            .exclude(gender="")
            .order_by("gender")
            .values_list("gender", flat=True)
            .distinct(),
            "types": TYPES,
            "posts": Article.objects.filter(kind="blog", published=True)[:3],
            "services": Article.objects.filter(kind="services", published=True)[:3],
        },
    )


def detail(request, slug):
    doctor = get_object_or_404(
        Doctor.public().prefetch_related("chambers__schedules", "chambers__closures", "leave_dates"),
        slug=slug,
    )
    Doctor.objects.filter(pk=doctor.pk).update(views=F("views") + 1)
    doctor.views += 1
    from billing.patients import features
    from care.services import eligible_visits
    from care.availability import next_openings
    from .contact import whatsapp_link
    rights = features(request.user)
    chambers = [c for c in doctor.chambers.all() if c.active]
    openings = next_openings(doctor, chambers) if "availability" in rights else {}
    for chamber in chambers:
        chamber.next_opening = openings.get(chamber.pk)
        chamber.chat_url = whatsapp_link(chamber, rights)
    reviews = doctor.reviews.filter(approved=True).annotate(
        verified_visit=Q(appointment__status="completed")
    )
    return render(
        request,
        "directory/detail.html",
        {
            "doctor": doctor,
            "reviews": reviews,
            "rights": rights,
            "chambers": chambers,
            "doctor_chat": whatsapp_link(doctor, rights),
            "can_review": request.user.is_authenticated and eligible_visits(request.user, doctor).exists(),
            "distribution": reviews.order_by().values("rating").annotate(total=Count("id")).order_by("-rating"),
            "booking_form": BookingForm(doctor=doctor),
            "faqs": Article.objects.filter(kind="faq", published=True)[:4],
            "share_url": request.build_absolute_uri(doctor.get_absolute_url()),
            "related": Doctor.public()
            .filter(specialty=doctor.specialty)
            .exclude(pk=doctor.pk)[:3],
            "saved": request.user.is_authenticated
            and doctor.favorite_set.filter(patient=request.user).exists(),
            "rating": reviews.aggregate(value=Avg("rating"))["value"],
        },
    )


def apply(request):
    owner = request.user if request.user.is_authenticated else None
    if owner and Doctor.objects.filter(owner=owner).exists():
        return redirect("dashboard")
    onboarding = needs_onboarding(request.user)
    data = request.POST if request.method == "POST" else None
    selected_plan = request.session.get("listing_plan", "basic")
    if onboarding:
        plan = listing_plans().filter(pk=owner.onboarding_plan_id, monthly_usd__isnull=False).first()
        if (SMSClient().is_configured() and not owner.phone_verified) or not plan:
            return redirect("doctor-onboarding")
        selected_plan = plan.code
        if data is not None:
            data = data.copy()
            data["requested_plan"] = selected_plan
    form = ApplicationForm(
        data,
        request.FILES or None,
        initial={
            "requested_plan": selected_plan,
            **({"name": owner.get_full_name(), "phone": owner.phone,
                "review_name": owner.get_full_name(), "review_email": owner.email} if onboarding else {}),
        },
    )
    wants_account = not owner and request.POST.get("create_account") == "on"
    signup = Signup(
        request.POST if wants_account else None,
        prefix="account",
        use_required_attribute=False,
    )
    if form.is_valid() and (not wants_account or signup.is_valid()):
        try:
            with transaction.atomic():
                if wants_account:
                    owner = signup.save_pending()
                    owner.role = "doctor"
                    owner.save(update_fields=["role"])
                doctor = form.submit(owner)
                if onboarding and plan.code != "basic":
                    PlanRequest.objects.create(
                        doctor=doctor, plan=plan, months=1, quoted_usd=plan.monthly_usd
                    )
        except IntegrityError:
            form.add_error(
                None,
                "A matching account or registration already exists. Check your details.",
            )
        else:
            request.session.pop("listing_plan", None)
            if onboarding:
                if plan.code != "basic":
                    return redirect("doctor-checkout")
            if wants_account:
                sent, err = send_activation(owner, request=request)
                if sent and "console" in settings.EMAIL_BACKEND:
                    _attach_dev_activation_hint(request, owner)
                elif not sent:
                    messages.warning(
                        request,
                        f"Account created, but activation email delivery failed ({err}).",
                    )
                    _attach_dev_activation_hint(request, owner)
            send_mail(
                "Doctor profile received",
                "Your profile is pending review.",
                None,
                [doctor.review_email],
                fail_silently=True,
            )
            messages.success(request, "Your profile has been submitted for review.")
            if onboarding:
                return redirect("dashboard")
            return redirect("doctor-login" if wants_account else "home")
    return render(
        request,
        "directory/apply.html",
        {"form": form, "signup": signup, "wants_account": wants_account},
    )


def browse(request, kind, slug=None):
    model = Hospital if kind == "hospitals" else Specialty
    if slug:
        item = get_object_or_404(model, slug=slug)
        doctors = Doctor.public()
        doctors = (
            doctors.filter(Q(hospital=item) | Q(chambers__hospital=item)).distinct()
            if kind == "hospitals"
            else doctors.filter(
                Q(specialty=item) | Q(additional_specialties=item)
            ).distinct()
        )
        return render(
            request,
            "directory/browse.html",
            {"item": item, "doctors": doctors, "kind": kind},
        )
    rows = model.objects.all()
    if request.GET.get("q"):
        rows = rows.filter(
            Q(name__icontains=request.GET["q"]) | Q(name_bn__icontains=request.GET["q"])
        )
    if kind == "hospitals":
        for key, field in (
            ("location", "location_id"),
            ("district", "location__district_id"),
            ("division", "location__district__division_id"),
            ("specialty", "departments__id"),
        ):
            if request.GET.get(key):
                val = request.GET[key]
                rows = (
                    rows.filter(**{field: val})
                    if val.isascii() and val.isdigit() and len(val) < 10
                    else rows.none()
                )
        if request.GET.get("kind"):
            rows = rows.filter(kind=request.GET["kind"])
    return render(
        request,
        "directory/browse.html",
        {
            "items": rows.distinct(),
            "kind": kind,
            "divisions": Division.objects.all(),
            "districts": District.objects.select_related("division"),
            "locations": Upazila.objects.all(),
            "specialties": Specialty.objects.all(),
            "departments": Department.objects.prefetch_related("specialties"),
            "categories": [c[0] for c in HOSPITAL_CATEGORIES],
        },
    )


class EditForm(forms.ModelForm):
    consultation_types = forms.MultipleChoiceField(
        choices=[(item, item) for item in TYPES],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    new_photo = forms.ImageField(required=False, label="Replacement profile photo")

    class Meta:
        model = Doctor
        fields = [
            "name",
            "name_bn",
            "specialty",
            "hospital",
            "location",
            "designation",
            "degrees",
            "qualifications",
            "career",
            "experience",
            "gender",
            "languages",
            "about",
            "tags",
            "services",
            "consultation_types",
            "website",
            "phone",
            "whatsapp",
            "sub_specialty",
            "min_fee",
            "max_fee",
        ]

    def clean_new_photo(self):
        photo = self.cleaned_data.get("new_photo")
        if photo and (
            photo.size > 3_000_000 or photo.image.format not in ("JPEG", "PNG", "WEBP")
        ):
            raise forms.ValidationError("Choose a JPEG, PNG or WebP under 3 MB.")
        return photo

    def clean(self):
        data = super().clean()
        low, high = data.get("min_fee"), data.get("max_fee")
        if low is not None and high is not None and high < low:
            self.add_error("max_fee", "Maximum fee must cover the minimum fee.")
        return data


@login_required
def edit(request):
    doctor = get_object_or_404(Doctor, owner=request.user, status="approved")
    form = EditForm(request.POST or None, request.FILES or None, instance=doctor)
    if form.is_valid():
        changes = {}
        for field in form.changed_data:
            if field in EditForm.Meta.fields:
                value = form.cleaned_data[field]
                changes[field] = getattr(value, "pk", value)
        if not changes and not form.cleaned_data["new_photo"]:
            return redirect("dashboard")
        ProfileChange.objects.create(
            doctor=doctor, changes=changes, photo=form.cleaned_data["new_photo"]
        )
        messages.success(request, "Changes submitted for review.")
        return redirect("dashboard")
    return render(
        request, "form.html", {"form": form, "heading": "Update professional profile"}
    )


def locations(request):
    model, key = (
        (District, "division") if "division" in request.GET else (Upazila, "district")
    )
    value = request.GET.get(key, "")
    rows = (
        model.objects.filter(**{key + "_id": value})
        if value.isascii() and value.isdigit() and len(value) < 10
        else model.objects.none()
    )
    return JsonResponse(list(rows.values("id", "name", "name_bn")), safe=False)
