from uuid import uuid4

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils.translation import override

from billing.models import Plan
from care.channels import SMSClient
from directory.models import Doctor
from publishing.i18n import get_lang
from .models import User
from .verification import normalize_phone


def needs_onboarding(user):
    return (
        user.is_authenticated and user.is_active and user.email_verified
        and user.role == "doctor" and not Doctor.objects.filter(owner=user).exists()
    )


def listing_plans():
    return Plan.objects.filter(code__in=("basic", "standard", "pro")).order_by("pk")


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
                sent, _ = send_activation(user, request=request)
                request.session["doctor_activation_sent"] = sent
                return redirect("doctor-onboarding")
        return render(request, "registration/doctor_join.html", {"form": form})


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
    selected = request.session.get("onboarding_plan", "")
    invalid_plan = False
    if request.method == "POST" and not phone_required:
        code = request.POST.get("plan", "")
        if plans.filter(code=code).exists():
            request.session["onboarding_plan"] = code
            return redirect("apply")
        invalid_plan = True
    return render(request, "registration/doctor_onboarding.html", {
        "plans": plans,
        "selected": selected,
        "phone_required": phone_required,
        "invalid_plan": invalid_plan,
    })
