import math
import os
import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import Avg, Count
from django.urls import reverse
from django.utils import timezone


class ServiceCategory(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    icon = models.CharField(max_length=50, default="tools", help_text="Bootstrap Icons name, e.g. 'lightning-charge'")
    description = models.CharField(max_length=255, blank=True)
    is_emergency = models.BooleanField(default=False)
    is_popular = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name_plural = "service categories"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("marketplace:services") + f"?category={self.slug}"


class ProviderProfile(models.Model):
    # ---- account status (only the administrator changes it) ----
    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"
    SUSPENDED = "suspended"
    STATUS_CHOICES = [
        (PENDING, "Pending Verification"),
        (VERIFIED, "Verified"),
        (REJECTED, "Rejected"),
        (SUSPENDED, "Suspended"),
    ]

    # ---- availability (the provider changes it) ----
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    AVAILABILITY_CHOICES = [(AVAILABLE, "Available"), (UNAVAILABLE, "Unavailable")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="provider_profile")
    display_name = models.CharField(max_length=120)
    photo = models.ImageField(upload_to="providers/", blank=True, null=True)
    headline = models.CharField(max_length=150, blank=True)
    description = models.TextField("short biography", blank=True)
    skills = models.TextField("skills and experience", blank=True)
    experience_years = models.PositiveIntegerField(default=0)
    categories = models.ManyToManyField(ServiceCategory, related_name="providers")
    location = models.CharField("neighborhood", max_length=120)
    service_area = models.CharField(max_length=255, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING,
                              help_text="Only Verified providers get the badge and are shown to customers")
    status_note = models.CharField(max_length=255, blank=True,
                                   help_text="Message shown to the provider, e.g. why the account was rejected")
    is_featured = models.BooleanField(default=False)
    availability = models.CharField(max_length=20, choices=AVAILABILITY_CHOICES, default=AVAILABLE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_featured", "display_name"]

    def __str__(self):
        return self.display_name

    def get_absolute_url(self):
        return reverse("marketplace:provider_detail", args=[self.pk])

    @property
    def is_verified(self):
        return self.status == self.VERIFIED

    @property
    def status_color(self):
        return {self.PENDING: "warning", self.VERIFIED: "success",
                self.REJECTED: "danger", self.SUSPENDED: "secondary"}[self.status]

    def sync_categories(self):
        """Keep the profile categories equal to the categories of the listed services.

        Emergency categories (nurse, ambulance...) are never added or removed here, because
        they give access to SOS requests. The administrator decides about those.
        """
        in_use = ServiceCategory.objects.filter(provider_services__provider=self, is_emergency=False).distinct()
        self.categories.add(*in_use)
        if self.services.exists():
            unused = self.categories.filter(is_emergency=False).exclude(pk__in=in_use)
            self.categories.remove(*unused)

    @property
    def is_available_now(self):
        return self.availability == self.AVAILABLE

    @property
    def primary_category(self):
        return self.categories.first()

    def rating_summary(self):
        data = self.reviews.aggregate(avg=Avg("rating"), count=Count("id"))
        return round(data["avg"] or 0, 1), data["count"]

    @property
    def avg_rating(self):
        return self.rating_summary()[0]

    @property
    def review_count(self):
        return self.rating_summary()[1]

    @property
    def starting_price(self):
        first = self.services.order_by("price").first()
        return first.price if first else None

    @property
    def has_negotiable_service(self):
        return self.services.filter(is_negotiable=True).exists()

    def distance_km(self, lat, lng):
        """Straight-line (haversine) distance from a point, in km."""
        if self.latitude is None or self.longitude is None or lat is None or lng is None:
            return None
        r = 6371
        p1, p2 = math.radians(lat), math.radians(self.latitude)
        dp = math.radians(self.latitude - lat)
        dl = math.radians(self.longitude - lng)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return round(2 * r * math.asin(math.sqrt(a)), 1)

    @staticmethod
    def eta_minutes(distance_km):
        """Basic estimate: city traffic average of 18 km/h plus 5 minutes to get ready."""
        if distance_km is None:
            return None
        return int(round(distance_km / 18 * 60 + 5))


class ProviderService(models.Model):
    provider = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name="services")
    category = models.ForeignKey(ServiceCategory, on_delete=models.CASCADE, related_name="provider_services")
    title = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    image = models.ImageField(upload_to="services/", blank=True, null=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    price_unit = models.CharField(max_length=30, default="per visit")
    is_negotiable = models.BooleanField(default=True)

    class Meta:
        ordering = ["price"]

    def __str__(self):
        return f"{self.title} - {self.provider}"

    @property
    def price_type(self):
        return "Negotiable" if self.is_negotiable else "Fixed price"


def private_storage():
    """NID and license files are kept outside MEDIA_ROOT, so they have no public URL."""
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)


def document_path(document, filename):
    extension = os.path.splitext(filename)[1].lower()
    return f"provider_{document.provider_id}/{uuid.uuid4().hex}{extension}"


class ProviderDocument(models.Model):
    """NID, license or certificate. Every upload waits for administrator approval."""

    NID = "nid"
    LICENSE = "license"
    CERTIFICATE = "certificate"
    TYPE_CHOICES = [(NID, "National ID (NID)"), (LICENSE, "Professional license"), (CERTIFICATE, "Certificate")]

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REPLACED = "replaced"
    STATUS_CHOICES = [(PENDING, "Waiting for approval"), (APPROVED, "Approved"),
                      (REJECTED, "Rejected"), (REPLACED, "Replaced by newer file")]

    provider = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    title = models.CharField(max_length=120, blank=True)
    file = models.FileField(upload_to=document_path, storage=private_storage)
    replaces = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replacements",
                                 help_text="The approved document this file will replace after approval")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    admin_note = models.CharField(max_length=255, blank=True, help_text="Shown to the provider, e.g. 'Photo is not clear'")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self):
        return f"{self.get_document_type_display()} - {self.provider}"

    @property
    def status_color(self):
        return {self.PENDING: "warning", self.APPROVED: "success", self.REJECTED: "danger"}.get(self.status, "secondary")

    def approve(self):
        """Accept this file. The old approved file stays valid until this moment."""
        self.status = self.APPROVED
        self.reviewed_at = timezone.now()
        self.save()
        if self.replaces:
            ProviderDocument.objects.filter(pk=self.replaces_id).update(status=self.REPLACED)

    def reject(self):
        self.status = self.REJECTED
        self.reviewed_at = timezone.now()
        self.save()


