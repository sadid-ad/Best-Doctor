import re
from functools import reduce
from operator import or_

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from .models import Department, Disease, Doctor, Hospital, Specialty, Symptom, Upazila
from .search import search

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

SPECIALIST_ALIASES = {
    "neurologist": "neurology", "স্নায়ুরোগ বিশেষজ্ঞ": "neurology",
    "brain and nerve problem": "neurology", "brain problem": "neurology", "nerve problem": "neurology",
    "স্নায়ু সমস্যা": "neurology", "মস্তিষ্কের সমস্যা": "neurology",
    "general physician": "general-medicine", "মেডিসিন বিশেষজ্ঞ": "general-medicine",
    "medicine specialist": "general-medicine",
    "cardiologist": "cardiology", "হৃদরোগ বিশেষজ্ঞ": "cardiology",
    "heart problem": "cardiology", "হৃদরোগ": "cardiology", "বুকে ব্যথা": "cardiology",
    "dermatologist": "dermatology", "চর্মরোগ বিশেষজ্ঞ": "dermatology",
    "skin problem": "dermatology", "চর্মরোগ": "dermatology", "ত্বকের সমস্যা": "dermatology",
    "pulmonologist": "pulmonology", "respiratory specialist": "pulmonology",
    "বক্ষব্যাধি বিশেষজ্ঞ": "pulmonology",
    "ent specialist": "ent", "নাক কান গলা বিশেষজ্ঞ": "ent",
    "sore throat": "ent", "throat pain": "ent", "ear pain": "ent",
    "গলা ব্যথা": "ent", "কান ব্যথা": "ent", "নাক কান গলা": "ent",
    "eye specialist": "ophthalmology", "ophthalmologist": "ophthalmology", "চক্ষু বিশেষজ্ঞ": "ophthalmology",
    "eye pain": "ophthalmology", "চোখ ব্যথা": "ophthalmology", "চোখের সমস্যা": "ophthalmology",
    "dentist": "dentistry", "দন্ত চিকিৎসক": "dentistry",
    "tooth pain": "dentistry", "দাঁত ব্যথা": "dentistry", "দাঁতের সমস্যা": "dentistry",
    "orthopedic specialist": "orthopedics", "অর্থোপেডিক বিশেষজ্ঞ": "orthopedics",
    "bone pain": "orthopedics", "হাড় ব্যথা": "orthopedics", "হাড়ের সমস্যা": "orthopedics",
    "gastroenterologist": "gastroenterology", "গ্যাস্ট্রোএন্টারোলজিস্ট": "gastroenterology",
    "stomach problem": "gastroenterology", "পেটের সমস্যা": "gastroenterology", "গ্যাস্ট্রিক": "gastroenterology",
    "nephrologist": "nephrology", "কিডনি বিশেষজ্ঞ": "nephrology",
    "kidney problem": "nephrology", "কিডনি সমস্যা": "nephrology",
    "pediatrician": "pediatrics", "শিশু বিশেষজ্ঞ": "pediatrics",
    "child health problem": "pediatrics", "শিশু স্বাস্থ্য": "pediatrics", "শিশুর সমস্যা": "pediatrics",
}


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
    diseases = matches(Disease, term).distinct()
    tokens = _tokens(term) if term else []
    alias_slugs = {SPECIALIST_ALIASES[token.casefold()] for token in tokens if token.casefold() in SPECIALIST_ALIASES}
    spec_direct = (
        Specialty.objects.filter(
            Q(slug__in=alias_slugs) | reduce(or_, [
                Q(name__icontains=t) | Q(name_bn__icontains=t)
                | Q(department__name__icontains=t) | Q(department__name_bn__icontains=t)
                for t in tokens
            ])
        )
        if tokens
        else Specialty.objects.none()
    )
    specialties = Specialty.objects.filter(
        Q(disease__in=diseases) | Q(disease__symptoms__in=symptoms)
        | Q(symptom__in=symptoms) | Q(pk__in=spec_direct)
    ).distinct()
    return symptoms, diseases, specialties


def conditions(request):
    term = request.GET.get("q", "").strip()[:150]
    symptoms, diseases, specialties = recommendations(term)
    doctors = search(request.GET, mapped=specialties) if term else Doctor.objects.none()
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
            "suggested_departments": Department.objects.filter(specialties__in=specialties).distinct(),
            "symptoms": symptoms,
            "diseases": diseases,
            "urgent": urgent,
            "page": Paginator(doctors, 12).get_page(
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
    bangla_query = any("\u0980" <= char <= "\u09ff" for char in q)
    names = Q(name__icontains=q) | Q(name_bn__icontains=q)
    rows = (
        (Doctor.public().filter(names), "doctor"), (matches(Symptom, q), "symptom"),
        (matches(Disease, q), "disease"), (Specialty.objects.filter(names), "specialty"),
        (Department.objects.filter(names), "department"), (Hospital.objects.filter(names), "hospital"),
        (Upazila.objects.filter(names), "location"),
    )
    for queryset, kind in rows:
        for item in queryset[:3]:
            label = (item.name_bn or item.name) if bangla_query else item.name
            key = label.casefold()
            if key not in seen:
                seen.add(key)
                suggestions.append({"label": label, "kind": kind})
    return JsonResponse({"suggestions": suggestions[:12]})
