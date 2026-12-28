import random
from datetime import timedelta

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.urls import reverse
from django.utils import timezone


class UserManager(BaseUserManager):
    """Users log in with their email address instead of a username."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)  # stores a hashed password, never plain text
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("role", User.ROLE_ADMIN)
        extra.setdefault("email_verified", True)
        return self._create_user(email, password, **extra)


class User(AbstractUser):
    ROLE_CUSTOMER = "customer"
    ROLE_PROVIDER = "provider"
    ROLE_ADMIN = "admin"
    ROLE_CHOICES = [
        (ROLE_CUSTOMER, "Customer"),
        (ROLE_PROVIDER, "Service Provider"),
        (ROLE_ADMIN, "Administrator"),
    ]

    username = None
    first_name = None
    last_name = None
    email = models.EmailField("email address", unique=True)
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20)
    address = models.CharField("address / neighborhood", max_length=255, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_CUSTOMER)
    profile_picture = models.ImageField(upload_to="profiles/", blank=True, null=True)
    email_verified = models.BooleanField(default=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name", "phone"]

    objects = UserManager()

    def __str__(self):
        return f"{self.full_name} <{self.email}>"

    @property
    def is_customer(self):
        return self.role == self.ROLE_CUSTOMER

    @property
    def is_provider(self):
        return self.role == self.ROLE_PROVIDER

    @property
    def picture(self):
        """Providers keep their photo on the public provider profile."""
        if self.is_provider and hasattr(self, "provider_profile"):
            return self.provider_profile.photo
        return self.profile_picture

    @property
    def dashboard_url(self):
        return reverse("providers:dashboard" if self.is_provider else "bookings:dashboard")

    @property
    def first_name_display(self):
        return (self.full_name or self.email).split(" ")[0]

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.first_name_display


class EmailOTP(models.Model):
    """A 6-digit one-time code sent to the user's email."""

    VALID_MINUTES = 10

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="otps")
    code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    is_used = models.BooleanField(default=False)

    @classmethod
    def create_for(cls, user):
        cls.objects.filter(user=user, is_used=False).update(is_used=True)
        return cls.objects.create(user=user, code=f"{random.SystemRandom().randint(0, 999999):06d}")

    def is_valid(self):
        return not self.is_used and timezone.now() < self.created_at + timedelta(minutes=self.VALID_MINUTES)
