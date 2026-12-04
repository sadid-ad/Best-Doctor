from uuid import uuid4

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils.translation import override

from billing.models import Plan
from care.channels import SMSClient
from directory.models import Doctor, DoctorProfileCompletion
from publishing.i18n import get_lang
from .models import User
from .verification import normalize_phone


PLAN_COPY = {
    "basic": {
        "en": ("Basic", ("1 Chamber", "Standard Listing")),
        "bn": ("বেসিক", ("১টি চেম্বার", "সাধারণ তালিকাভুক্তি")),
        "icon": "bi-hospital",
    },
    "standard": {
        "en": ("Standard", ("2 Chambers", "Own Phone Number", "Website", "SEO", "Tags", "Verified Badge")),
        "bn": ("স্ট্যান্ডার্ড", ("২টি চেম্বার", "নিজস্ব ফোন নম্বর", "ওয়েবসাইট", "সার্চ ইঞ্জিন অপটিমাইজেশন", "ট্যাগ", "যাচাইকৃত ব্যাজ")),
        "icon": "bi-patch-check",
    },
    "pro": {
        "en": ("Pro", ("Unlimited Chambers", "Top Placement", "Email Alerts", "WhatsApp Alerts", "SMS Alerts")),
        "bn": ("প্রো", ("সীমাহীন চেম্বার", "তালিকার শীর্ষে স্থান", "ইমেইল বিজ্ঞপ্তি", "হোয়াটসঅ্যাপ বিজ্ঞপ্তি", "এসএমএস বিজ্ঞপ্তি")),
        "icon": "bi-stars",
    },
}


def needs_onboarding(user):
    return (
        user.is_authenticated and user.is_active and user.email_verified
        and user.role == "doctor" and not Doctor.objects.filter(owner=user).exists()
    )


def listing_plans():
    return Plan.objects.filter(
        Q(code="basic", monthly_usd=0)
        | Q(code__in=("standard", "pro"), monthly_usd__gt=0)
    ).order_by("code")


def onboarding_route(user):
    if user.onboarding_plan_id and DoctorProfileCompletion.objects.filter(owner=user).exists():
        return "doctor-profile-completion"
    return "doctor-onboarding"


class DoctorJoinForm(forms.Form):
    full_name = forms.CharField(max_length=150, label="Full Name")
    email = forms.EmailField(label="Email Address", max_length=254)
    phone = forms.CharField(
        max_length=32, label="Phone Number", widget=forms.TextInput(attrs={"type": "tel"})
    )
    password1 = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm Password", strip=False, widget=forms.PasswordInput)

    def __init__(self, *args, language="en", **kwargs):
        super().__init__(*args, **kwargs)
        self.language = language
        if language == "bn":
            labels = ("পুরো নাম", "ইমেইল ঠিকানা", "ফোন নম্বর", "পাসওয়ার্ড", "পাসওয়ার্ড নিশ্চিত করুন")
            for field, label in zip(self.fields.values(), labels):
                field.label = label
                field.error_messages["required"] = "এই ঘরটি পূরণ করুন।"
            self.fields["email"].error_messages["invalid"] = "সঠিক ইমেইল ঠিকানা লিখুন।"

    def text(self, english, bangla):
        return bangla if self.language == "bn" else english

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
            raise ValidationError(self.text(
                "This email is already associated with an account.",
                "এই ইমেইল দিয়ে ইতিমধ্যে একটি অ্যাকাউন্ট রয়েছে।",
            ))
        return email

    def clean_phone(self):
        try:
            return normalize_phone(self.cleaned_data["phone"])
        except ValidationError:
            raise ValidationError(self.text(
                "Enter a valid Bangladesh mobile or international phone number.",
                "সঠিক বাংলাদেশি মোবাইল নম্বর বা আন্তর্জাতিক ফোন নম্বর লিখুন।",
            ), code="invalid")

    def clean(self):
        data = super().clean()
        name = data.get("full_name", "").split(None, 1)
        self.pending_user = User(
            username=f"doctor-{uuid4().hex}",
            first_name=name[0] if name else "",
            last_name=name[1] if len(name) > 1 else "",
            email=data.get("email", ""),
            phone=data.get("phone", ""),
            role="doctor",
            is_active=False,
            awaiting_activation=True,
        )
        password = data.get("password1")
        if password:
            try:
                validate_password(password, self.pending_user)
            except ValidationError as error:
                self.add_error("password1", error)
        if data.get("password2") and password and data["password2"] != password:
            self.add_error("password2", self.text(
                "Passwords do not match.", "পাসওয়ার্ড দুটি মিলছে না।",
            ))
        return data

    def save(self):
        self.pending_user.set_password(self.cleaned_data["password1"])
        self.pending_user.save()
        return self.pending_user


def join_doctor(request):
    from .views import send_activation
    from care.notifications import notify, notify_admins

    if request.user.is_authenticated:
        return redirect("doctor-onboarding" if needs_onboarding(request.user) else "dashboard")
    language = get_lang(request)
    with override(language):
        form = DoctorJoinForm(
            request.POST if request.method == "POST" else None,
            language=language,
        )
        if request.method == "POST" and form.is_valid():
            try:
                user = form.save()
            except IntegrityError:
                form.add_error("email", form.text(
                    "This email is already associated with an account.",
                    "এই ইমেইল দিয়ে ইতিমধ্যে একটি অ্যাকাউন্ট রয়েছে।",
                ))
            else:
                values = {"event": "doctor_registered", "key": f"doctor-registered:{user.pk}", "reference": user.pk}
                notify(user, **values)
                notify_admins(**values)
                sent, _ = send_activation(user, request=request)
                request.session["doctor_activation_sent"] = sent
                return redirect("doctor-onboarding")
        return render(request, "registration/doctor_join.html", {"form": form})


@transaction.atomic
def doctor_onboarding(request):
    if not request.user.is_authenticated:
        if "doctor_activation_sent" not in request.session:
            return redirect("doctor-login")
        return render(request, "registration/doctor_onboarding.html", {
            "activation_pending": True,
            "activation_sent": request.session["doctor_activation_sent"],
        })
    if not needs_onboarding(request.user):
        return redirect("dashboard")

    phone_required = SMSClient().is_configured() and not request.user.phone_verified
    plans = listing_plans()
    selected = request.user.onboarding_plan_id
    invalid_plan = False
    if request.method == "POST" and not phone_required:
        code = request.POST.get("plan", "")
        plan = plans.filter(code=code, monthly_usd__isnull=False).first()
        if plan:
            owner = User.objects.select_for_update().get(pk=request.user.pk)
            if not needs_onboarding(owner):
                return redirect("dashboard")
            owner.onboarding_plan = plan
            owner.save(update_fields=["onboarding_plan"])
            return redirect("doctor-profile-completion")
        invalid_plan = True
    cards = []
    if not phone_required:
        language = get_lang(request)
        for plan in plans:
            title, benefits = PLAN_COPY[plan.code][language]
            cards.append({
                "plan": plan, "title": title, "benefits": benefits,
                "icon": PLAN_COPY[plan.code]["icon"],
                "price": f"{plan.monthly_usd:,.2f}" if plan.monthly_usd is not None else "",
            })
    return render(request, "registration/doctor_onboarding.html", {
        "cards": cards,
        "selected": selected,
        "phone_required": phone_required,
        "invalid_plan": invalid_plan,
    })
