from decimal import Decimal, InvalidOperation
from functools import reduce
from operator import or_

from django.db import connection
from django.db.models import Avg, Count, Exists, F, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from billing.models import Subscription
from care.models import Review
from .models import Chamber, Doctor, Schedule, Specialty


def text_match(fields, term):
    return reduce(or_, (Q(**{f"{field}__icontains": term}) for field in fields))


def listing_cards(doctors):
    now = timezone.localtime()
    day, clock = now.weekday(), now.time()
    today = Q(weekday=day, opens__lte=clock)
    normal = today & Q(opens__lt=F("closes"), closes__gt=clock)
    overnight = Q(opens__gt=F("closes")) & (today | Q(weekday=(day - 1) % 7, closes__gt=clock))
    chambers = Chamber.objects.filter(active=True, doctor_id=OuterRef("pk"))
    open_schedules = Schedule.objects.filter(
        normal | overnight, chamber__active=True, chamber__doctor_id=OuterRef("pk")
    ).exclude(chamber__closures__date=now.date()).exclude(chamber__doctor__leave_dates__date=now.date())
    rating = Review.objects.filter(doctor_id=OuterRef("pk"), approved=True).order_by().values("doctor_id")
    return doctors.annotate(
        score=Subquery(rating.annotate(value=Avg("rating")).values("value")),
        review_count=Coalesce(Subquery(rating.annotate(value=Count("pk")).values("value")), 0),
        fee=Coalesce("min_fee", Subquery(chambers.filter(fee__isnull=False).order_by("fee").values("fee")[:1])),
        open_now=Exists(open_schedules),
        has_schedule=Exists(chambers.filter(schedules__isnull=False)),
        has_bookable_chamber=Exists(chambers.filter(
            Q(fee__isnull=False) | Q(doctor__min_fee__isnull=False), schedules__isnull=False,
        )),
        paid_featured=Exists(Subscription.active().filter(doctor_id=OuterRef("pk"), plan__code="pro")),
    ).prefetch_related(Prefetch(
        "chambers", queryset=Chamber.objects.filter(active=True).select_related("hospital").order_by("pk"),
        to_attr="listing_chambers",
    ))


def search(params, mapped=None, *, doctor_name=""):
    qs = listing_cards(Doctor.public())
    chambers = Chamber.objects.filter(doctor_id=OuterRef("pk"), active=True)
    term = " ".join(params.get("q", "").split())[:150]
    name_fields = ("name", "name_bn")
    if term:
        if mapped is None:
            from .conditions import recommendations
            _, _, mapped = recommendations(term)
        doctor_fields = (
            *name_fields, "specialty__name", "specialty__name_bn", "department__name",
            "department__name_bn", "specialty__department__name", "specialty__department__name_bn",
            "tags", "services", "degrees", "designation", "hospital__name", "hospital__name_bn",
            "hospital__location__name", "hospital__location__name_bn",
            "hospital__location__district__name", "hospital__location__district__name_bn",
            "hospital__location__district__division__name", "hospital__location__district__division__name_bn",
            "location__name", "location__name_bn", "location__district__name",
            "location__district__name_bn", "location__district__division__name",
            "location__district__division__name_bn",
        )
        chamber_fields = (
            "name", "clinic_name", "address", "hospital__name", "hospital__name_bn", "location__name",
            "hospital__location__name", "hospital__location__name_bn",
            "hospital__location__district__name", "hospital__location__district__name_bn",
            "hospital__location__district__division__name", "hospital__location__district__division__name_bn",
            "location__name_bn", "location__district__name", "location__district__name_bn",
            "location__district__division__name", "location__district__division__name_bn",
            "area__name", "area__name_bn",
        )
        extra = Specialty.objects.filter(additional_doctors=OuterRef("pk"))
        extra_term = extra.filter(text_match((*name_fields, "department__name", "department__name_bn"), term))
        related = Q(specialty__in=mapped) | Exists(extra.filter(pk__in=mapped))
        name_match = text_match(name_fields, term)
        qs = qs.alias(name_match=name_match).filter(
            text_match(doctor_fields, term) | Exists(chambers.filter(text_match(chamber_fields, term)))
            | Exists(extra_term) | related
        )
    name = " ".join(doctor_name.split())[:150]
    if name:
        qs = qs.filter(text_match(name_fields, name))

    filters = {
        "specialty": ("specialty_id", ""),
        "department": ("department_id", ""),
        "division": ("location__district__division_id", "location__district__division_id"),
        "district": ("location__district_id", "location__district_id"),
        "upazila": ("location_id", "location_id"),
        "hospital": ("hospital_id", "hospital_id"),
        "min_fee": ("fee__gte", ""),
        "max_fee": ("fee__lte", ""),
        "experience": ("experience__gte", ""),
    }
    for key, (field, chamber_field) in filters.items():
        value = params.get(key, "")
        if not value:
            continue
        if not value.isdecimal() or len(value) > 9:
            return qs.none()
        number = int(value)
        match = Q(**{field: number})
        if chamber_field:
            chamber_match = Q(**{chamber_field: number})
            if key in ("division", "district", "upazila"):
                hospital_match = Q(**{f"hospital__{field}": number})
                match |= hospital_match
                chamber_match |= hospital_match
            match |= Exists(chambers.filter(chamber_match))
        if key == "specialty":
            match |= Q(pk__in=Doctor.additional_specialties.through.objects.filter(specialty_id=number).values("doctor_id"))
        elif key == "department":
            match |= Q(specialty__department_id=number) | Exists(
                Specialty.objects.filter(additional_doctors=OuterRef("pk"), department_id=number)
            )
        qs = qs.filter(match)
    for field in ("gender", "designation"):
        if params.get(field):
            qs = qs.filter(**{f"{field}__iexact": params[field]})
    if params.get("verified"):
        qs = qs.filter(verified=True)
    if params.get("availability"):
        qs = qs.filter(open_now=True)
    if params.get("min_rating"):
        try:
            rating = Decimal(params["min_rating"][:10])
        except InvalidOperation:
            return qs.none()
        if not rating.is_finite() or not 0 <= rating <= 5:
            return qs.none()
        if rating:
            qs = qs.filter(score__gte=rating)
    if params.get("consultation"):
        kind = params["consultation"]
        if connection.features.supports_json_field_contains:
            qs = qs.filter(consultation_types__contains=[kind])
        else:
            qs = qs.filter(pk__in=[pk for pk, types in qs.values_list("pk", "consultation_types") if kind in types])
    default_order = (["-name_match"] if term else []) + ["-paid_featured", "-featured", F("score").desc(nulls_last=True), "name"]
    ordering = {
        "name": ["name"],
        "experience": [F("experience").desc(nulls_last=True)],
        "fee": [F("fee").asc(nulls_last=True)],
        "rating": [F("score").desc(nulls_last=True)],
    }
    return qs.order_by(*ordering.get(params.get("order"), default_order), "pk")
