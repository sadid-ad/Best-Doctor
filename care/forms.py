from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from directory.forms import phone_validator
from .models import Appointment, Review


class BookingForm(forms.ModelForm):
    phone = forms.CharField(validators=[phone_validator])
    start = forms.DateTimeField(
        label="Date and time (Bangladesh)",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "step": "1800"}),
    )
    consultation = forms.ChoiceField()
    email = forms.EmailField(required=False)

    class Meta:
        model = Appointment
        fields = [
            "chamber",
            "consultation",
            "visit",
            "start",
            "name",
            "phone",
            "email",
            "age",
            "gender",
            "message",
        ]

    def __init__(self, *args, doctor, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["chamber"].queryset = doctor.chambers.filter(active=True)
        self.fields["consultation"].choices = [
            (x, x) for x in doctor.consultation_types
        ]

    def clean(self):
        data = super().clean()
        start, chamber = data.get("start"), data.get("chamber")
        if start and chamber:
            from .services import validate_slot
            validate_slot(chamber, start)
        return data


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ["rating", "communication", "professionalism", "waiting_time", "visit_cost", "availability", "body"]
