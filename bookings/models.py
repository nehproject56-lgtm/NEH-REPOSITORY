import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from marketplace.models import ProviderProfile, ProviderService, ServiceCategory


class Booking(models.Model):
    # ---- booking status ----
    REQUESTED = "requested"
    COUNTERED = "countered"
    AWAITING_FEE = "awaiting_fee"
    CONFIRMED = "confirmed"
    IN_PROGRESS = "in_progress"
    PROVIDER_COMPLETED = "provider_completed"
    COMPLETED = "completed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (REQUESTED, "Waiting for provider"),
        (COUNTERED, "New price proposed"),
        (AWAITING_FEE, "Pay platform fee"),
        (CONFIRMED, "Confirmed"),
        (IN_PROGRESS, "In progress"),
        (PROVIDER_COMPLETED, "Confirm completion"),
        (COMPLETED, "Completed"),
        (REJECTED, "Rejected"),
        (CANCELLED, "Cancelled"),
    ]
    # Steps shown on the tracking bar
    TRACK_STEPS = [
        (REQUESTED, "Requested"),
        (AWAITING_FEE, "Price agreed"),
        (CONFIRMED, "Confirmed"),
        (IN_PROGRESS, "In progress"),
        (COMPLETED, "Completed"),
    ]
    # Groups used on the provider dashboard
    PROVIDER_PENDING = [REQUESTED, COUNTERED]
    PROVIDER_ACCEPTED = [AWAITING_FEE, CONFIRMED]
    PROVIDER_ACTIVE = [IN_PROGRESS, PROVIDER_COMPLETED]

    PENDING_STATUSES = [REQUESTED, COUNTERED, AWAITING_FEE]
    ACTIVE_STATUSES = [CONFIRMED, IN_PROGRESS, PROVIDER_COMPLETED]
    CANCELLABLE_STATUSES = [REQUESTED, COUNTERED, AWAITING_FEE]

    # ---- payment status ----
    PAY_UNPAID = "unpaid"
    PAY_FEE_PAID = "fee_paid"
    PAY_SERVICE_PENDING = "service_pending"
    PAY_PAID = "paid"
    PAYMENT_STATUS_CHOICES = [
        (PAY_UNPAID, "Unpaid"),
        (PAY_FEE_PAID, "Platform fee paid"),
        (PAY_SERVICE_PENDING, "Awaiting verification"),
        (PAY_PAID, "Paid"),
    ]

    METHOD_CASH = "cash"
    METHOD_BKASH = "bkash"
    METHOD_CHOICES = [(METHOD_CASH, "Cash on Delivery"), (METHOD_BKASH, "bKash through NEH")]

    PRIORITY_NORMAL = "normal"
    PRIORITY_HIGH = "high"
    PRIORITY_CHOICES = [(PRIORITY_NORMAL, "Normal"), (PRIORITY_HIGH, "High (SOS)")]

    reference = models.CharField(max_length=12, unique=True, editable=False)
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bookings")
    provider = models.ForeignKey(ProviderProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name="bookings")
    service = models.ForeignKey(ProviderService, on_delete=models.SET_NULL, null=True, blank=True, related_name="bookings")
    service_title = models.CharField(max_length=120, blank=True, editable=False,
                                     help_text="Copy of the service name, kept if the provider edits or deletes the service")
    category = models.ForeignKey(ServiceCategory, on_delete=models.PROTECT, related_name="bookings")

    service_location = models.CharField(max_length=255)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    preferred_date = models.DateField(null=True, blank=True)
    preferred_time = models.TimeField(null=True, blank=True)
    problem_description = models.TextField()
    offered_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    additional_instructions = models.TextField(blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)

    agreed_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    platform_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=REQUESTED)
    payment_status = models.CharField(max_length=30, choices=PAYMENT_STATUS_CHOICES, default=PAY_UNPAID)
    service_payment_method = models.CharField(max_length=10, choices=METHOD_CHOICES, blank=True)

    is_sos = models.BooleanField(default=False)
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default=PRIORITY_NORMAL)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    provider_completed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        # SOS (high priority) first, then newest
        ordering = ["-is_sos", "-created_at"]

    def __str__(self):
        return f"{self.reference} - {self.customer.full_name}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = "NEH-" + uuid.uuid4().hex[:6].upper()
        if self.service and not self.service_title:
            self.service_title = self.service.title
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("bookings:booking_detail", args=[self.pk])

    # ---- helpers used by templates ----
    @property
    def service_name(self):
        return self.service_title or self.category.name

    @property
    def current_price(self):
        """The latest price on the table (agreed, or the last offer)."""
        if self.agreed_price is not None:
            return self.agreed_price
        last = self.negotiations.first()
        return last.amount if last else self.offered_price

    @property
    def pending_counter(self):
        if self.status != self.COUNTERED:
            return None
        return self.negotiations.filter(proposed_by=PriceNegotiation.BY_PROVIDER).first()

    @property
    def can_cancel(self):
        return self.status in self.CANCELLABLE_STATUSES

    @property
    def can_pay_fee(self):
        return self.status == self.AWAITING_FEE

    @property
    def can_confirm_completion(self):
        return self.status == self.PROVIDER_COMPLETED

    @property
    def needs_service_payment(self):
        return self.status == self.COMPLETED and self.payment_status == self.PAY_FEE_PAID

    @property
    def can_review(self):
        return self.status == self.COMPLETED and not hasattr(self, "review")

    @property
    def status_color(self):
        return {
            self.REQUESTED: "warning", self.COUNTERED: "orange", self.AWAITING_FEE: "orange",
            self.CONFIRMED: "teal", self.IN_PROGRESS: "primary", self.PROVIDER_COMPLETED: "orange",
            self.COMPLETED: "success", self.REJECTED: "danger", self.CANCELLED: "secondary",
        }.get(self.status, "secondary")

    @property
    def payment_color(self):
        return {self.PAY_UNPAID: "secondary", self.PAY_FEE_PAID: "teal",
                self.PAY_SERVICE_PENDING: "warning", self.PAY_PAID: "success"}.get(self.payment_status, "secondary")

    def track_index(self):
        order = {self.REQUESTED: 0, self.COUNTERED: 0, self.AWAITING_FEE: 1, self.CONFIRMED: 2,
                 self.IN_PROGRESS: 3, self.PROVIDER_COMPLETED: 3, self.COMPLETED: 4}
        return order.get(self.status, -1)

    def track_steps(self):
        idx = self.track_index()
        return [{"label": label, "done": i < idx or (i == idx and self.status == self.COMPLETED),
                 "current": i == idx and self.status != self.COMPLETED}
                for i, (_, label) in enumerate(self.TRACK_STEPS)]


