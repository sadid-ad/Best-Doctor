from functools import reduce
from operator import or_

from django.db import connection
from django.db.models import Avg, Count, Exists, F, OuterRef, Q
from django.utils import timezone
from .models import Doctor, Schedule


def search(params):
    qs = (
        Doctor.public()
        .annotate(
            score=Avg("reviews__rating", filter=Q(reviews__approved=True)),
            review_count=Count("reviews", filter=Q(reviews__approved=True), distinct=True),
        )
        .prefetch_related("chambers__schedules", "chambers__hospital", "chambers__location")
    )
    term = params.get("q", "").strip()
    fields = (
        "name",
        "name_bn",
        "specialty__name",
        "specialty__name_bn",
        "additional_specialties__name",
        "additional_specialties__name_bn",
        "tags",
        "services",
        "degrees",
        "designation",
        "hospital__name",
        "hospital__name_bn",
        "location__name",
        "location__name_bn",
        "location__district__name",
        "location__district__name_bn",
        "location__district__division__name",
        "location__district__division__name_bn",
        "chambers__name",
        "chambers__address",
    )
    if term:
        from .conditions import recommendations
        _, _, mapped = recommendations(term[:150])
        qs = qs.filter(reduce(or_, [Q(**{f + "__icontains": term}) for f in fields]) | Q(specialty__in=mapped) | Q(additional_specialties__in=mapped))
    for key, field in {
        "specialty": "specialty_id",
        "department": "department_id",
        "division": "location__district__division_id",
        "district": "location__district_id",
        "upazila": "location_id",
        "min_fee": "min_fee__gte",
        "max_fee": "min_fee__lte",
        "experience": "experience__gte",
    }.items():
        value = params.get(key)
        if value:
            if not value.isascii() or not value.isdigit() or len(value) > 9:
                return qs.none()
            condition = Q(**{field: int(value)})
            if key == "specialty":
                condition |= Q(additional_specialties__pk=int(value))
            qs = qs.filter(condition)
    if params.get("hospital"):
        value = params["hospital"]
        if not value.isascii() or not value.isdigit() or len(value) > 9:
            return qs.none()
        qs = qs.filter(Q(hospital_id=value) | Q(chambers__hospital_id=value))
    for field in ("gender", "designation"):
        if params.get(field):
            qs = qs.filter(**{field + "__iexact": params[field]})
    if params.get("verified"):
        qs = qs.filter(verified=True)
    qs = qs.distinct().order_by(
        *{
            "name": ["name"],
            "experience": [F("experience").desc(nulls_last=True)],
            "fee": ["min_fee"],
            "rating": [F("score").desc(nulls_last=True)],
        }.get(params.get("order"), ["-featured", F("score").desc(nulls_last=True), "name"]),
        "pk"
    )
    if params.get("availability"):
        now = timezone.localtime()
        day, clock = now.weekday(), now.time()
        today = Q(weekday=day, opens__lte=clock)
        normal = Q(opens__lt=F("closes"), closes__gt=clock) & today
        overnight = Q(opens__gt=F("closes")) & (
            today | Q(weekday=(day - 1) % 7, closes__gt=clock)
        )
        qs = qs.filter(
            Exists(
                Schedule.objects.filter(
                    normal | overnight, chamber__active=True, chamber__doctor_id=OuterRef("pk")
                ).exclude(chamber__closures__date=now.date()).exclude(chamber__doctor__leave_dates__date=now.date())
            )
        )
    if params.get("consultation"):
        kind = params["consultation"]
        if connection.features.supports_json_field_contains:
            qs = qs.filter(consultation_types__contains=[kind])
        else:
            qs = qs.filter(
                pk__in=[
                    pk
                    for pk, types in qs.values_list("pk", "consultation_types")
                    if kind in types
                ]
            )
    return qs
