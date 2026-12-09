import logging
import unicodedata
from copy import copy
from uuid import uuid4
from urllib.parse import unquote, urlsplit

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

from directory.models import Doctor, Specialty
from directory.contact import phone_digits
from publishing.i18n import get_lang
from .models import User
from .onboarding import needs_onboarding, onboarding_route
from .activity import record_admin_action
from .rbac import admin_required, is_admin

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Custom Login Form & Role-Based Login View
# ---------------------------------------------------------------------------


class EmailOrUsernameAuthenticationForm(AuthenticationForm):
    username = forms.CharField(
        label="Username or Email",
        widget=forms.TextInput(attrs={"autofocus": True}),
    )

    error_messages = {
        "invalid_login": "Invalid username/email or password. Please try again.",
        "inactive": (
            "Your account is not activated yet. Please check your email for the "
            "activation link or request a new one."
        ),
    }

    def clean(self):
        username = (self.cleaned_data.get("username") or "").strip()
        password = self.cleaned_data.get("password")

        if username and password:
            candidate = (
                User.objects.filter(username__iexact=username).first()
                or User.objects.filter(email__iexact=username).first()
            )
            if (
                candidate is not None
                and candidate.check_password(password)
                and candidate.role == "doctor"
            ):
                doc_profile = Doctor.objects.filter(owner=candidate).first()
                onboarding_ready = doc_profile is None and candidate.is_active and (
                    candidate.email_verified or candidate.awaiting_activation
                )
                if doc_profile and doc_profile.status in ("inactive", "pending"):
                    onboarding_ready = candidate.email_verified and hasattr(doc_profile, "profile_completion")
                if not onboarding_ready and (doc_profile is None or doc_profile.status != "approved"):
                    status_label = doc_profile.status if doc_profile else "pending"
                    if status_label == "pending":
                        raise forms.ValidationError(
                            "Your doctor account is pending admin approval. You can sign in once an administrator approves your profile.",
                            code="doctor_pending",
                        )
                    raise forms.ValidationError(
                        "Your doctor account is not approved for sign in.",
                        code="doctor_not_approved",
                    )

            self.user_cache = authenticate(
                self.request, username=username, password=password
            )
            if self.user_cache is None:
                if (
                    candidate is not None
                    and candidate.check_password(password)
                    and not candidate.is_active
                ):
                    if self.request is not None and candidate.awaiting_activation and "console" in settings.EMAIL_BACKEND:
                        _attach_dev_activation_hint(self.request, candidate)
                    raise forms.ValidationError(
                        self.error_messages["inactive"],
                        code="inactive",
                    )
                raise self.get_invalid_login_error()
            self.confirm_login_allowed(self.user_cache)

        return self.cleaned_data


def booking_next(target):
    if not target.startswith("/") or not url_has_allowed_host_and_scheme(
        target, allowed_hosts=set()
    ):
        return ""
    try:
        match = resolve(unquote(urlsplit(target).path))
    except (ValueError, Resolver404):
        return ""
    return target if match.url_name == "book-appointment" else ""


class RoleLoginView(LoginView):
    authentication_form = EmailOrUsernameAuthenticationForm
    redirect_authenticated_user = False

    def form_valid(self, form):
        if booking_next(self.get_redirect_url()) and form.get_user().role != "patient":
            form.add_error(None, "এই বুকিংয়ের জন্য রোগীর অ্যাকাউন্ট ব্যবহার করুন।" if get_lang(self.request) == "bn"
                           else "Use a patient account to book this appointment.")
            return self.form_invalid(form)
        return super().form_valid(form)

    def get_success_url(self):
        user = self.request.user
        if needs_onboarding(user):
            return reverse(onboarding_route(user))
        if user.role == "doctor" and Doctor.objects.filter(
            owner=user, status="inactive", profile_completion__isnull=False,
            planrequest__woo_order__isnull=False,
        ).exists():
            return reverse("doctor-checkout")
        redirect_to = self.get_redirect_url()
        if redirect_to:
            restricted = redirect_to.startswith("/admin") or redirect_to.startswith(
                "/operations"
            )
            if not restricted or is_admin(user):
                return redirect_to
        if is_admin(user):
            return "/dashboard/"
        if user.role == "doctor":
            return "/dashboard/"
        return "/dashboard/"


