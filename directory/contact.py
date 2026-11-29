import re
from urllib.parse import urlencode
from django.core.exceptions import ValidationError


def phone_digits(value):
    raw = re.sub(r"[\s().-]", "", value or "")
    if re.fullmatch(r"01[3-9][0-9]{8}", raw):
        raw = "88" + raw
    if raw.startswith("00"):
        raw = raw[2:]
    raw = raw.removeprefix("+")
    if not re.fullmatch(r"[1-9][0-9]{7,14}", raw):
        raise ValidationError("Enter a valid international number, or a Bangladesh mobile number.")
    return raw


def whatsapp_link(profile, rights):
    if profile.whatsapp_access == "disabled" or (profile.whatsapp_access == "premium" and "direct_contact" not in rights):
        return ""
    try:
        digits = phone_digits(profile.whatsapp)
    except ValidationError:
        return ""
    return "https://wa.me/" + digits + "?" + urlencode({"text": f"Hello, I would like to enquire about an appointment with {profile}."})
