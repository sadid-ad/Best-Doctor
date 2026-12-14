from datetime import datetime, timedelta
import hashlib
import hmac
import secrets

from django import forms
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import override
from django.views.decorators.cache import never_cache

from billing.patients import features
from directory.contact import phone_digits
from directory.models import Doctor
from publishing.i18n import get_lang
from .availability import available_calendar
from .forms import BookingForm
from .services import reserve


SALT = "appointment-quote"
BOOKING_LABELS = {
    "name": ("Patient name", "রোগীর নাম"),
    "email": ("Email", "ইমেইল"),
    "phone": ("Phone number", "ফোন নম্বর"),
    "age": ("Age", "বয়স"),
    "gender": ("Gender", "লিঙ্গ"),
    "message": ("Problem description", "সমস্যার সংক্ষিপ্ত বিবরণ"),
    "consultation": ("Consultation", "পরামর্শের ধরন"),
    "visit": ("Visit type", "সাক্ষাতের ধরন"),
}
CHOICES_BN = {
    "In-Clinic Visit": "সরাসরি সাক্ষাৎ", "In clinic": "সরাসরি সাক্ষাৎ",
    "Telehealth": "দূরবর্তী পরামর্শ", "Online Video": "ভিডিও পরামর্শ",
    "New patient": "নতুন রোগী", "Follow up": "ফলোআপ", "Report show": "রিপোর্ট দেখানো",
}
ERRORS_BN = {
    "Choose a future half-hour slot.": "ভবিষ্যতের একটি আধা ঘণ্টার সময় বেছে নিন।",
    "The full appointment must fit inside an open chamber session.": "চেম্বারের সময়সূচির মধ্যে একটি সময় বেছে নিন।",
    "The doctor is already booked during this time.": "এই সময়ে ডাক্তারের আরেকটি অ্যাপয়েন্টমেন্ট রয়েছে।",
    "This time has already been reserved.": "এই সময়টি ইতিমধ্যে সংরক্ষিত হয়েছে।",
    "This doctor is no longer available.": "এই ডাক্তার এখন বুকিংয়ের জন্য উপলভ্য নন।",
    "This chamber is no longer available.": "এই চেম্বার এখন উপলভ্য নয়।",
    "This chamber has no published consultation fee.": "এই চেম্বারের পরামর্শ ফি দেওয়া হয়নি।",
    "The consultation fee changed. Review the updated price before booking.": "পরামর্শ ফি বদলেছে। বুকিংয়ের আগে নতুন ফি দেখুন।",
    "Review the appointment again before continuing.": "এগিয়ে যাওয়ার আগে অ্যাপয়েন্টমেন্টের বিবরণ আবার দেখুন।",
}


class PatientBookingForm(BookingForm):
    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.language = language
        for key in ("chamber", "start", "email", "message"):
            self.fields[key].widget = forms.HiddenInput()
            self.fields[key].required = False
        self.fields["age"].required = self.fields["gender"].required = True
        self.fields["phone"].validators = []
        for key, labels in BOOKING_LABELS.items():
            field = self.fields[key]
            field.label = labels[language == "bn"]
            if language == "bn" and isinstance(field, forms.ChoiceField):
                field.choices = [(value, CHOICES_BN.get(value, label)) for value, label in field.choices]

    def clean_phone(self):
        try:
            return "+" + phone_digits(self.cleaned_data["phone"])
        except ValidationError:
            raise ValidationError("সঠিক ফোন নম্বর লিখুন।" if self.language == "bn" else "Enter a valid phone number.")

    def clean_message(self):
        value = self.cleaned_data["message"]
        if len(value) > 2000:
            raise ValidationError("২০০০ অক্ষরের মধ্যে সমস্যার বিবরণ লিখুন।" if self.language == "bn" else "Use at most 2,000 characters for the problem description.")
        return value

    def clean(self):
        try:
            return super().clean()
        except ValidationError as error:
            if self.language == "bn":
                raise ValidationError([ERRORS_BN.get(message, message) for message in error.messages])
            raise


def quote_data(data, user):
    return {
        "user": user.pk if user and user.is_authenticated else None,
        "chamber": data["chamber"].pk,
        "start": data["start"].isoformat(),
        "fee": data["chamber"].consultation_fee,
        "patient": {key: data.get(key, "") for key in (
            "name", "phone", "email", "age", "gender", "consultation", "visit",
        )},
    }


