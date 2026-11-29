from datetime import datetime, time, timedelta
from django import forms
from django.contrib.auth.decorators import permission_required
from django.db.models import Count, Sum
from django.shortcuts import render
from django.utils import timezone

from billing.models import PaymentTransaction
from care.models import Appointment


class PeriodForm(forms.Form):
    start = forms.DateField(widget=forms.DateInput(attrs={"type":"date"}))
    end = forms.DateField(widget=forms.DateInput(attrs={"type":"date"}))

    def clean(self):
        values = super().clean()
        if values.get("end") and values.get("start") and not values["start"] <= values["end"] < datetime.max.date():
            raise forms.ValidationError("Choose a valid inclusive reporting period.")
        return values


@permission_required(("billing.view_paymenttransaction","care.view_appointment"), raise_exception=True)
def reports(request):
    today = timezone.localdate()
    form = PeriodForm(request.GET or {"start":today.replace(day=1),"end":today})
    context = {"form":form}
    if form.is_valid():
        start = timezone.make_aware(datetime.combine(form.cleaned_data["start"], time.min))
        end = timezone.make_aware(datetime.combine(form.cleaned_data["end"] + timedelta(days=1),time.min))
        context["appointments"] = Appointment.objects.filter(start__gte=start, start__lt=end).values("status").annotate(total=Count("id")).order_by("status")
        context["transactions"] = PaymentTransaction.objects.filter(created__gte=start, created__lt=end,status__in=["settled","refunded"]).values("status").annotate(total=Count("id"), bdt=Sum("payment__amount")).order_by("status")
    return render(request,"reports.html",context)
