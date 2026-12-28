from django.urls import path

from . import views

app_name = "bookings"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("bookings/", views.my_bookings, name="my_bookings"),
    path("bookings/<int:pk>/", views.booking_detail, name="booking_detail"),
    path("bookings/<int:pk>/accept-price/", views.accept_counter, name="accept_counter"),
    path("bookings/<int:pk>/reject-price/", views.reject_counter, name="reject_counter"),
    path("bookings/<int:pk>/cancel/", views.cancel_booking, name="cancel_booking"),
    path("bookings/<int:pk>/confirm-completion/", views.confirm_completion, name="confirm_completion"),
    path("bookings/<int:pk>/pay-fee/", views.pay_fee, name="pay_fee"),
    path("bookings/<int:pk>/pay-provider/", views.pay_service, name="pay_service"),
    path("bookings/<int:pk>/review/", views.review_form, name="review_form"),
    path("book/<int:provider_id>/", views.booking_create, name="booking_create"),
    path("sos/", views.sos_create, name="sos_create"),
    path("payments/", views.payment_history, name="payment_history"),
    path("payments/<int:payment_id>/receipt/", views.receipt, name="receipt"),
    path("payments/bkash/callback/", views.bkash_callback, name="bkash_callback"),
    path("reviews/", views.my_reviews, name="reviews"),
    path("messages/", views.inbox, name="inbox"),
    path("messages/<int:provider_id>/", views.conversation, name="conversation"),
]
