from datetime import date
from io import BytesIO
import re
from uuid import uuid4

from PIL import Image, ImageOps
from django import forms
from django.core.files.base import ContentFile
from django.utils import timezone

from .contact import phone_digits
from .forms import DAYS
from .models import Department, District, Division, Doctor, Hospital, Specialty, Upazila


STEPS = {
    "personal": ("Personal information", "ব্যক্তিগত তথ্য"),
    "professional": ("Professional information", "পেশাগত তথ্য"),
    "address": ("Address information", "ঠিকানা"),
    "practice": ("Hospitals, clinics and chambers", "হাসপাতাল, ক্লিনিক ও চেম্বার"),
    "documents": ("Documents", "নথিপত্র"),
}

LABELS = {
    "name": ("Full name", "পুরো নাম"),
    "portrait": ("Profile photo", "প্রোফাইল ছবি"),
    "email": ("Email", "ইমেইল"),
    "phone": ("Phone number", "ফোন নম্বর"),
    "birth_date": ("Date of birth", "জন্মতারিখ"),
    "gender": ("Gender", "লিঙ্গ"),
    "registration_id": ("Doctor registration number (if different from BMDC)", "ডাক্তার নিবন্ধন নম্বর (বিএমডিসি থেকে আলাদা হলে)"),
    "bmdc": ("BMDC registration number (if applicable)", "বিএমডিসি নিবন্ধন নম্বর (প্রযোজ্য হলে)"),
    "degrees": ("Medical degree", "মেডিকেল ডিগ্রি"),
    "qualifications": ("Qualifications", "যোগ্যতা"),
    "specialty": ("Specialization", "বিশেষজ্ঞতা"),
    "department": ("Department", "বিভাগ"),
    "experience": ("Years of experience", "অভিজ্ঞতার বছর"),
    "about": ("Professional biography", "পেশাগত জীবনী"),
    "present_address": ("Present address", "বর্তমান ঠিকানা"),
    "permanent_address": ("Permanent address", "স্থায়ী ঠিকানা"),
    "division": ("Division", "বিভাগ"),
    "district": ("District", "জেলা"),
    "city": ("City / Upazila", "শহর / উপজেলা"),
    "postal_code": ("Postal code", "পোস্টাল কোড"),
    "fee": ("Consultation fee (BDT)", "পরামর্শ ফি (টাকা)"),
    "days": ("Available days", "উপলভ্য দিন"),
    "opens": ("Available from", "শুরুর সময়"),
    "closes": ("Available until", "শেষের সময়"),
    "languages": ("Languages", "ভাষা"),
    "hospital": ("Directory hospital / clinic (if listed)", "তালিকাভুক্ত হাসপাতাল / ক্লিনিক (যদি থাকে)"),
    "clinic": ("Hospital / clinic name", "হাসপাতাল / ক্লিনিকের নাম"),
    "clinic_address": ("Hospital / clinic address", "হাসপাতাল / ক্লিনিকের ঠিকানা"),
    "chamber_name": ("Chamber name", "চেম্বারের নাম"),
    "chamber_address": ("Chamber address", "চেম্বারের ঠিকানা"),
    "chamber_district": ("Chamber district", "চেম্বারের জেলা"),
    "chamber_city": ("Chamber city / Upazila", "চেম্বারের শহর / উপজেলা"),
    "clinic_phone": ("Public chamber contact phone", "চেম্বারের প্রকাশ্য যোগাযোগ নম্বর"),
    "certificate": ("Doctor certificate (PDF)", "ডাক্তার সনদ (পিডিএফ)"),
    "registration_certificate": ("Registration certificate (PDF)", "নিবন্ধন সনদ (পিডিএফ)"),
    "supporting_documents": ("Supporting documents (one combined PDF, optional)", "সহায়ক নথি (একটি পিডিএফ, ঐচ্ছিক)"),
    "consent": ("I consent to review and publication of my professional listing.", "আমি আমার পেশাগত প্রোফাইল পর্যালোচনা ও প্রকাশে সম্মতি দিচ্ছি।"),
}

UPLOAD_FIELDS = ("portrait", "certificate", "registration_certificate", "supporting_documents")


