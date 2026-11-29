from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.forms import inlineformset_factory
from django.shortcuts import get_object_or_404, render, redirect
from .models import Chamber, Closure, Doctor, DoctorLeave, Schedule
from .forms import DAYS


class ChamberForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        area, location = data.get('area'), data.get('location')
        if area and location and area.upazila_id != location.pk:
            self.add_error('area', 'Select an area in the chosen upazila.')
        return data

    class Meta:
        model = Chamber
        fields = ["name", "hospital", "address", "location", "area", "phone", "map_url", "fee", "instructions", "active", "whatsapp", "whatsapp_access"]


class ScheduleForm(forms.ModelForm):
    weekday = forms.TypedChoiceField(choices=enumerate(DAYS), coerce=int)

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
        Doctor.objects.select_for_update(), owner=request.user, status="approved"
    )
    chamber = (
        get_object_or_404(Chamber, doctor=doctor, pk=pk)
        if pk
        else Chamber(doctor=doctor)
    )
    form = ChamberForm(request.POST or None, instance=chamber)
    schedules = inlineformset_factory(
        Chamber, Schedule, form=ScheduleForm, extra=1, can_delete=True
    )(request.POST or None, instance=chamber)
    closures = inlineformset_factory(
        Chamber,
        Closure,
        fields=["date"],
        extra=1,
        can_delete=True,
        widgets={"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")},
    )(request.POST or None, instance=chamber)
    if form.is_valid() and schedules.is_valid() and closures.is_valid():
        form.save()
        schedules.save()
        closures.save()
        return redirect("chambers")
    return render(
        request,
        "directory/chambers.html",
        {"form": form, "schedules": schedules, "closures": closures, "doctor": doctor},
    )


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
