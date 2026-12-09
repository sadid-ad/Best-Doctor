from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils.translation import override
from django.views.decorators.cache import never_cache

from billing.models import Plan
from care.channels import SMSClient
from directory.models import Doctor, DoctorProfileCompletion
from publishing.i18n import get_lang
from .models import User
from .verification import normalize_phone


PLAN_COPY = {
    "basic": {
        "en": ("Basic", ("Standard listing",)),
        "bn": ("বেসিক", ("সাধারণ তালিকাভুক্তি",)),
        "icon": "bi-hospital",
    },
    "standard": {
        "en": ("Standard", ("Own number", "Website", "SEO", "Tags", "Verified badge")),
        "bn": ("স্ট্যান্ডার্ড", ("নিজস্ব ফোন নম্বর", "ওয়েবসাইট", "সার্চ ইঞ্জিন অপটিমাইজেশন", "ট্যাগ", "যাচাইকৃত ব্যাজ")),
        "icon": "bi-patch-check",
    },
    "pro": {
        "en": ("Pro", ("Top placement", "Email alerts", "WhatsApp alerts", "SMS alerts")),
        "bn": ("প্রো", ("তালিকার শীর্ষে স্থান", "ইমেইল বিজ্ঞপ্তি", "হোয়াটসঅ্যাপ বিজ্ঞপ্তি", "এসএমএস বিজ্ঞপ্তি")),
        "icon": "bi-stars",
    },
}


def needs_onboarding(user):
    return (
        user.is_authenticated and user.is_active
        and user.role == "doctor" and not Doctor.objects.filter(owner=user).exists()
    )


def listing_plans():
    return Plan.objects.filter(
        Q(code="basic", monthly_usd=0)
        | Q(code__in=("standard", "pro"), monthly_usd__gt=0)
    ).order_by("code")


def plan_content(code, plan, language):
    title, defaults = PLAN_COPY[code][language]
    configured = getattr(plan, f"benefits_{language}", "")
    benefits = [line.strip() for line in configured.splitlines() if line.strip()]
    if plan:
        if language == "en" or plan.label != PLAN_COPY[code]["en"][0]:
            title = plan.label
        if language == "bn" and plan.label_bn:
            title = plan.label_bn
    return {"title": title, "benefits": benefits or defaults}


def onboarding_route(user):
    if user.onboarding_plan_id and DoctorProfileCompletion.objects.filter(owner=user).exists():
        return "doctor-profile-completion"
    return "doctor-onboarding"


class DoctorJoinForm(forms.Form):
    full_name = forms.CharField(
        max_length=150, label="Full Name", widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    email = forms.EmailField(
        max_length=254, label="Email Address", widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    phone = forms.CharField(
        max_length=32, label="Phone Number", widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"})
    )
    password1 = forms.CharField(
        label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Confirm Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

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
            is_active=True,
            awaiting_activation=False,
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


@never_cache
def join_doctor(request):
    from care.notifications import notify, notify_admins

    if request.user.is_authenticated:
        if request.user.role == "doctor":
            if needs_onboarding(request.user) or request.user.awaiting_activation:
                return redirect(onboarding_route(request.user))
            return redirect("dashboard")
        return render(request, "registration/doctor_join.html", {"switch_account": True})
    language = get_lang(request)
    with override(language):
        form = DoctorJoinForm(
            request.POST if request.method == "POST" else None,
            language=language,
        )
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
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
                login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
                return redirect("doctor-onboarding")
        return render(request, "registration/doctor_join.html", {"form": form})


@transaction.atomic
@never_cache
def doctor_onboarding(request):
    if not request.user.is_authenticated:
        return redirect("doctor-login")
    if not needs_onboarding(request.user):
        return redirect("dashboard")

    phone_required = SMSClient().is_configured() and not request.user.phone_verified
    plans = listing_plans()
    selected = request.user.onboarding_plan_id
    invalid_plan = False
    if request.method == "POST" and not phone_required:
        choices = request.POST.getlist("plan")
        plan = plans.filter(code=choices[0]).first() if len(choices) == 1 else None
        if plan:
            owner = User.objects.select_for_update().get(pk=request.user.pk)
            if not needs_onboarding(owner):
                return redirect("dashboard")
            if owner.onboarding_plan_id != plan.pk:
                owner.onboarding_plan = plan
                owner.save(update_fields=["onboarding_plan"])
            return redirect("doctor-profile-completion")
        invalid_plan = True
    cards = []
    available = {}
    if not phone_required:
        language = get_lang(request)
        available = {plan.code: plan for plan in plans}
        for code, copy in PLAN_COPY.items():
            plan = available.get(code)
            price = checkout_total = ""
            if plan and code != "basic":
                display_bdt = plan.display_currency == "BDT" and plan.monthly_bdt is not None
                price = f"৳{plan.monthly_bdt:,.2f}" if display_bdt else f"${plan.monthly_usd:,.2f}"
                if display_bdt or plan.term_months > 1:
                    checkout_total = f"${plan.checkout_total_usd:,.2f} USD"
            cards.append({
                "plan": plan, "code": code, **plan_content(code, plan, language), "icon": copy["icon"],
                "price": price, "checkout_total": checkout_total,
            })
    return render(request, "registration/doctor_onboarding.html", {
        "cards": cards,
        "plans_available": bool(available),
        "selected": selected,
        "phone_required": phone_required,
        "invalid_plan": invalid_plan,
    })
