from datetime import date, datetime, time, timedelta

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone

from billing.patients import features
from .services import within_schedule, reserved_appointments, SLOT
from directory.models import Chamber, Doctor
from .models import Appointment


def slots(request, pk):
    chamber = get_object_or_404(
        Chamber.objects.prefetch_related("schedules", "closures", "doctor__leave_dates"),
        pk=pk, active=True,
        doctor__in=Doctor.public(),
    )
    if not (request.user.is_authenticated and request.user.pk == chamber.doctor.owner_id):
        if not features(request.user).intersection({"booking", "availability"}):
            return JsonResponse({"error": "A patient plan with calendar access is required."}, status=403)
    try:
        day = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        return JsonResponse({"error": "Choose a date."}, status=400)
    if day < timezone.localdate() or day >= date.max:
        return JsonResponse({"slots": []})
    return JsonResponse({"slots": available_calendar(chamber, day).get(day, [])})


def available_calendar(chamber, day, days=1):
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = start + timedelta(days=days)
    reserved = set(
        reserved_appointments().filter(chamber__doctor_id=chamber.doctor_id, start__gt=start-SLOT, start__lt=end)
        .values_list("start", flat=True)
    )
    result = {}
    now = timezone.now()
    while start < end:
        if start > now and not any(t-SLOT < start < t+SLOT for t in reserved) and within_schedule(chamber, start):
            result.setdefault(start.date(), []).append(start.strftime("%H:%M"))
        start += SLOT
    return result


def next_openings(doctor, chambers):
    now = timezone.localtime()
    start = now.replace(minute=now.minute-now.minute%30, second=0, microsecond=0) + SLOT
    end = start + timedelta(days=14)
    reserved = list(reserved_appointments().filter(chamber__doctor=doctor, start__gt=start-SLOT, start__lt=end).order_by("start").values_list("start", flat=True))
    candidates = {c.pk:c for c in chambers if c.schedules.all()}
    found = {}
    index = 0
    while candidates and start < end:
        while index < len(reserved) and reserved[index] <= start-SLOT:
            index += 1
        if index == len(reserved) or reserved[index] >= start+SLOT:
            for pk, chamber in list(candidates.items()):
                if within_schedule(chamber, start):
                    found[pk] = start
                    del candidates[pk]
        start += SLOT
    return found
