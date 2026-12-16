from django.conf import settings
from django.conf.urls.static import static
from django.templatetags.static import static as static_url
from django.contrib import admin
from django.contrib.sitemaps import Sitemap
from django.contrib.sitemaps.views import sitemap
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from accounts import views as accounts
from accounts.onboarding import doctor_onboarding, join_doctor
from care import views as care
from directory import views as directory
from directory.chambers import chambers, leave
from directory.private import document, profile_upload
from directory.profile_completion import complete_profile, review_profile, my_profile, manage_profile
from directory.models import Doctor, Specialty, Hospital
from publishing import views as publishing
from publishing.models import Article
from . import dashboard
from . import doctor_admin, payment_admin
from .api import router
from .operations import operations
from billing.views import doctor_checkout, review_request
from billing.woocommerce import order_webhook
from care.availability import slots
from care import inbox
from care.doctor_whatsapp import webhook as whatsapp_webhook
from care.booking import book
from care.payments import checkout as appointment_checkout, payment_updates
from directory.claims import claim, decide
from billing.catalog import cart, catalog, checkout
from django.views.generic import RedirectView
from billing.views import manage as manage_subscription


class Pages(Sitemap):
    def items(self):
        return [
            "/",
            "/doctors/",
            "/about/",
            "/plans/",
            "/diseases/",
            "/specialties/",
            "/hospitals/",
            "/doctor-registration/",
            "/contact/",
            "/blog/",
            "/services/",
            "/faq/",
            *[d.get_absolute_url() for d in Doctor.public()],
            *[
                f"/specialties/{s}/"
                for s in Specialty.objects.values_list("slug", flat=True)
            ],
            *[
                f"/hospitals/{s}/"
                for s in Hospital.objects.values_list("slug", flat=True)
            ],
            *[f"/{a.kind}/{a.slug}/" for a in Article.objects.filter(published=True)],
        ]

    def location(self, item):
        return item


from config.reports import reports
from directory.conditions import conditions, suggest
from django.contrib.auth import views as auth_views
from django.views.generic import TemplateView
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from billing import patients

def handler500(request):
    # Avoid database-backed context processors when handling a server failure.
    lang = "en" if request.COOKIES.get("bd_lang") == "en" else "bn"
    return HttpResponse(render_to_string("500.html", {"lang": lang}), status=500)


