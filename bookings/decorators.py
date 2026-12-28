from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


def customer_required(view):
    """Logged-in customers only. Providers are sent to their own dashboard."""
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_customer:
            if request.user.is_provider:
                messages.info(request, "That page is for customers. This is your provider dashboard.")
                return redirect("providers:dashboard")
            messages.error(request, "Please use a customer account for this page.")
            return redirect("marketplace:home")
        return view(request, *args, **kwargs)
    return wrapper


def provider_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_provider or not hasattr(request.user, "provider_profile"):
            messages.error(request, "Provider account required.")
            return redirect("marketplace:home")
        return view(request, *args, **kwargs)
    return wrapper
