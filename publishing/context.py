from .i18n import TRANSLATIONS, get_lang
from .models import NavigationLink, Setting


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
        "lang": lang,
        "ui": TRANSLATIONS[lang],
        "active_membership": active_membership,
        "patient_rights": patient_rights,
        "patient_tier": patient_tier,
    }
