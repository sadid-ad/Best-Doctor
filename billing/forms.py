from django import forms
from .models import Plan


class ReconciliationForm(forms.Form):
    decision = forms.ChoiceField(
        choices=[("process", "Grant requested term"), ("decline", "Decline request")]
    )
    reference = forms.CharField(
        max_length=120, required=False, label="Merchant transaction reference"
    )
    amount = forms.DecimalField(
        min_value=0, decimal_places=2, required=False, label="Settled amount in the request currency"
    )
    verified = forms.BooleanField(
        required=False, label="I checked the settled payment in the merchant records."
    )


class PlanRequestForm(forms.Form):
    plan = forms.ModelChoiceField(queryset=Plan.objects.all())
    months = forms.IntegerField(
        min_value=1, max_value=36, initial=1, label="Billing duration (months)"
    )
