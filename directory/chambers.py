from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.forms import inlineformset_factory
from django.shortcuts import get_object_or_404, render, redirect
from django.utils.translation import override
from billing.models import Plan, Subscription
from publishing.i18n import get_lang
from publishing.templatetags.appointment_copy import appointment_label
from .contact import phone_digits
from .models import Chamber, Closure, District, Doctor, DoctorLeave, Schedule
from .forms import DAYS


def chamber_limit(doctor):
    term = Subscription.active().filter(doctor=doctor).select_related("plan").order_by("-starts", "-pk").first()
    if term:
        return term.plan.chamber_limit
    plan = Plan.objects.filter(code="basic").first()
    return plan.chamber_limit if plan else 1


def validate_capacity(doctor, chamber, active):
    if not active or (chamber.pk and Chamber.objects.filter(pk=chamber.pk, active=True).exists()):
        return
    limit = chamber_limit(doctor)
    if limit is not None and doctor.chambers.filter(active=True).count() >= limit:
        raise ValidationError("Your plan’s active chamber limit has been reached.")


class ChamberForm(forms.ModelForm):
    district = forms.ModelChoiceField(queryset=District.objects.all(), required=False)

    def __init__(self, *args, language="en", **kwargs):
        super().__init__(*args, **kwargs)
        self.language = language
        location = self.instance.effective_location
        if location:
            if not self.initial.get("location"):
                self.initial["location"] = location.pk
            self.initial["district"] = location.district_id
        self.fields["phone"].initial = self.instance.doctor.phone
        labels = {"hospital": "Directory hospital", "clinic_name": "Hospital or clinic name",
                  "name": "Chamber name", "address": "Full address", "location": "City / Upazila",
                  "fee": "Consultation fee (BDT)", "map_url": "Map link"}
        for key, field in self.fields.items():
            field.label = appointment_label(labels.get(key, str(field.label)), language)
            if isinstance(field, forms.ModelChoiceField):
                field.label_from_instance = lambda item: (item.name_bn or item.name) if language == "bn" else item.name

    def clean(self):
        data = super().clean()
        area, location = data.get('area'), data.get('location')
        lang = self.language
        if area and location and area.upazila_id != location.pk:
            self.add_error("area", appointment_label("Select an area in the chosen city.", lang))
        if data.get("district") and location and data["district"].pk != location.district_id:
            self.add_error("location", appointment_label("Choose a city in the selected district.", lang))
        if data.get("active"):
            if not data.get("hospital") and not data.get("clinic_name"):
                self.add_error("clinic_name", appointment_label("Enter a hospital or clinic name.", lang))
            if not location:
                self.add_error("location", appointment_label("Choose the chamber city.", lang))
            try:
                data["phone"] = "+" + phone_digits(data.get("phone", ""))
            except ValidationError:
                self.add_error("phone", appointment_label("Enter a valid phone number.", lang))
        return data

    class Meta:
        model = Chamber
        fields = ["name", "hospital", "clinic_name", "address", "district", "location", "area", "phone", "map_url", "fee", "instructions", "active", "whatsapp", "whatsapp_access"]


class ScheduleForm(forms.ModelForm):
    weekday = forms.TypedChoiceField(choices=enumerate(DAYS), coerce=int)

    def __init__(self, *args, language="en", **kwargs):
        super().__init__(*args, **kwargs)
        if language == "bn":
            self.fields["weekday"].choices = list(enumerate(("সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার", "রবিবার")))
        for key, label in (("weekday", "Day"), ("opens", "Opens"), ("closes", "Closes")):
            self.fields[key].label = appointment_label(label, language)

    class Meta:
        model = Schedule
        fields = ["weekday", "opens", "closes"]
        widgets = {
            key: forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
            for key in ("opens", "closes")
        }


@login_required
@transaction.atomic
def chambers(request, pk=None):
    doctor = get_object_or_404(
        Doctor.objects.select_for_update(), owner=request.user, status="approved", active=True
    )
    chamber = (
        get_object_or_404(Chamber, doctor=doctor, pk=pk)
        if pk
        else Chamber(doctor=doctor)
    )
    lang = get_lang(request)
    form = ChamberForm(request.POST or None, instance=chamber, language=lang)
    schedules = inlineformset_factory(
        Chamber, Schedule, form=ScheduleForm, extra=1, can_delete=True
    )(request.POST or None, instance=chamber, form_kwargs={"language": lang})
    closures = inlineformset_factory(
        Chamber,
        Closure,
        fields=["date"],
        extra=1,
        can_delete=True,
        widgets={"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")},
        labels={"date": appointment_label("Date", lang)},
    )(request.POST or None, instance=chamber)
    with override(lang):
        if form.is_valid() and schedules.is_valid() and closures.is_valid():
            if form.cleaned_data["active"] and not any(
                row.get("weekday") is not None and not row.get("DELETE") for row in schedules.cleaned_data
            ):
                form.add_error(None, appointment_label("Add at least one visiting time for an active chamber.", lang))
            else:
                form.save()
                schedules.save()
                closures.save()
                return redirect("chambers")
        return render(request, "directory/chambers.html", {
            "form": form, "schedules": schedules, "closures": closures, "doctor": doctor,
            "active_count": doctor.chambers.filter(active=True).count(), "limit": chamber_limit(doctor),
        })


@login_required
def leave(request):
    doctor = get_object_or_404(Doctor, owner=request.user, status="approved", active=True)
    formset = inlineformset_factory(Doctor, DoctorLeave, fields=["date"], extra=1, can_delete=True,
        widgets={"date": forms.DateInput(attrs={"type":"date"}, format="%Y-%m-%d")})(request.POST or None, instance=doctor)
    if formset.is_valid():
        with transaction.atomic():
            Doctor.objects.select_for_update().get(pk=doctor.pk)
            formset.save()
        return redirect("chambers")
    return render(request, "form.html", {"form":formset, "heading":"Doctor leave dates across all chambers"})