class EmergencyContact(models.Model):
    """Official emergency numbers (government / public), shown separately from marketplace providers."""

    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30)
    category = models.CharField(max_length=60)
    icon = models.CharField(max_length=50, default="telephone")
    description = models.CharField(max_length=255, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return f"{self.name} ({self.phone})"


class PlatformSettings(models.Model):
    """Single row of settings the administrator can change in Django admin."""

    FEE_PERCENT = "percent"
    FEE_FIXED = "fixed"
    FEE_TYPE_CHOICES = [(FEE_PERCENT, "Percentage of agreed price"), (FEE_FIXED, "Fixed amount")]

    fee_type = models.CharField(max_length=10, choices=FEE_TYPE_CHOICES, default=FEE_PERCENT)
    fee_value = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("5.00"),
                                    help_text="Percent (e.g. 5 = 5%) or fixed Taka amount")
    minimum_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("20.00"))
    sos_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"),
                                  help_text="Platform fee for SOS bookings (0 = free)")
    bkash_merchant_number = models.CharField(max_length=20, default="01700-000000")

    class Meta:
        verbose_name = verbose_name_plural = "platform settings"

    def __str__(self):
        return "Platform settings"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def calculate_fee(self, price, is_sos=False):
        if is_sos:
            return self.sos_fee
        price = Decimal(price or 0)
        if price == 0:
            return Decimal("0")  # voluntary services (e.g. blood donation) are free for everyone
        if self.fee_type == self.FEE_FIXED:
            fee = self.fee_value
        else:
            fee = price * self.fee_value / Decimal(100)
            fee = max(fee, self.minimum_fee)
        return fee.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
