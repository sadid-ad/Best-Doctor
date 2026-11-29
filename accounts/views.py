from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from .models import User


# ---------------------------------------------------------------------------
# Shared helper – Signup form used by both doctor application AND the base
# patient registration path.
# ---------------------------------------------------------------------------

class Signup(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username", "email"]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email already has an account.")
        return email

    def save_pending(self):
        user = self.save(commit=False)
        user.is_active = False
        user.awaiting_activation = True
        user.save()
        return user


# ---------------------------------------------------------------------------
# Patient registration form
# ---------------------------------------------------------------------------

class PatientSignupForm(forms.ModelForm):
    full_name = forms.CharField(max_length=150, label="Full Name")
    date_of_birth = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="Date of Birth (optional)",
    )
    password1 = forms.CharField(widget=forms.PasswordInput, label="Password", min_length=8)
    password2 = forms.CharField(widget=forms.PasswordInput, label="Confirm Password")
    terms = forms.BooleanField(label="I agree to the Terms and Conditions")

    class Meta:
        model = User
        fields = ["email", "phone", "gender", "date_of_birth"]
        widgets = {"gender": forms.Select}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email already has an account.")
        return email

    def clean(self):
        data = super().clean()
        if data.get("password1") and data.get("password2") and data["password1"] != data["password2"]:
            self.add_error("password2", "Passwords do not match.")
        return data

    def save_patient(self):
        data = self.cleaned_data
        full_name = data["full_name"].strip()
        parts = full_name.split(None, 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
        # Build a unique username from email local part
        base = data["email"].split("@")[0].replace(".", "_")[:30]
        username = base
        counter = 1
        while User.objects.filter(username=username).exists():
            username = f"{base}_{counter}"
            counter += 1
        user = User(
            username=username,
            email=data["email"],
            first_name=first,
            last_name=last,
            phone=data.get("phone", ""),
            gender=data.get("gender", ""),
            date_of_birth=data.get("date_of_birth"),
            role="patient",
            is_active=False,
            awaiting_activation=True,
        )
        user.set_password(data["password1"])
        user.save()
        return user


# ---------------------------------------------------------------------------
# Activation helpers
# ---------------------------------------------------------------------------

def send_activation(user):
    url = reverse("activate", args=[user.pk, default_token_generator.make_token(user)])
    full_url = settings.PUBLIC_ORIGIN + url
    send_mail(
        "Activate your BEST DOCTORS account",
        f"Click the link below to activate your account:\n\n{full_url}",
        None,
        [user.email],
        fail_silently=True,
    )


class ActivationRequestForm(forms.Form):
    email = forms.EmailField()


def resend_activation(request):
    form = ActivationRequestForm(request.POST or None)
    if form.is_valid():
        user = User.objects.filter(
            email__iexact=form.cleaned_data["email"],
            is_active=False,
            awaiting_activation=True,
        ).first()
        if user:
            send_activation(user)
        messages.info(
            request,
            "If activation is pending, check your inbox for an activation link.",
        )
        return redirect("login")
    return render(
        request, "registration/resend_activation.html",
        {"form": form, "heading": "Resend activation email"}
    )


def activate(request, pk, token):
    user = get_object_or_404(User, pk=pk, is_active=False, awaiting_activation=True)
    if default_token_generator.check_token(user, token):
        user.is_active = True
        user.awaiting_activation = False
        user.save(update_fields=["is_active", "awaiting_activation"])
        messages.success(request, "Your account is activated. Please sign in.")
    else:
        messages.error(request, "The activation link is invalid or has expired.")
    return redirect("login")


# ---------------------------------------------------------------------------
# Patient registration view
# ---------------------------------------------------------------------------

def patient_signup(request):
    """Dedicated patient registration with premium-ready account."""
    form = PatientSignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save_patient()
        send_activation(user)
        messages.success(
            request,
            "Account created! Check your email to activate your BEST DOCTORS account.",
        )
        return redirect("login")
    return render(request, "registration/patient_signup.html", {"form": form})


# ---------------------------------------------------------------------------
# Legacy generic signup (kept for the doctor application inline flow)
# ---------------------------------------------------------------------------

def signup(request):
    form = Signup(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save_pending()
        send_activation(user)
        messages.success(request, "Check your email to activate your account.")
        return redirect("login")
    return render(request, "registration/patient_signup.html", {"heading": "Create an account", "form": None, "legacy_form": form})


# ---------------------------------------------------------------------------
# Account profile
# ---------------------------------------------------------------------------

class AccountForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "phone", "gender", "date_of_birth"]
        widgets = {"date_of_birth": forms.DateInput(attrs={"type": "date"})}


@login_required
def profile(request):
    form = AccountForm(request.POST or None, instance=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("dashboard")
    return render(request, "registration/account_profile.html", {"form": form, "heading": "My Account"})