urlpatterns = [
    path("favicon.ico", RedirectView.as_view(url=static_url("images/favicon.svg"))),
    path("diseases/", conditions, name="disease-search"),
    path("language/<str:code>/", publishing.set_language, name="set-language"),
    path("api/v1/search/suggest/", suggest, name="search-suggest"),
    path("accounts/login/admin/", accounts.AdminLoginView.as_view(), name="admin-login"),
    path("accounts/login/doctor/", accounts.DoctorLoginView.as_view(), name="doctor-login"),
    path("api/v1/auth/token/", ObtainAuthToken.as_view(throttle_classes=[AnonRateThrottle, UserRateThrottle])),
    path("about/", TemplateView.as_view(template_name="about.html")),
    path("developers/", TemplateView.as_view(template_name="developers.html"), name="developers"),
    path("patient-support/", patients.support),
    path("plans/", patients.plans, name="patient-plans"),
    path("payments/initiate/", patients.initiate_gateway, name="gateway-initiate"),
    path("payments/callback/<str:provider>/", patients.gateway_callback, name="gateway-callback"),
    path("operations/reports/", reports),
    path("operations/patient-payments/<int:pk>/", patients.payment_review),
    path("operations/billing-requests/<int:pk>/", review_request),
    path("chambers/<int:pk>/slots/", slots),
    path("dashboard/photo-review/<int:pk>/", dashboard.photo_review),
    path("হাসপাতাল/", RedirectView.as_view(url="/hospitals/", permanent=True)),
    path("home/", RedirectView.as_view(url="/", permanent=True)),
    path("your-doctor/", RedirectView.as_view(url="/specialties/", permanent=True)),
    path("appointments/", care.appointment_directory),
    path("my-account/", RedirectView.as_view(pattern_name="dashboard")),
    path("shop/", catalog),
    path("cart/", cart, name="cart"),
    path("checkout/", checkout),
    path(
        "insurances-accepted/",
        publishing.content,
        {"kind": "pages", "slug": "insurances-accepted"},
    ),
    path(
        "general-pediatrics/",
        publishing.content,
        {"kind": "pages", "slug": "general-pediatrics"},
    ),
    path("doctor/<str:slug>/claim/", claim),
    path("dashboard/claims/<int:pk>/<slug:decision>/", decide),
    path("notifications/", inbox.inbox, name="notification-inbox"),
    path("webhooks/whatsapp/", whatsapp_webhook, name="doctor-whatsapp-webhook"),
    path("notifications/read/", inbox.mark_read, name="notification-read-all"),
    path("notifications/<int:pk>/read/", inbox.mark_read, name="notification-read"),
    path("notifications/preferences/", inbox.preferences, name="notification-preferences"),
    path("operations/notifications/", inbox.admin_inbox, name="notification-admin"),
    path("operations/notifications/<int:pk>/read/", inbox.admin_read, name="notification-admin-read"),
    path("operations/notifications/preferences/<int:pk>/", inbox.admin_preferences, name="notification-admin-preferences"),
    path("operations/notifications/templates/", inbox.templates, name="notification-templates"),
    path("operations/", operations),
    path("operations/doctors/", doctor_admin.doctors, name="admin-doctors"),
    path("operations/doctors/registrations/", doctor_admin.doctor_registrations, name="admin-doctor-registrations"),
    path("operations/doctors/<int:pk>/", doctor_admin.doctor_detail, name="admin-doctor-detail"),
    path("operations/doctors/<int:pk>/edit/", doctor_admin.edit_doctor, name="admin-doctor-edit"),
    path("operations/doctors/<int:pk>/plan/", doctor_admin.change_doctor_plan, name="admin-doctor-plan"),
    path("operations/doctor-accounts/<int:pk>/", doctor_admin.doctor_account, name="admin-doctor-account"),
    path("operations/doctor-accounts/<int:pk>/<slug:action>/", doctor_admin.doctor_account_action, name="admin-doctor-account-action"),
    path("operations/payments/", payment_admin.payments, name="admin-payments"),
    path("operations/payments/patients/", payment_admin.patient_payments, name="admin-patient-payments"),
    path("operations/payments/doctors/", payment_admin.doctor_payments_list, name="admin-doctor-payments"),
    path("operations/payments/settings/", payment_admin.payment_settings, name="admin-payment-settings"),
    path("operations/patient-payments/<int:pk>/<slug:decision>/", payment_admin.verify_patient_payment, name="admin-patient-payment-verify"),
    path("operations/doctor-payments/<int:pk>/<slug:decision>/", payment_admin.verify_doctor_payment, name="admin-doctor-payment-verify"),
    path("operations/activity/", payment_admin.activity, name="admin-activity"),
    path("operations/<slug:resource>/", operations, name="ops-list"),
    path("operations/appointments/<int:pk>/", operations, {"resource": "appointments"}, name="admin-appointment-detail"),
    path("operations/<slug:resource>/new/", operations, {"new": True}),
    path("operations/<slug:resource>/<int:pk>/", operations),
    path("dashboard/subscription/", manage_subscription),
    path("", directory.home, name="home"),
    path("doctors/", directory.home, name="doctors"),
    path("doctor-registration/", directory.apply, name="apply"),
    path("doctor/<str:slug>/", directory.detail, name="doctor"),
    path("doctor/<str:slug>/book/", book, name="book-appointment"),
    path("doctor/<str:slug>/review/", care.review),
    path("doctor/<str:slug>/favorite/", care.favorite),
    path("reviews/<int:pk>/report/", care.report),
    path("appointments/payment-status/", payment_updates, name="appointment-payment-updates"),
    path("appointments/<int:pk>/payment/", appointment_checkout, name="appointment-checkout"),
    path("appointments/<int:pk>/session/", care.consultation_session, name="consultation-session"),
    path("appointments/<int:pk>/<str:state>/", care.transition),
    path("locations/options/", directory.locations),
    path("contact/", publishing.contact, name="contact"),
    path("newsletter/", publishing.newsletter),
    path(
        "newsletter/<str:token>/",
        publishing.subscription_action,
        name="newsletter-action",
    ),
    path("accounts/login/", accounts.RoleLoginView.as_view(), name="login"),
    path("accounts/signup/", accounts.signup),
    path("accounts/register/", RedirectView.as_view(pattern_name="patient-signup"), name="register"),
    path("accounts/register/patient/", accounts.patient_signup, name="patient-signup"),
    path("accounts/register/doctor/", accounts.doctor_signup, name="doctor-signup"),
    path("accounts/join/doctor/", join_doctor, name="doctor-join"),
    path("dashboard/onboarding/", doctor_onboarding, name="doctor-onboarding"),
    path("dashboard/my-profile/", my_profile, name="doctor-my-profile"),
    path("dashboard/complete-profile/", complete_profile, name="doctor-profile-completion"),
    path("dashboard/complete-profile/<slug:step>/", complete_profile, name="doctor-profile-step"),
    path("dashboard/profile-review/<int:pk>/", review_profile, name="doctor-profile-review"),
    path("dashboard/profile-upload/<int:pk>/<slug:field>/", profile_upload, name="doctor-profile-upload"),
    path("dashboard/doctor-checkout/", doctor_checkout, name="doctor-checkout"),
    path("payments/woocommerce/webhook/", order_webhook, name="woocommerce-webhook"),
    path("accounts/password-reset/", auth_views.PasswordResetView.as_view(), name="password-reset"),
    path("accounts/profile/", accounts.profile),
    path("accounts/phone/verify/", accounts.phone_verify, name="phone-verify"),
    path("accounts/activate/<int:pk>/<str:token>/", accounts.activate, name="activate"),
    path("accounts/resend/", accounts.resend_activation, name="resend-activation"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("admin/", admin.site.urls),
    path("dashboard/", dashboard.dashboard, name="dashboard"),
    path("dashboard/create-admin/", accounts.create_admin, name="create-admin"),
    path("dashboard/doctors/add/", dashboard.add_doctor, name="admin-add-doctor"),
    path("dashboard/doctors/<int:pk>/delete/", dashboard.delete_doctor, name="admin-delete-doctor"),
    path("dashboard/profile/", manage_profile, name="doctor-edit-profile"),
    path("dashboard/leave/", leave, name="leave"),
    path("dashboard/chambers/", chambers, name="chambers"),
    path("dashboard/chambers/<int:pk>/", chambers, name="edit-chamber"),
    path("dashboard/moderate/<int:pk>/<str:action>/", dashboard.moderate, name="admin-doctor-moderate"),
    path("dashboard/document/<int:pk>/", document, name="document"),
    path("api/v1/", include(router.urls)),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    path(
        "robots.txt",
        lambda r: HttpResponse(
            "User-agent: *\nDisallow: /admin/\nDisallow: /dashboard/\nSitemap: "
            + settings.PUBLIC_ORIGIN
            + "/sitemap.xml\n",
            content_type="text/plain",
        ),
    ),
    path("sitemap.xml", sitemap, {"sitemaps": {"pages": Pages}}),
]
for kind in ("specialties", "hospitals", "blog", "services", "faq", "pages"):
    view = (
        directory.browse if kind in ("specialties", "hospitals") else publishing.content
    )
    urlpatterns += [
        path(kind + "/", view, {"kind": kind}, name="hospitals" if kind == "hospitals" else None),
        path(kind + "/<str:slug>/", view, {"kind": kind}),
    ]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
