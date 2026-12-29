"""
Service provider pages.

This app only holds the provider screens. The data is shared with the customer side:
profiles, services and documents are in marketplace/models.py, bookings, messages and payments
are in bookings/models.py, and every booking status change goes through bookings/workflow.py.
"""
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, Q, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.forms import NEHPasswordChangeForm
from accounts.models import User
from accounts.views import send_otp_email
from bookings import workflow
from bookings.decorators import provider_required
from bookings.forms import MessageForm, ProviderPriceForm
from bookings.models import Booking, Message, Payment
from marketplace.models import ProviderDocument, ProviderProfile

from .forms import DocumentForm, ProviderProfileForm, ProviderRegistrationForm, ServiceForm


# ------------------------------------------------------------------ registration
def register(request):
    if request.user.is_authenticated:
        if not request.user.is_provider:
            messages.info(request, "Please log out first. A provider account needs its own email address.")
        return redirect(request.user.dashboard_url)
    form = ProviderRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        send_otp_email(user)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Provider account created! We sent a 6-digit code to your email to verify it.")
        return redirect("accounts:verify_email")
    return render(request, "providers/register.html", {"form": form})


# ------------------------------------------------------------------ helpers
def open_sos(provider):
    """SOS requests without a provider yet. Only verified providers of that category see them."""
    if not provider.is_verified:
        return Booking.objects.none()
    return Booking.objects.filter(provider__isnull=True, is_sos=True, status=Booking.REQUESTED,
                                  category__in=provider.categories.all()).select_related("customer", "category")


def provider_booking(provider, pk):
    """A provider can only load their OWN bookings, or an open SOS request (404 otherwise)."""
    booking = Booking.objects.filter(pk=pk, provider=provider).first() or open_sos(provider).filter(pk=pk).first()
    if not booking:
        raise Http404
    return booking


def service_payments(provider):
    return Payment.objects.filter(booking__provider=provider, payment_type=Payment.TYPE_SERVICE)


# Money the provider already has: cash, or bKash payments the administrator released
RECEIVED = Q(method=Payment.METHOD_CASH, status=Payment.STATUS_SUCCESS) | Q(provider_released=True)
# bKash payments that NEH still holds
PENDING_PAYOUT = Q(method=Payment.METHOD_BKASH, provider_released=False,
                   status__in=[Payment.STATUS_AWAITING, Payment.STATUS_VERIFIED])


def earnings_summary(provider):
    totals = service_payments(provider).aggregate(
        total=Sum("amount", filter=RECEIVED),
        cash=Sum("amount", filter=RECEIVED & Q(method=Payment.METHOD_CASH)),
        bkash=Sum("amount", filter=RECEIVED & Q(method=Payment.METHOD_BKASH)),
        pending=Sum("amount", filter=PENDING_PAYOUT))
    return {name: amount or 0 for name, amount in totals.items()}


# ------------------------------------------------------------------ A. dashboard overview
@provider_required
def dashboard(request):
    provider = request.user.provider_profile
    own = Booking.objects.filter(provider=provider)
    stats = own.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status__in=Booking.PROVIDER_PENDING)),
        accepted=Count("id", filter=Q(status__in=Booking.PROVIDER_ACCEPTED)),
        active=Count("id", filter=Q(status__in=Booking.PROVIDER_ACTIVE)),
        completed=Count("id", filter=Q(status=Booking.COMPLETED)))
    return render(request, "providers/dashboard.html", {
        "provider": provider, "stats": stats, "earnings": earnings_summary(provider), "sos_requests": open_sos(provider),
        "new_requests": own.filter(status=Booking.REQUESTED).select_related("customer", "category")[:5],
        "jobs": own.filter(status__in=[Booking.CONFIRMED, Booking.IN_PROGRESS])
                   .select_related("customer", "category").order_by("preferred_date", "preferred_time")[:5],
        "has_services": provider.services.exists(), "has_documents": provider.documents.exists(),
        "section": "overview"})


@provider_required
@require_POST
def set_availability(request):
    provider = request.user.provider_profile
    choice = request.POST.get("availability")
    if choice in dict(ProviderProfile.AVAILABILITY_CHOICES):
        provider.availability = choice
        provider.save(update_fields=["availability"])
        messages.success(request, f"You are now shown as {provider.get_availability_display()}.")
    return redirect("providers:dashboard")


# ------------------------------------------------------------------ B. my profile
@provider_required
def profile(request):
    provider = request.user.provider_profile
    return render(request, "providers/profile.html", {
        "provider": provider, "documents": provider.documents.exclude(status=ProviderDocument.REPLACED), "section": "profile"})