class PriceNegotiation(models.Model):
    """Every price offer made on a booking, so both sides can see the history."""

    BY_CUSTOMER = "customer"
    BY_PROVIDER = "provider"
    BY_CHOICES = [(BY_CUSTOMER, "Customer"), (BY_PROVIDER, "Provider")]

    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    STATUS_CHOICES = [(OPEN, "Open"), (ACCEPTED, "Accepted"), (REJECTED, "Rejected"), (SUPERSEDED, "Replaced by new offer")]

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="negotiations")
    proposed_by = models.CharField(max_length=10, choices=BY_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    note = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=OPEN)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.booking.reference}: {self.proposed_by} offered {self.amount}"


class Payment(models.Model):
    TYPE_PLATFORM_FEE = "platform_fee"
    TYPE_SERVICE = "service"
    TYPE_CHOICES = [(TYPE_PLATFORM_FEE, "Platform fee"), (TYPE_SERVICE, "Service payment")]

    METHOD_BKASH = "bkash"
    METHOD_CASH = "cash"
    METHOD_CHOICES = [(METHOD_BKASH, "bKash"), (METHOD_CASH, "Cash on Delivery")]

    STATUS_PENDING = "pending"
    STATUS_SUCCESS = "success"
    STATUS_AWAITING = "awaiting_verification"
    STATUS_VERIFIED = "verified"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_SUCCESS, "Successful"),
        (STATUS_AWAITING, "Awaiting admin verification"),
        (STATUS_VERIFIED, "Verified"),
        (STATUS_FAILED, "Failed"),
    ]

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="payments")
    payer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="payments")
    payment_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    method = models.CharField(max_length=10, choices=METHOD_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    transaction_id = models.CharField(max_length=40, blank=True)
    bkash_number = models.CharField(max_length=20, blank=True, help_text="Masked wallet number")
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default=STATUS_PENDING)
    is_simulated = models.BooleanField(default=True, help_text="True = demo payment, no real money moved")
    confirmed_by = models.CharField(max_length=20, blank=True, help_text="For cash: who confirmed it")
    provider_released = models.BooleanField(default=False, help_text="Admin released earnings to provider")
    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_payment_type_display()} {self.amount} ({self.transaction_id or self.method})"

    @property
    def receipt_number(self):
        return f"RCPT-{self.pk:06d}"

    @property
    def is_complete(self):
        return self.status in (self.STATUS_SUCCESS, self.STATUS_VERIFIED)

    @property
    def status_color(self):
        return {self.STATUS_SUCCESS: "success", self.STATUS_VERIFIED: "success", self.STATUS_AWAITING: "warning",
                self.STATUS_PENDING: "secondary", self.STATUS_FAILED: "danger"}.get(self.status, "secondary")


class Review(models.Model):
    EDIT_WINDOW_DAYS = 30

    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="review")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    provider = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveSmallIntegerField(choices=[(i, f"{i} star{'s' if i > 1 else ''}") for i in range(1, 6)])
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.rating}★ for {self.provider} by {self.customer.full_name}"

    @property
    def can_edit(self):
        return timezone.now() < self.created_at + timedelta(days=self.EDIT_WINDOW_DAYS)


class Message(models.Model):
    """A message in the conversation between one customer and one provider."""

    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="customer_messages")
    provider = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_messages")
    booking = models.ForeignKey(Booking, on_delete=models.SET_NULL, null=True, blank=True, related_name="messages")
    body = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.sender.full_name}: {self.body[:40]}"

    @property
    def from_customer(self):
        return self.sender_id == self.customer_id
