from django.urls import path

from . import views

app_name = "providers"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("", views.dashboard, name="dashboard"),
    path("availability/", views.set_availability, name="set_availability"),
    # Profile and verification documents
    path("profile/", views.profile, name="profile"),
    path("profile/edit/", views.profile_edit, name="profile_edit"),
    path("profile/password/", views.change_password, name="change_password"),
    path("documents/", views.documents, name="documents"),
    path("documents/<int:pk>/file/", views.document_file, name="document_file"),
    path("documents/<int:pk>/replace/", views.document_replace, name="document_replace"),
    path("documents/<int:pk>/delete/", views.document_delete, name="document_delete"),
    # Services
    path("services/", views.services, name="services"),
    path("services/add/", views.service_add, name="service_add"),
    path("services/<int:pk>/edit/", views.service_edit, name="service_edit"),
    path("services/<int:pk>/delete/", views.service_delete, name="service_delete"),
    # Bookings and jobs
    path("bookings/", views.bookings, name="bookings"),
    path("bookings/<int:pk>/", views.booking_detail, name="booking_detail"),
    path("bookings/<int:pk>/<str:action_name>/", views.booking_action, name="booking_action"),
    # Messages and earnings
    path("messages/", views.inbox, name="inbox"),
    path("messages/<int:customer_id>/", views.conversation, name="conversation"),
    path("earnings/", views.earnings, name="earnings"),
]
