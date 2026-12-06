import json

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from directory.forms import DAYS
from directory.models import Doctor, Hospital

register = template.Library()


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
    return [item for item in str(value).split(sep) if item.strip()]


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