class DoctorLoginView(RoleLoginView):
    template_name = "registration/doctor_login.html"

    def form_valid(self, form):
        if form.get_user().role != "doctor":
            form.add_error(
                None, "ডাক্তার অ্যাকাউন্ট দিয়ে লগইন করুন।" if get_lang(self.request) == "bn"
                else "Sign in with a doctor account.",
            )
            return self.form_invalid(form)
        return super().form_valid(form)


class AdminLoginView(RoleLoginView):
    template_name = "registration/admin_login.html"

    def form_valid(self, form):
        user = form.get_user()
        if not is_admin(user):
            form.add_error(None, "This account does not have Admin privileges.")
            return self.form_invalid(form)
        return super().form_valid(form)

    def get_success_url(self):
        return "/dashboard/"


# ---------------------------------------------------------------------------
# Shared helper – Signup form used by both doctor application AND the base
# legacy registration path.
# ---------------------------------------------------------------------------


class Signup(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username", "email"]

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
    username = forms.CharField(max_length=150, required=False, label="Username")
    date_of_birth = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="Date of Birth (optional)",
    )
    password1 = forms.CharField(
        widget=forms.PasswordInput, label="Password", min_length=8
    )
    password2 = forms.CharField(widget=forms.PasswordInput, label="Confirm Password")
    terms = forms.BooleanField(label="I agree to the Terms and Conditions")

    class Meta:
        model = User
        fields = ["username", "email", "phone", "gender", "date_of_birth"]
        widgets = {"gender": forms.Select}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["phone"].required = True

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip()
        if username and User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email already has an account.")
        return email

    def clean_password1(self):
        password1 = self.cleaned_data.get("password1")
        if password1:
            validate_password(password1)
        return password1

    def clean(self):
        data = super().clean()
        if (
            data.get("password1")
            and data.get("password2")
            and data["password1"] != data["password2"]
        ):
            self.add_error("password2", "Passwords do not match.")
        return data

    def save_patient(self):
        data = self.cleaned_data
        full_name = data["full_name"].strip()
        parts = full_name.split(None, 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
        username = (data.get("username") or "").strip()
        if not username:
            base = data["email"].split("@")[0].replace(".", "_")[:30] or "patient"
            username = base
            counter = 1
            while User.objects.filter(username__iexact=username).exists():
                username = f"{base}_{counter}"
                counter += 1
        user = User(
            username=username,
            email=data["email"],
            first_name=first,
            last_name=last,
            phone=data.get("phone", "").strip(),
            gender=data.get("gender", ""),
            date_of_birth=data.get("date_of_birth"),
            role="patient",
            is_active=True,
            awaiting_activation=False,
        )
        user.set_password(data["password1"])
        user.save()
        return user


# ---------------------------------------------------------------------------
# Doctor registration form (account + pending Doctor profile)
# ---------------------------------------------------------------------------


class DoctorSignupForm(forms.Form):
    full_name = forms.CharField(max_length=200, label="Full Name")
    username = forms.CharField(max_length=150, label="Username")
    email = forms.EmailField(label="Email Address")
    phone = forms.CharField(max_length=32, label="Phone Number")
    degrees = forms.CharField(max_length=300, label="Medical Degree(s)")
    specialty = forms.ModelChoiceField(
        queryset=Specialty.objects.all(), label="Specialty"
    )
    registration_id = forms.CharField(
        max_length=100,
        required=False,
        label="BMDC Registration Number (where applicable)",
    )
    experience = forms.IntegerField(
        min_value=0, max_value=80, label="Experience (Years)"
    )
    password1 = forms.CharField(
        widget=forms.PasswordInput, label="Password", min_length=8
    )
    password2 = forms.CharField(widget=forms.PasswordInput, label="Confirm Password")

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
            raise forms.ValidationError(
                "A doctor profile with this BMDC registration number already exists."
            )
        return reg

    def clean_password1(self):
        password1 = self.cleaned_data.get("password1")
        if password1:
            validate_password(password1)
        return password1

    def clean(self):
        data = super().clean()
        if (
            data.get("password1")
            and data.get("password2")
            and data["password1"] != data["password2"]
        ):
            self.add_error("password2", "Passwords do not match.")
        return data

    @transaction.atomic
    def save_doctor(self):
        data = self.cleaned_data
        full_name = data["full_name"].strip()
        parts = full_name.split(None, 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""

        user = User(
            username=data["username"],
            email=data["email"],
            first_name=first,
            last_name=last,
            phone=data["phone"].strip(),
            role="doctor",
            is_active=False,
            awaiting_activation=True,
        )
        user.set_password(data["password1"])
        user.save()

        norm = unicodedata.normalize("NFC", full_name)
        slug_parts = [
            "".join(c for c in word if unicodedata.category(c)[0] in "LMN")
            for word in norm.split()
        ]
        slug = "-".join(filter(None, slug_parts))[:190] or "doctor"
        slug = f"{slug}-{uuid4().hex[:8]}"

        doctor = Doctor.objects.create(
            owner=user,
            name=full_name,
            slug=slug,
            specialty=data["specialty"],
            degrees=data["degrees"].strip(),
            phone=data["phone"].strip(),
            experience=data["experience"],
            registration_id=data.get("registration_id") or None,
            review_name=full_name,
            review_email=data["email"],
            status="pending",
            verified=False,
        )
        return user, doctor


# ---------------------------------------------------------------------------
# Activation helpers
# ---------------------------------------------------------------------------


class DoctorEmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = "accounts.doctor-email-verification"

    def _make_hash_value(self, user, timestamp):
        # A pending doctor can sign back in before opening the verification email.
        verification_user = copy(user)
        verification_user.last_login = None
        return super()._make_hash_value(verification_user, timestamp)


doctor_email_verification_tokens = DoctorEmailVerificationTokenGenerator()


def _activation_token_generator(user):
    if user.role == "doctor" and user.is_active and user.awaiting_activation:
        return doctor_email_verification_tokens
    return default_token_generator


def get_activation_url(user, request=None):
    generator = _activation_token_generator(user)
    url = reverse("activate", args=[user.pk, generator.make_token(user)])
    if request is not None:
        return request.build_absolute_uri(url)
    return settings.PUBLIC_ORIGIN + url


def send_activation(user, request=None, *, language="en"):
    full_url = get_activation_url(user, request=None)
    subject = "Activate your BEST DOCTORS account"
    body = "Click the link below to activate your account:"
    if user.role == "doctor" and user.is_active and user.awaiting_activation:
        subject = "Verify your BEST DOCTORS email address"
        body = "Open the link below to verify your email address:"
        if language == "bn":
            subject = "BEST DOCTORS-এ আপনার ইমেইল ঠিকানা যাচাই করুন"
            body = "আপনার ইমেইল ঠিকানা যাচাই করতে নিচের লিংকটি খুলুন:"
    try:
        send_mail(
            subject,
            f"{body}\n\n{full_url}",
            None,
            [user.email],
            fail_silently=False,
        )
        return True, None
    except Exception as exc:
        logger.exception("Failed to send activation email to %s", user.email)
        return False, str(exc)


def _attach_dev_activation_hint(request, user):
    """In DEBUG mode with console backend (or SMTP fallback), show the activation link."""
    if settings.DEBUG:
        link = get_activation_url(user, request=request)
        messages.info(
            request,
            format_html(
                'Development activation link: <a href="{}" style="font-weight:700;text-decoration:underline">Click here to activate your account</a>',
                link,
            ),
        )


class ActivationRequestForm(forms.Form):
    email = forms.EmailField()


def resend_activation(request):
    form = ActivationRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.filter(
            Q(is_active=False) | Q(role="doctor"),
            email__iexact=form.cleaned_data["email"],
            awaiting_activation=True,
        ).first()
        if user:
            sent, err = send_activation(user, request=request, language=get_lang(request))
            if not sent:
                messages.error(
                    request,
                    f"Could not send activation email: {err}",
                )
                _attach_dev_activation_hint(request, user)
                return render(
                    request,
                    "registration/resend_activation.html",
                    {"form": form, "heading": "Resend activation email"},
                )
            if "console" in settings.EMAIL_BACKEND:
                _attach_dev_activation_hint(request, user)
            if user.role == "doctor" and request.user.pk == user.pk:
                request.session["doctor_activation_sent"] = True
                return redirect("doctor-onboarding")
        messages.info(
            request,
            "If activation is pending, check your inbox (or terminal in development) for an activation link.",
        )
        return redirect("login")
    return render(
        request,
        "registration/resend_activation.html",
        {"form": form, "heading": "Resend activation email"},
    )


def activate(request, pk, token):
    user = get_object_or_404(User, pk=pk)
    login_route = "doctor-login" if user.role == "doctor" else "login"
    if user.is_active and not user.awaiting_activation:
        messages.info(request, "Your account is already activated. Please sign in.")
        return redirect(login_route)
    generator = _activation_token_generator(user)
    if user.awaiting_activation and (
        generator.check_token(user, token)
        or (generator is not default_token_generator and default_token_generator.check_token(user, token))
    ):
        user.is_active = True
        user.awaiting_activation = False
        user.email_verified = True
        user.save(update_fields=["is_active", "awaiting_activation", "email_verified"])
        if user.role == "doctor" and request.user.pk == user.pk:
            if needs_onboarding(user):
                return redirect(onboarding_route(user))
            return redirect("dashboard")
        messages.success(request, "Your account is activated. Please sign in.")
        return redirect(login_route)
    return render(
        request,
        "registration/activation_result.html",
        {
            "activated": False,
            "already_active": False,
            "message": "The activation link is invalid or has expired.",
        },
        status=400,
    )


# ---------------------------------------------------------------------------
# Registration views
# ---------------------------------------------------------------------------


class BookingSignupForm(PatientSignupForm):
    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("username", "gender", "date_of_birth", "terms"):
            del self.fields[name]
        self.order_fields(["full_name", "email", "phone", "password1", "password2"])
        self.fields["password1"].strip = self.fields["password2"].strip = False
        if language == "bn":
            for name, label in zip(self.fields, (
                "পুরো নাম", "ইমেইল", "ফোন নম্বর", "পাসওয়ার্ড", "পাসওয়ার্ড নিশ্চিত করুন",
            )):
                self.fields[name].label = label

    def clean_phone(self):
        return "+" + phone_digits(self.cleaned_data["phone"])


@never_cache
def patient_signup(request):
    """Dedicated patient registration with immediate sign-in readiness."""
    target = booking_next(request.POST.get("next", request.GET.get("next", "")))
    if target and request.user.is_authenticated:
        return redirect(target)
    form = (BookingSignupForm(request.POST or None, language=get_lang(request))
            if target else PatientSignupForm(request.POST or None))
    if request.method == "POST" and form.is_valid():
        try:
            user = form.save_patient()
        except IntegrityError:
            form.add_error(
                None, "An account with this username or email already exists."
            )
        else:
            if target:
                auth_login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
                return redirect(target)
            messages.success(
                request,
                "Patient account created successfully! You can sign in now.",
            )
            return redirect("login")
    if target:
        return render(request, "registration/booking_signup.html", {"form": form, "next": target})
    return render(request, "registration/patient_signup.html", {"form": form})


def doctor_signup(request):
    from care.notifications import notify, notify_admins
    """Dedicated doctor registration creating user + pending Doctor profile."""
    form = DoctorSignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            user, _doctor = form.save_doctor()
        except IntegrityError:
            form.add_error(
                None,
                "A matching username, email, or BMDC registration number already exists.",
            )
        else:
            values = {"event": "doctor_registered", "key": f"doctor-registered:{user.pk}", "reference": user.pk}
            notify(user, **values)
            notify_admins(**values)
            values = {"event": "profile_submitted", "key": f"doctor-profile:{_doctor.pk}", "reference": _doctor.pk}
            notify(user, **values)
            notify_admins(**values)
            messages.success(
                request,
                "Doctor account and profile submitted! You can sign in once an administrator approves your profile.",
            )
            return redirect("doctor-login")
    return render(request, "registration/doctor_signup.html", {"form": form})


def signup(request):
    form = Signup(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save_pending()
        sent, err = send_activation(user)
        if sent:
            messages.success(request, "Check your email to activate your account.")
        else:
            messages.warning(
                request,
                f"Account created, but activation email delivery failed ({err}).",
            )
        return redirect("login")
    return render(
        request,
        "registration/patient_signup.html",
        {"heading": "Create an account", "form": None, "legacy_form": form},
    )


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
    return render(
        request,
        "registration/account_profile.html",
        {"form": form, "heading": "My Account"},
    )


@login_required
def phone_verify(request):
    from care.channels import SMSClient
    from .verification import send_phone_otp, verify_phone_otp

    sms_configured = SMSClient().is_configured()
    phone = request.POST.get("phone") or request.user.phone
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "send":
            ok, msg = send_phone_otp(request.user, phone)
            (messages.success if ok else messages.error)(request, msg)
        elif action == "verify":
            code = request.POST.get("code", "")
            ok, msg = verify_phone_otp(request.user, phone, code)
            (messages.success if ok else messages.error)(request, msg)
            if ok:
                return redirect("doctor-onboarding" if needs_onboarding(request.user) else "phone-verify")
    return render(
        request,
        "registration/phone_verify.html",
        {"sms_configured": sms_configured, "phone": phone, "doctor_onboarding": needs_onboarding(request.user)},
    )


class AdminCreateForm(forms.Form):
    first_name = forms.CharField(max_length=150, label="First Name")
    last_name = forms.CharField(max_length=150, required=False, label="Last Name")
    username = forms.CharField(max_length=150, label="Username")
    email = forms.EmailField(label="Email Address")
    phone = forms.CharField(max_length=32, required=False, label="Phone Number")
    password1 = forms.CharField(
        widget=forms.PasswordInput, label="Password", min_length=8
    )
    password2 = forms.CharField(widget=forms.PasswordInput, label="Confirm Password")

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

    def clean_password1(self):
        pw = self.cleaned_data.get("password1")
        if pw:
            validate_password(pw)
        return pw

    def clean(self):
        data = super().clean()
        if (
            data.get("password1")
            and data.get("password2")
            and data["password1"] != data["password2"]
        ):
            self.add_error("password2", "Passwords do not match.")
        return data

    @transaction.atomic
    def save_admin(self):
        from django.contrib.auth.models import Group, Permission

        data = self.cleaned_data
        admin_user = User(
            username=data["username"],
            email=data["email"],
            first_name=data["first_name"].strip(),
            last_name=(data.get("last_name") or "").strip(),
            phone=(data.get("phone") or "").strip(),
            role="admin",
            is_staff=True,
            is_active=True,
            awaiting_activation=False,
            email_verified=True,
        )
        admin_user.set_password(data["password1"])
        admin_user.save()

        group, _ = Group.objects.get_or_create(name="Best Doctor admin")
        permissions = Permission.objects.filter(
            content_type__app_label__in=["directory", "care", "publishing", "billing"]
        ) | Permission.objects.filter(
            content_type__app_label="accounts",
            codename__in=[
                "view_user",
                "change_user",
                "view_patientprofile",
                "change_patientprofile",
                "manage_patient_accounts",
            ],
        )
        group.permissions.set(permissions)
        admin_user.groups.add(group)
        return admin_user


@admin_required("accounts.add_user")
@transaction.atomic
def create_admin(request):
    form = AdminCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        new_admin = form.save_admin()
        record_admin_action(request.user, new_admin, "admin_created")
        messages.success(
            request, f"New Admin account '{new_admin.username}' created successfully."
        )
        return redirect("dashboard")
    return render(request, "registration/create_admin.html", {"form": form})
