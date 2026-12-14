from urllib.parse import urlsplit

from .i18n import TRANSLATIONS, get_lang
from .models import NavigationLink, Setting

MENU_LABELS_BN = {
    "Home": "হোম", "Doctors": "ডাক্তার", "Hospitals": "হাসপাতাল",
    "Specialists": "বিশেষজ্ঞ", "Specialties": "বিশেষজ্ঞতা", "Diseases": "রোগ",
    "Services": "সেবা", "Contact": "যোগাযোগ", "Contact Us": "যোগাযোগ",
    "About": "পরিচিতি", "Blog": "ব্লগ", "FAQ": "সাধারণ জিজ্ঞাসা",
    "Plans": "প্ল্যান", "Patient Membership": "রোগীর সদস্যতা",
}


def public_menu_links(items, lang):
    blocked_paths = {
        "/accounts/login",
        "/accounts/login/patient",
        "/accounts/register/patient",
        "/accounts/signup",
    }
    blocked_labels = {
        "patient login", "patient sign in", "patient registration",
        "register as patient", "রোগী লগইন", "রোগী নিবন্ধন",
    }
    doctor_registration_paths = {
        "/doctor-registration",
        "/accounts/join/doctor",
        "/accounts/register/doctor",
        "/blog",
    }
    return [
        {
            "path": item.path,
            "label": MENU_LABELS_BN.get(item.label, item.label) if lang == "bn" else item.label,
        }
        for item in items
        if item.path.rstrip("/").casefold() not in blocked_paths
        and item.label.strip().casefold() not in blocked_labels
        and urlsplit(item.path).path.rstrip("/") not in doctor_registration_paths
    ]


def site(request):
    from billing.patients import active_subscription, features

    lang = get_lang(request)
    menus = {"header": [], "footer": []}
    for item in NavigationLink.objects.filter(active=True):
        menus[item.placement].append(item)
    user = getattr(request, "user", None)
    active_membership = active_subscription(user) if user and user.is_authenticated else None
    patient_rights = features(user) if user and user.is_authenticated else set()
    patient_tier = (
        "premium"
        if (user and user.is_authenticated and user.role == "patient" and active_membership)
        else "free"
    )
    return {
        "site_settings": dict(Setting.objects.values_list("key", "value")),
        "menus": menus,
        "header_menus": public_menu_links(
            [item for item in menus["header"] if item.path not in {"/", "/doctors/", "/hospitals/", "/specialties/", "/services/", "/blog/", "/contact/"}],
            lang,
        ),
        "footer_menus": public_menu_links(menus["footer"], lang),
        "lang": lang,
        "ui": TRANSLATIONS[lang],
        "active_membership": active_membership,
        "patient_rights": patient_rights,
        "patient_tier": patient_tier,
    }
