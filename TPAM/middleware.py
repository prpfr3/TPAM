from django.conf import settings
from django.shortcuts import redirect
from django.urls import NoReverseMatch, Resolver404, resolve, reverse


class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):

        print("MIDDLEWARE PATH:", request.path, flush=True)
        print("MIDDLEWARE USER:", request.user, flush=True)

        if not request.user.is_authenticated:
            try:
                # Include the namespace for the login route
                login_url = reverse("users:login")
            except NoReverseMatch:
                login_url = settings.LOGIN_URL

            try:
                view_name = resolve(request.path).view_name
            except Resolver404:
                view_name = None

            # Storymaps and the Southern Railways map are public.
            if (
                not request.path.startswith(login_url)
                and not request.path.startswith(settings.STATIC_URL)
                and not request.path.startswith("/storymaps/")
                and not request.path.startswith("/api/")
                and view_name != "locations:southern_railways_area_map"
            ):
                return redirect(f"{login_url}?next={request.path}")
        return self.get_response(request)
