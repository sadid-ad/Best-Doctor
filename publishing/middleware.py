from django.utils import translation

from .i18n import get_lang


class LanguagePreferenceMiddleware:
    """Activate the visitor's explicit language preference for this request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        language = get_lang(request)
        with translation.override(language):
            response = self.get_response(request)
            response.headers["Content-Language"] = language
            return response
