from uuid import uuid4
import unicodedata

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import transaction
from django.utils.text import slugify

from .models import Chamber, District, Division, Doctor, Schedule, Department

TYPES = ["In-Clinic Visit", "Telehealth", "Online Video"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
phone_validator = RegexValidator(
    r"^\+?[\d ()-]{7,25}$", "Enter a valid contact number."
)


def save_chamber(doctor, *, name, clinic_name, hospital, location, address, phone, fee, days, opens, closes):
    chamber = Chamber.objects.create(
        doctor=doctor, hospital=hospital, location=location, name=name, clinic_name=clinic_name,
        address=address, phone=phone, fee=fee,
    )
    Schedule.objects.bulk_create(
        [Schedule(chamber=chamber, weekday=day, opens=opens, closes=closes) for day in days]
    )


def save_primary_chamber(doctor, *, name, address, phone, fee, days, opens, closes):
    save_chamber(
        doctor, name=name, clinic_name=name if not doctor.hospital_id else "",
        hospital=doctor.hospital, location=doctor.location, address=address, phone=phone,
        fee=fee, days=days, opens=opens, closes=closes,
    )


class ApplicationForm(forms.ModelForm):
    name = forms.CharField(label="Doctor name (English)")
    name_bn = forms.CharField(label="Doctor name (বাংলা)")
    phone = forms.CharField(validators=[phone_validator], label="Direct phone number")
    division = forms.ModelChoiceField(queryset=Division.objects.all())
    district = forms.ModelChoiceField(queryset=District.objects.all())
    consultation_types = forms.MultipleChoiceField(
        choices=[(v, v) for v in TYPES], widget=forms.CheckboxSelectMultiple
    )
    chamber_name = forms.CharField(max_length=200)
    address = forms.CharField(widget=forms.Textarea)
    opens = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}))
    closes = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}))
    days = forms.TypedMultipleChoiceField(
        choices=enumerate(DAYS), coerce=int, widget=forms.CheckboxSelectMultiple
    )
    chamber_phone = forms.CharField(validators=[phone_validator], required=False)
    chamber_fee = forms.IntegerField(min_value=0, required=False)
    requested_plan = forms.CharField(
        required=False,
        initial="basic",
        widget=forms.HiddenInput,
    )
    registration_id = forms.CharField(
        max_length=100, label="Medical registration number"
    )
    department = forms.ModelChoiceField(
        queryset=Department.objects.all(),
        required=False,
        label="Department",
        help_text="Select your primary department (optional)",
    )
    review_name = forms.CharField(label="Private contact name", max_length=200)
    review_email = forms.EmailField(label="Private contact email")
    consent = forms.BooleanField(
        label="I consent to review and publication of my professional listing."
    )
    website_check = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = Doctor
        fields = [
            "name",
            "name_bn",
            "degrees",
            "designation",
            "experience",
            "gender",
            "languages",
            "website",
            "specialty",
            "hospital",
            "division",
            "district",
            "location",
            "about",
            "consultation_types",
            "phone",
            "whatsapp",
            "min_fee",
            "max_fee",
            "photo",
            "chamber_name",
            "address",
            "opens",
            "closes",
            "chamber_fee",
            "chamber_phone",
            "days",
            "tags",
            "services",
            "requested_plan",
            "review_name",
            "review_email",
            "registration_id",
            "document",
            "consent",
        ]
    def clean(self):
        data = super().clean()
        if data.get("website_check"):
            raise ValidationError("Submission could not be accepted.")
        if data.get("opens") and data["opens"] == data.get("closes"):
            self.add_error("closes", "Closing time must differ from opening time.")
        if (
            data.get("min_fee") is not None
            and data.get("max_fee") is not None
            and data["max_fee"] < data["min_fee"]
        ):
            self.add_error("max_fee", "Maximum fee must cover the minimum fee.")
        district, location = data.get("district"), data.get("location")
        if (
            not location
            or location.district != district
            or (district and district.division != data.get("division"))
        ):
            self.add_error(
                "location", "Select a location within the chosen district and division."
            )
        return data

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and (
            photo.size > 3_000_000 or photo.image.format not in ("JPEG", "PNG", "WEBP")
        ):
            raise ValidationError("Choose a JPEG, PNG or WebP under 3 MB.")
        return photo

    def clean_document(self):
        file = self.cleaned_data.get("document")
        if file:
            signature = file.read(5)
            file.seek(0)
            if (
                signature != b"%PDF-"
                or not file.name.lower().endswith(".pdf")
                or file.size > 5_000_000
            ):
                raise ValidationError("Choose a PDF document under 5 MB.")
        return file

    @transaction.atomic
    def submit(self, owner):
        data = self.cleaned_data
        doctor = self.save(commit=False)
        doctor.owner = owner
        doctor.requested_plan = data.get("requested_plan") or "basic"
        name = unicodedata.normalize("NFC", doctor.name_bn or doctor.name)
        parts = [
            "".join(c for c in word if unicodedata.category(c)[0] in "LMN")
            for word in name.split()
        ]
        doctor.slug = "-".join(filter(None, parts))[:190] + "-" + uuid4().hex[:8]
        doctor.save()
        save_primary_chamber(
            doctor, name=data["chamber_name"], address=data["address"],
            phone=data["chamber_phone"], fee=data["chamber_fee"], days=data["days"],
            opens=data["opens"], closes=data["closes"],
        )
        return doctor
