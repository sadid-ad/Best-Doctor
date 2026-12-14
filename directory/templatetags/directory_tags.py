import json

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from directory.forms import DAYS
from directory.models import Doctor, Hospital

register = template.Library()

HOSPITAL_TYPES_BN = {
    "Government Hospital": "সরকারি হাসপাতাল",
    "Private Hospital": "বেসরকারি হাসপাতাল",
    "Medical College Hospital": "মেডিকেল কলেজ হাসপাতাল",
    "Specialized Hospital": "বিশেষায়িত হাসপাতাল",
    "Diagnostic Center": "ডায়াগনস্টিক সেন্টার",
    "Clinic": "ক্লিনিক",
    "Community Hospital": "কমিউনিটি হাসপাতাল",
    "Eye Hospital": "চক্ষু হাসপাতাল",
    "Cardiac Hospital": "হৃদরোগ হাসপাতাল",
    "Cancer Hospital": "ক্যান্সার হাসপাতাল",
    "Dental Hospital": "দন্ত হাসপাতাল",
    "Other Specialized Center": "অন্যান্য বিশেষায়িত কেন্দ্র",
}


@register.filter
def hospital_type(value, lang):
    labels = {
        "government": "Government Hospital",
        "private": "Private Hospital",
        "medical_college": "Medical College Hospital",
        "specialized": "Specialized Hospital",
    }
    name = labels.get(value, value)
    return HOSPITAL_TYPES_BN.get(name, name) if lang == "bn" else name


@register.filter
def directory_name(item, lang):
    label = getattr(item, "name", str(item))
    if lang != "bn":
        return label
    return getattr(item, "name_bn", "") or label


@register.simple_tag(takes_context=True)
def selected_filter(context, name):
    return context["request"].GET.get(name, "")


@register.filter
def weekday(value):
    return DAYS[value] if isinstance(value, int) and 0 <= value < 7 else ""


@register.filter
def split(value, sep=","):
    if not value:
        return []
    return [part.strip() for part in str(value).split(sep) if part.strip()]


SPECIALTY_ICON_RULES = (
    (("cardio", "heart"), "bi-heart-pulse"),
    (("neuro", "brain", "nerve"), "bi-activity"),
    (("ophthalm", "eye"), "bi-eye"),
    (("ent", "ear", "nose", "throat"), "bi-ear"),
    (("dent", "oral", "tooth"), "bi-emoji-smile"),
    (("pediatr", "child"), "bi-person-hearts"),
    (("gyne", "obstet", "women"), "bi-gender-female"),
    (("orthoped", "bone", "spine"), "bi-universal-access"),
    (("dermat", "skin"), "bi-bandaid"),
    (("nephr", "kidney", "urol"), "bi-droplet-half"),
    (("gastro", "hepato", "stomach", "liver"), "bi-capsule"),
    (("pulmon", "chest", "respirat"), "bi-lungs"),
    (("surg", "breast"), "bi-scissors"),
    (("psych", "mental"), "bi-emoji-neutral"),
    (("endocrin", "diabet", "hormone"), "bi-thermometer-half"),
    (("oncol", "cancer"), "bi-shield-plus"),
    (("medicine", "general"), "bi-capsule-pill"),
)


@register.filter
def specialty_icon(item):
    text = f"{getattr(item, 'slug', '')} {getattr(item, 'name', str(item))}".lower()
    for keywords, icon in SPECIALTY_ICON_RULES:
        if any(kw in text for kw in keywords):
            return icon
    return "bi-heart-pulse"


@register.filter
def strip(value):
    return str(value).strip() if value is not None else ""


@register.simple_tag(takes_context=True)
def structured_data(context, obj):
    if isinstance(obj, Doctor):
        data = {
            "@type": "Physician",
            "name": str(obj),
            "medicalSpecialty": str(obj.specialty),
        }
    elif isinstance(obj, Hospital):
        data = {"@type": "Hospital", "name": str(obj), "address": obj.address}
    else:
        return ""
    data["@context"] = "https://schema.org"
    request = context["request"]
    data["url"] = request.build_absolute_uri(request.path)
    payload = (
        json.dumps(data, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return format_html(
        '<script type="application/ld+json">{}</script>', mark_safe(payload)
    )