class ProfileStep(forms.Form):
    def __init__(self, *args, language, partial=False, existing_doctor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.language = language
        self.partial = partial
        self.existing_doctor = existing_doctor
        for name, field in self.fields.items():
            field.label = self.text(*LABELS[name])
            if partial and not field.disabled:
                field.required = False
            if isinstance(field, forms.ModelChoiceField):
                field.empty_label = self.text("Choose…", "বেছে নিন…")
                field.label_from_instance = self.model_label

    def text(self, en, bn):
        return bn if self.language == "bn" else en

    def model_label(self, obj):
        return (obj.name_bn or obj.name) if self.language == "bn" else obj.name

    def review_rows(self):
        for name, field in self.fields.items():
            value = self.cleaned_data.get(name)
            if isinstance(field, forms.FileField):
                value = self.text("Uploaded", "আপলোড করা হয়েছে") if value else ""
            elif isinstance(field, forms.ModelChoiceField) and value:
                value = self.model_label(value)
            elif isinstance(field, forms.MultipleChoiceField):
                labels = {str(key): label for key, label in field.choices}
                value = ", ".join(labels[str(item)] for item in (value or []))
            elif isinstance(field, forms.ChoiceField):
                value = dict(field.choices).get(value, value)
            elif isinstance(field, forms.BooleanField):
                value = self.text("Yes", "হ্যাঁ") if value else ""
            if value is not None and value != "":
                yield field.label, value, name if name in UPLOAD_FIELDS else None


class PersonalStep(ProfileStep):
    name = forms.CharField(max_length=200)
    portrait = forms.ImageField(widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
    email = forms.EmailField(disabled=True)
    phone = forms.CharField(disabled=True, max_length=32)
    birth_date = forms.DateField(input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date"}))
    gender = forms.ChoiceField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gender"].choices = [
            ("", self.text("Choose…", "বেছে নিন…")),
            ("Male", self.text("Male", "পুরুষ")), ("Female", self.text("Female", "নারী")),
            ("Other", self.text("Other", "অন্যান্য")),
        ]

    def clean_birth_date(self):
        value = self.cleaned_data["birth_date"]
        if value and not date(1900, 1, 1) <= value < timezone.localdate():
            raise forms.ValidationError(self.text("Enter a valid date of birth.", "সঠিক জন্মতারিখ লিখুন।"))
        return value

    def clean_portrait(self):
        upload = self.cleaned_data["portrait"]
        if not upload or "portrait" not in self.files:
            return upload
        image = upload.image
        if upload.size > 3_000_000 or image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 16_000_000:
            raise forms.ValidationError(self.text(
                "Choose a JPEG, PNG or WebP under 3 MB and 16 megapixels.",
                "৩ মেগাবাইট ও ১৬ মেগাপিক্সেলের মধ্যে জেপিইজি, পিএনজি বা ওয়েবপি ছবি দিন।",
            ))
        try:
            upload.seek(0)
            with Image.open(upload) as source:
                portrait = ImageOps.exif_transpose(source).convert("RGB")
                portrait.thumbnail((1400, 1400))
                buffer = BytesIO()
                portrait.save(buffer, format="JPEG", quality=90)
        except (OSError, ValueError):
            raise forms.ValidationError(self.text("The image could not be read.", "ছবিটি পড়া যায়নি।"))
        return ContentFile(buffer.getvalue(), name=f"{uuid4().hex}.jpg")


class ProfessionalStep(ProfileStep):
    registration_id = forms.CharField(max_length=100, required=False)
    bmdc = forms.CharField(max_length=100, required=False)
    degrees = forms.CharField(max_length=300)
    qualifications = forms.CharField(max_length=2000, widget=forms.Textarea)
    specialty = forms.ModelChoiceField(queryset=Specialty.objects.all())
    department = forms.ModelChoiceField(queryset=Department.objects.all())
    experience = forms.IntegerField(min_value=0, max_value=80)
    about = forms.CharField(max_length=5000, widget=forms.Textarea)

    def clean(self):
        data = super().clean()
        if not self.partial and not (data.get("registration_id") or data.get("bmdc")):
            self.add_error("registration_id", self.text(
                "Enter a doctor registration number or a BMDC number.",
                "ডাক্তার নিবন্ধন নম্বর অথবা বিএমডিসি নম্বর লিখুন।",
            ))
        doctors = Doctor.objects.exclude(pk=self.existing_doctor)
        for name in ("registration_id", "bmdc"):
            value = data.get(name)
            if value and len(value.upper()) > 100:
                self.add_error(name, self.text("Enter a shorter registration number.", "আরও ছোট নিবন্ধন নম্বর লিখুন।"))
                continue
            if value and (doctors.filter(registration_id__iexact=value).exists()
                          or doctors.filter(profile_completion__bmdc_number__iexact=value).exists()):
                self.add_error(name, self.text("This registration number is already in use.", "এই নিবন্ধন নম্বরটি ইতিমধ্যে ব্যবহৃত হয়েছে।"))
        return data


class AddressStep(ProfileStep):
    present_address = forms.CharField(max_length=500, widget=forms.Textarea)
    permanent_address = forms.CharField(max_length=500, widget=forms.Textarea)
    division = forms.ModelChoiceField(queryset=Division.objects.all())
    district = forms.ModelChoiceField(queryset=District.objects.all())
    city = forms.ModelChoiceField(queryset=Upazila.objects.select_related("district"))
    postal_code = forms.RegexField(regex=r"^\d{4}$", max_length=4)

    def clean(self):
        data = super().clean()
        if data.get("division") and data.get("district") and data["district"].division_id != data["division"].pk:
            self.add_error("district", self.text("Choose a district in the selected division.", "নির্বাচিত বিভাগের একটি জেলা বেছে নিন।"))
        if data.get("district") and data.get("city") and data["city"].district_id != data["district"].pk:
            self.add_error("city", self.text("Choose a city in the selected district.", "নির্বাচিত জেলার একটি শহর বা উপজেলা বেছে নিন।"))
        return data


class PracticeStep(ProfileStep):
    hospital = forms.ModelChoiceField(queryset=Hospital.objects.all(), required=False)
    clinic = forms.CharField(max_length=200)
    clinic_address = forms.CharField(max_length=500, widget=forms.Textarea)
    chamber_district = forms.ModelChoiceField(queryset=District.objects.all())
    chamber_city = forms.ModelChoiceField(queryset=Upazila.objects.select_related("district"))
    chamber_name = forms.CharField(max_length=200)
    chamber_address = forms.CharField(max_length=500, widget=forms.Textarea)
    clinic_phone = forms.CharField(max_length=32, widget=forms.TextInput(attrs={"type": "tel"}))
    fee = forms.IntegerField(min_value=0, max_value=1_000_000)
    days = forms.TypedMultipleChoiceField(coerce=int, widget=forms.CheckboxSelectMultiple)
    opens = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    closes = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    languages = forms.CharField(max_length=200)

    def __init__(self, *args, primary=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not primary:
            del self.fields["languages"]
        bangla = ("সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার", "রবিবার")
        self.fields["days"].choices = list(enumerate(bangla if self.language == "bn" else DAYS))

    def clean(self):
        data = super().clean()
        if data.get("chamber_district") and data.get("chamber_city") and data["chamber_city"].district_id != data["chamber_district"].pk:
            self.add_error("chamber_city", self.text("Choose a city in the chamber district.", "চেম্বারের নির্বাচিত জেলার একটি শহর বা উপজেলা বেছে নিন।"))
        if data.get("opens") and data["opens"] == data.get("closes"):
            self.add_error("closes", self.text("Choose a different closing time.", "অন্য একটি শেষের সময় বেছে নিন।"))
        return data

    def clean_clinic_phone(self):
        value = self.cleaned_data["clinic_phone"]
        if not value:
            return ""
        try:
            return "+" + phone_digits(value)
        except forms.ValidationError:
            raise forms.ValidationError(self.text(
                "Enter a valid clinic telephone number.", "ক্লিনিকের সঠিক ফোন নম্বর লিখুন।",
            ))

    def clean_days(self):
        return sorted(set(self.cleaned_data["days"]))


class DocumentStep(ProfileStep):
    certificate = forms.FileField(widget=forms.FileInput(attrs={"accept": ".pdf,application/pdf"}))
    registration_certificate = forms.FileField(widget=forms.FileInput(attrs={"accept": ".pdf,application/pdf"}))
    supporting_documents = forms.FileField(required=False, widget=forms.FileInput(attrs={"accept": ".pdf,application/pdf"}))

    def clean(self):
        data = super().clean()
        for name in UPLOAD_FIELDS[1:]:
            upload = self.files.get(name)
            if not upload or name not in data:
                continue
            if upload.size <= 5_000_000:
                content = upload.read()
                upload.seek(0)
                if (re.match(rb"%PDF-(?:1\.[0-7]|2\.0)[\r\n]", content)
                        and content.rstrip().endswith((b"\n%%EOF", b"\r%%EOF"))
                        and upload.name.lower().endswith(".pdf")):
                    data[name] = ContentFile(content, name=f"{uuid4().hex}.pdf")
                    continue
            self.add_error(name, self.text("Upload a valid PDF under 5 MB.", "৫ মেগাবাইটের মধ্যে একটি বৈধ পিডিএফ দিন।"))
        return data


class ReviewStep(ProfileStep):
    consent = forms.BooleanField()


STEP_FORMS = dict(zip(STEPS, (PersonalStep, ProfessionalStep, AddressStep, PracticeStep, DocumentStep)))