@provider_required
def profile_edit(request):
    provider = request.user.provider_profile
    form = ProviderProfileForm(request.POST or None, request.FILES or None, instance=provider)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("providers:profile")
    # Read the saved photo again: an invalid upload must not appear on the page
    return render(request, "providers/profile_form.html", {
        "form": form, "provider": ProviderProfile.objects.get(pk=provider.pk), "section": "profile"})


@provider_required
def change_password(request):
    form = NEHPasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)  # stay logged in
        messages.success(request, "Password changed successfully.")
        return redirect("providers:profile")
    return render(request, "providers/change_password.html", {"form": form, "section": "profile"})


# ------------------------------------------------------------------ verification documents
@provider_required
def documents(request):
    provider = request.user.provider_profile
    form = DocumentForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        document = form.save(commit=False)
        document.provider = provider
        document.save()  # status starts as "Waiting for approval"
        messages.success(request, "Document uploaded. The NEH admin will review it.")
        return redirect("providers:documents")
    return render(request, "providers/documents.html", {
        "provider": provider, "documents": provider.documents.all(), "form": form, "section": "documents"})


@provider_required
def document_replace(request, pk):
    """An approved document stays valid until the admin approves the new file."""
    provider = request.user.provider_profile
    old = get_object_or_404(ProviderDocument, pk=pk, provider=provider, status=ProviderDocument.APPROVED)
    if old.replacements.filter(status=ProviderDocument.PENDING).exists():
        messages.info(request, "A new version of this document is already waiting for approval.")
        return redirect("providers:documents")
    form = DocumentForm(request.POST or None, request.FILES or None, initial={"title": old.title})
    del form.fields["document_type"]
    if request.method == "POST" and form.is_valid():
        document = form.save(commit=False)
        document.provider, document.document_type, document.replaces = provider, old.document_type, old
        document.save()
        messages.success(request, "New version uploaded. The current document stays valid until the admin approves it.")
        return redirect("providers:documents")
    return render(request, "providers/document_replace.html", {"old": old, "form": form, "section": "documents"})


@provider_required
@require_POST
def document_delete(request, pk):
    """Only files that are not approved yet can be removed by the provider."""
    document = get_object_or_404(ProviderDocument, pk=pk, provider=request.user.provider_profile,
                                 status__in=[ProviderDocument.PENDING, ProviderDocument.REJECTED])
    document.file.delete(save=False)
    document.delete()
    messages.success(request, "Document removed.")
    return redirect("providers:documents")


@login_required
def document_file(request, pk):
    """Send a private document to its owner or to an administrator. Everyone else gets a 404."""
    document = get_object_or_404(ProviderDocument.objects.select_related("provider"), pk=pk)
    is_owner = document.provider.user_id == request.user.id
    is_admin = request.user.is_staff and request.user.has_perm("marketplace.view_providerdocument")
    if not (is_owner or is_admin):
        raise Http404
    try:
        response = FileResponse(document.file.open("rb"))
    except FileNotFoundError:
        raise Http404
    response["Cache-Control"] = "private, no-store"
    return response


# ------------------------------------------------------------------ C. my services
@provider_required
def services(request):
    provider = request.user.provider_profile
    return render(request, "providers/services.html", {
        "provider": provider, "section": "services",
        "services": provider.services.select_related("category").annotate(booking_count=Count("bookings"))})


@provider_required
def service_add(request):
    form = ServiceForm(request.POST or None, request.FILES or None, provider=request.user.provider_profile)
    if request.method == "POST" and form.is_valid():
        service = form.save()
        messages.success(request, f"“{service.title}” was added to your services.")
        return redirect("providers:services")
    return render(request, "providers/service_form.html", {"form": form, "section": "services"})


@provider_required
def service_edit(request, pk):
    provider = request.user.provider_profile
    service = get_object_or_404(provider.services, pk=pk)
    form = ServiceForm(request.POST or None, request.FILES or None, instance=service, provider=provider)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Service updated. Bookings you already have keep their agreed price.")
        return redirect("providers:services")
    return render(request, "providers/service_form.html", {
        "form": form, "service": provider.services.get(pk=pk), "section": "services"})


@provider_required
@require_POST
def service_delete(request, pk):
    provider = request.user.provider_profile
    service = get_object_or_404(provider.services, pk=pk)
    title = service.title
    service.delete()  # old bookings stay: they keep a copy of the service name
    provider.sync_categories()
    messages.success(request, f"“{title}” was deleted.")
    return redirect("providers:services")