@never_cache
def book(request, slug):
    doctor = get_object_or_404(Doctor.public(), slug=slug)
    guest = not request.user.is_authenticated
    if (not guest and request.user.role != "patient"):
        raise PermissionDenied
    language = get_lang(request)
    with override(language):
        if request.method == "POST":
            legacy = not request.POST.get("action")
            if guest and legacy:
                raise PermissionDenied
            if legacy and "booking" not in features(request.user):
                raise PermissionDenied
            form = (BookingForm(request.POST, doctor=doctor) if legacy
                    else PatientBookingForm(request.POST, doctor=doctor, language=language))
            if form.is_valid():
                data = form.cleaned_data
                quote = quote_data(data, request.user)
                if quote["fee"] is None:
                    form.add_error(None, ERRORS_BN["This chamber has no published consultation fee."] if language == "bn" else "This chamber has no published consultation fee.")
                elif request.POST.get("action") == "review":
                    return render(request, "care/book.html", {
                        "doctor": doctor, "step": 5, "form": form, "summary": data, "fee": quote["fee"],
                        "quote": signing.dumps(quote, salt=SALT),
                    })
                else:
                    try:
                        guest_key = secrets.token_urlsafe(32) if guest else ""
                        if not legacy:
                            received = signing.loads(request.POST.get("quote", ""), salt=SALT, max_age=900)
                            if received != quote:
                                raise signing.BadSignature
                            if received.get("user") != quote["user"]:
                                raise signing.BadSignature
                        booking = reserve(request.user if not guest else None, data,
                                          expected_fee=quote["fee"], require_plan=legacy,
                                          guest_access_key=guest_key)
                    except signing.BadSignature:
                        message = "Review the appointment again before continuing."
                        form.add_error(None, ERRORS_BN[message] if language == "bn" else message)
                    except ValidationError as error:
                        form.add_error(None, [ERRORS_BN.get(m, m) if language == "bn" else m for m in error.messages])
                    else:
                        url = reverse("appointment-checkout", args=[booking.pk],
                                      query={"key": guest_key} if guest else None)
                        return redirect(url)
            return render(request, "care/book.html", {"doctor": doctor, "step": 4, "form": form})

        chambers = list(doctor.chambers.filter(active=True, schedules__isnull=False).select_related(
            "doctor", "location__district", "hospital__location__district",
        ).prefetch_related("schedules", "closures", "doctor__leave_dates").distinct())
        chambers = [chamber for chamber in chambers if chamber.consultation_fee is not None]
        selected = next((chamber for chamber in chambers if str(chamber.pk) == request.GET.get("chamber")), None)
        calendar = available_calendar(selected, timezone.localdate(), 30) if selected and selected.consultation_fee is not None else {}
        day = next((date for date in calendar if date.isoformat() == request.GET.get("date")), None)
        slots = calendar.get(day, [])
        time = request.GET.get("time")
        form = None
        selection = None
        fee_changed = False
        query = {}
        if selected:
            query["chamber"] = selected.pk
        if day:
            query["date"] = day.isoformat()
        if time in slots:
            start = datetime.fromisoformat(f"{day}T{time}")
            selection = {"chamber": selected.pk, "start": start.isoformat(), "fee": selected.consultation_fee}
            query["time"] = time
            if request.GET.get("selection"):
                try:
                    previous = signing.loads(
                        request.GET["selection"], salt=SELECTION_SALT, max_age=86400,
                    )
                except signing.BadSignature:
                    pass
                else:
                    fee_changed = (
                        previous["chamber"] == selection["chamber"]
                        and previous["start"] == selection["start"]
                        and previous["fee"] != selection["fee"]
                    )
        if selection:
            form = PatientBookingForm(
                doctor=doctor, language=language, initial={
                    "chamber": selected.pk, "start": start,
                    "name": request.user.get_full_name() if not guest else "",
                    "email": request.user.email if not guest else "",
                    "phone": request.user.phone if not guest else "",
                    "consultation": next(iter(doctor.consultation_types), ""), "visit": "New patient",
                },
            )
        return render(request, "care/book.html", {
            "doctor": doctor, "chambers": chambers, "selected": selected, "calendar": calendar,
            "day": day, "slots": slots, "form": form, "step": 4 if selection else 3 if day else 2 if selected else 1,
            "today": timezone.localdate().isoformat(),
            "max_date": (timezone.localdate() + timedelta(days=30)).isoformat(),
            "calendar_slots": {d.isoformat(): times for d, times in calendar.items()},
            "calendar_days": [
                {
                    "iso": d.isoformat(),
                    "weekday": d.strftime("%a"),
                    "day_num": d.strftime("%d"),
                    "month": d.strftime("%b"),
                    "count": len(times),
                    "slots": times,
                }
                for d, times in calendar.items() if times
            ],
            "selection_start": start if selection else None,
            "fee": selection["fee"] if selection else None,
            "fee_changed": fee_changed,
            "slot_unavailable": bool(time and not selection),
        })
