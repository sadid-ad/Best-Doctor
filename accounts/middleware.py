from django.core.cache import cache
from django.http import HttpResponse


class FormRateLimit:
    limits = {
        "/accounts/resend/": (8, 900),
        "/api/v1/auth/token/": (15, 300),
        "/plans/": (12, 900),
        "/patient-support/": (10, 900),
        "/accounts/login/": (15, 300),
        "/accounts/signup/": (8, 900),
        "/accounts/password_reset/": (8, 900),
        "/newsletter/": (10, 900),
        "/contact/": (10, 900),
        "/doctor-registration/": (8, 900),
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        limit = self.limits.get(request.path)
        if request.method == "POST" and limit:
            maximum, window = limit
            key = f"public-form:{request.path}:{request.META.get('REMOTE_ADDR', '')}"
            if cache.add(key, 1, window):
                attempts = 1
            else:
                try:
                    attempts = cache.incr(key)
                except ValueError:
                    cache.set(key, 1, window)
                    attempts = 1
            if attempts > maximum:
                return HttpResponse(
                    "Please try again later.",
                    status=429,
                    headers={"Retry-After": str(window)},
                )
        return self.get_response(request)
