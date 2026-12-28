from django.contrib import admin, messages

from . import workflow
from .models import Booking, Message, Payment, PriceNegotiation, Review


class NegotiationInline(admin.TabularInline):
    model = PriceNegotiation
    extra = 0


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    fields = ["payment_type", "method", "amount", "transaction_id", "status", "is_simulated", "provider_released"]


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ["reference", "customer", "provider", "category", "status", "payment_status", "is_sos", "created_at"]
    list_filter = ["status", "payment_status", "is_sos", "category"]
    search_fields = ["reference", "customer__email", "provider__display_name"]
    inlines = [NegotiationInline, PaymentInline]
    readonly_fields = ["reference", "created_at", "updated_at"]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ["receipt_number", "booking", "payment_type", "method", "amount", "transaction_id",
                    "status", "is_simulated", "provider_released", "created_at"]
    list_filter = ["payment_type", "method", "status", "is_simulated", "provider_released"]
    search_fields = ["transaction_id", "booking__reference"]
    actions = ["verify_payments", "release_earnings"]

    @admin.action(description="Verify selected bKash service payments")
    def verify_payments(self, request, queryset):
        n = sum(workflow.admin_verify_payment(p) for p in queryset)
        self.message_user(request, f"{n} payment(s) verified.", messages.SUCCESS)

    @admin.action(description="Release provider earnings (verified + completed)")
    def release_earnings(self, request, queryset):
        n = sum(workflow.admin_release_earnings(p) for p in queryset.filter(payment_type=Payment.TYPE_SERVICE))
        self.message_user(request, f"Released earnings for {n} payment(s).", messages.SUCCESS)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ["provider", "customer", "rating", "created_at"]
    list_filter = ["rating"]


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ["customer", "provider", "sender", "created_at", "is_read"]
