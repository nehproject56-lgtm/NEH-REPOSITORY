from django.apps import AppConfig


class ProvidersConfig(AppConfig):
    """Pages for service providers. The models are shared: see marketplace/models.py and bookings/models.py."""

    name = "providers"
