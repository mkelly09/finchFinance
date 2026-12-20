from django.shortcuts import redirect
from django.conf import settings
from django.utils.cache import add_never_cache_headers

EXEMPT_URLS = [
    settings.LOGIN_URL,
    '/accounts/login/',
    '/accounts/logout/',
    '/accounts/password_reset/',
    '/accounts/password_reset/done/',
    '/accounts/reset/',
    '/webauthn/auth/begin/',
    '/webauthn/auth/complete/',
]


class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated:
            path = request.path_info
            exempt = any(path.startswith(url) for url in EXEMPT_URLS)
            if not exempt:
                response = redirect(f"{settings.LOGIN_URL}?next={request.path}")
                # Stop Cloudflare caching the login redirect for receipt URLs.
                add_never_cache_headers(response)
                return response
        return self.get_response(request)