# ------------------------------------------------------------------ booking requests and jobs
@provider_required
def bookings(request):
    provider = request.user.provider_profile
    status = request.GET.get("status", "all")
    groups = {"pending": Booking.PROVIDER_PENDING, "accepted": Booking.PROVIDER_ACCEPTED,
              "active": Booking.PROVIDER_ACTIVE, "completed": [Booking.COMPLETED],
              "closed": [Booking.REJECTED, Booking.CANCELLED]}
    rows = Booking.objects.filter(provider=provider).select_related("customer", "category")
    if status in groups:
        rows = rows.filter(status__in=groups[status])
    return render(request, "providers/bookings.html", {
        "bookings": rows, "status": status, "section": "bookings",
        "sos_requests": open_sos(provider) if status in ("all", "pending") else []})


@provider_required
def booking_detail(request, pk):
    provider = request.user.provider_profile
    booking = provider_booking(provider, pk)
    has_map = booking.latitude is not None and booking.longitude is not None
    return render(request, "providers/booking_detail.html", {
        "booking": booking, "provider": provider, "section": "bookings",
        "negotiations": booking.negotiations.all(), "price_form": ProviderPriceForm(),
        "service_payment": booking.payments.filter(payment_type=Payment.TYPE_SERVICE).first(),
        "distance": provider.distance_km(booking.latitude, booking.longitude),
        "map_points": [{"name": booking.customer.full_name, "lat": booking.latitude, "lng": booking.longitude,
                        "category": booking.service_name, "location": booking.service_location,
                        "available": True}] if has_map else []})


@provider_required
@require_POST
def booking_action(request, pk, action_name):
    provider = request.user.provider_profile
    booking = provider_booking(provider, pk)
    try:
        if action_name == "accept":
            workflow.provider_accept(booking, provider)
            done = "Price accepted. The customer now pays the platform fee to confirm the booking."
        elif action_name == "propose":
            form = ProviderPriceForm(request.POST)
            if not form.is_valid():
                raise workflow.WorkflowError("Enter a valid price.")
            workflow.provider_propose(booking, provider, form.cleaned_data["amount"], form.cleaned_data["note"])
            done = "Your price was sent to the customer."
        elif action_name == "reject":
            workflow.provider_reject(booking)
            done = "Booking request rejected."
        elif action_name == "start":
            workflow.provider_start(booking)
            done = "Job started."
        elif action_name == "complete":
            workflow.provider_mark_completed(booking)
            done = "Job marked as completed. The customer will confirm it."
        elif action_name == "cash-received":
            workflow.pay_service_cash(booking, confirmed_by="provider")
            done = "Cash payment recorded in your earnings."
        else:
            raise Http404
        messages.success(request, f"{booking.reference}: {done}")
    except workflow.WorkflowError as e:
        messages.error(request, str(e))
    return redirect("providers:booking_detail", pk=booking.pk)


# ------------------------------------------------------------------ customer communication
@provider_required
def inbox(request):
    provider = request.user.provider_profile
    rows = (Message.objects.filter(provider=provider).order_by().values("customer")
            .annotate(last=Max("created_at"), unread=Count("id", filter=Q(is_read=False) & ~Q(sender=request.user)))
            .order_by("-last"))
    conversations = []
    for row in rows:
        last = Message.objects.filter(provider=provider, customer=row["customer"]).select_related("customer").last()
        conversations.append({"customer": last.customer, "last": last, "unread": row["unread"]})
    return render(request, "providers/inbox.html", {"conversations": conversations, "section": "messages"})


@provider_required
def conversation(request, customer_id):
    """Providers can write only to customers who messaged or booked them."""
    provider = request.user.provider_profile
    customer = get_object_or_404(User, pk=customer_id)
    thread = Message.objects.filter(provider=provider, customer=customer).select_related("sender", "booking")
    customer_bookings = Booking.objects.filter(provider=provider, customer=customer)
    if not thread.exists() and not customer_bookings.exists():
        raise Http404
    form = MessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        message = form.save(commit=False)
        message.customer, message.provider, message.sender = customer, provider, request.user
        message.save()
        return redirect(reverse("providers:conversation", args=[customer.pk]) + "#bottom")
    thread.filter(is_read=False).exclude(sender=request.user).update(is_read=True)
    template = "bookings/_message_list.html" if request.GET.get("partial") else "providers/conversation.html"
    return render(request, template, {"customer": customer, "thread": thread, "form": form, "viewer": request.user,
                                      "customer_bookings": customer_bookings[:5], "section": "messages"})


# ------------------------------------------------------------------ earnings and payouts
@provider_required
def earnings(request):
    provider = request.user.provider_profile
    unpaid = Booking.objects.filter(provider=provider, status=Booking.COMPLETED, payment_status=Booking.PAY_FEE_PAID)
    return render(request, "providers/earnings.html", {
        "earnings": earnings_summary(provider), "unpaid": unpaid.select_related("customer", "category"),
        "payments": service_payments(provider).select_related("booking", "booking__customer", "booking__category"),
        "section": "earnings"})
