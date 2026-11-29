import re
from functools import reduce
from operator import or_

from django.core.paginator import Paginator
from django.db.models import Avg, Count, F, Q
from django.http import JsonResponse
from django.shortcuts import render
from .models import Disease, Doctor, Specialty, Symptom

URGENT_TERMS = (
    "chest pain",
    "difficulty breathing",
    "shortness of breath",
    "heart attack",
    "stroke",
    "unconscious",
    "severe bleeding",
    "বুকব্যথা",
    "শ্বাসকষ্ট",
)


def _tokens(term):
    parts = [p.strip() for p in re.split(r"[,;/]+|\band\b|\bএবং\b|\bও\b", term, flags=re.IGNORECASE) if p.strip()]
    if term and term not in parts:
        parts.insert(0, term)
    return parts[:8]


def matches(model, term):
    if not term:
        return model.objects.none()
    tokens = _tokens(term)
    query = reduce(
        or_,
        [Q(name__icontains=t) | Q(name_bn__icontains=t) | Q(synonyms__icontains=t) for t in tokens],
    )
    return model.objects.filter(query)


def recommendations(term):
    symptoms = matches(Symptom, term).distinct()
    diseases = (
        Disease.objects.filter(Q(pk__in=matches(Disease, term)) | Q(symptoms__in=symptoms))
        .distinct()
    )
    tokens = _tokens(term) if term else []
    spec_direct = (
        Specialty.objects.filter(
            reduce(or_, [Q(name__icontains=t) | Q(name_bn__icontains=t) for t in tokens])
        )
        if tokens
        else Specialty.objects.none()
    )
    specialties = Specialty.objects.filter(
        Q(disease__in=diseases) | Q(symptom__in=symptoms) | Q(pk__in=spec_direct)
    ).distinct()
    return symptoms, diseases, specialties


def conditions(request):
    term = request.GET.get("q", "").strip()[:150]
    symptoms, diseases, specialties = recommendations(term)
    doctors = (
        Doctor.public()
        .filter(Q(specialty__in=specialties) | Q(additional_specialties__in=specialties))
        .annotate(
            score=Avg("reviews__rating", filter=Q(reviews__approved=True)),
            review_count=Count("reviews", filter=Q(reviews__approved=True), distinct=True),
        )
        .distinct()
    )
    order_map = {
        "name": ["name"],
        "experience": [F("experience").desc(nulls_last=True)],
        "fee": ["min_fee"],
        "rating": [F("score").desc(nulls_last=True)],
    }
    doctors = doctors.order_by(*order_map.get(request.GET.get("order"), ["-featured", F("score").desc(nulls_last=True), "name"]), "pk")
    lower = term.lower()
    urgent = (
        symptoms.filter(urgent=True).exists()
        or diseases.filter(urgent=True).exists()
        or any(u in lower for u in URGENT_TERMS)
    )
    return render(
        request,
        "directory/conditions.html",
        {
            "term": term,
            "specialties": specialties,
            "symptoms": symptoms,
            "diseases": diseases,
            "urgent": urgent,
            "page": Paginator(doctors.prefetch_related("chambers__schedules"), 12).get_page(
                request.GET.get("page")
            ),
        },
    )


def suggest(request):
    q = request.GET.get("q", "").strip()[:80]
    if len(q) < 2:
        return JsonResponse({"suggestions": []})
    suggestions = []
    seen = set()
    for model, kind in ((Symptom, "symptom"), (Disease, "disease"), (Specialty, "specialty")):
        for item in model.objects.filter(Q(name__icontains=q) | Q(name_bn__icontains=q))[:5]:
            label = item.name or item.name_bn
            if label.lower() not in seen:
                seen.add(label.lower())
                suggestions.append({"label": label, "kind": kind})
    for doc in Doctor.public().filter(Q(name__icontains=q) | Q(name_bn__icontains=q))[:4]:
        label = doc.name or doc.name_bn
        if label.lower() not in seen:
            seen.add(label.lower())
            suggestions.append({"label": label, "kind": "doctor"})
    return JsonResponse({"suggestions": suggestions[:12]})
