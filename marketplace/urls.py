from django.urls import path

from . import views

app_name = "marketplace"

urlpatterns = [
    path("", views.home, name="home"),
    path("services/", views.services, name="services"),
    path("providers/<int:pk>/", views.provider_detail, name="provider_detail"),
    path("how-it-works/", views.how_it_works, name="how_it_works"),
    path("emergency/", views.emergency, name="emergency"),
    path("become-a-provider/", views.become_provider, name="become_provider"),
]
