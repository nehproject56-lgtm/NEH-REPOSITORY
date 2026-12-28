from django.conf import settings
from django.contrib import messages
from django.db.models import Count, Max, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from marketplace.models import ProviderProfile

from . import bkash, workflow
from .decorators import customer_required
from .forms import BookingForm, CounterOfferForm, MessageForm, ReviewForm, SimulatedBkashForm, SOSForm
from .models import Booking, Message, Payment, Review


def my_booking(request, pk):
    """Customers can only ever load their OWN bookings (404 otherwise)."""
    return get_object_or_404(Booking.objects.select_related("provider", "category", "service"), pk=pk, customer=request.user)


def _run(request, func, *args, success=None, **kwargs):
    try:
        result = func(*args, **kwargs)
        if success:
            messages.success(request, success)
        return result
    except workflow.WorkflowError as e:
        messages.error(request, str(e))
        return None


# ------------------------------------------------------------------ dashboard
@customer_required
def dashboard(request):
    qs = Booking.objects.filter(customer=request.user)
    stats = qs.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status__in=Booking.PENDING_STATUSES)),
        active=Count("id", filter=Q(status__in=Booking.ACTIVE_STATUSES)),
        completed=Count("id", filter=Q(status=Booking.COMPLETED)),
    )
    action_needed = qs.filter(Q(status__in=[Booking.COUNTERED, Booking.AWAITING_FEE, Booking.PROVIDER_COMPLETED])
                              | Q(status=Booking.COMPLETED, payment_status=Booking.PAY_FEE_PAID)).select_related("provider", "category")
    recent = qs.select_related("provider", "category", "service")[:5]
    return render(request, "bookings/dashboard.html", {"stats": stats, "recent": recent,
                                                       "action_needed": action_needed, "section": "overview"})


@customer_required
def my_bookings(request):
    status = request.GET.get("status", "all")
    qs = Booking.objects.filter(customer=request.user).select_related("provider", "category", "service")
    groups = {"pending": Booking.PENDING_STATUSES, "active": Booking.ACTIVE_STATUSES,
              "completed": [Booking.COMPLETED], "closed": [Booking.CANCELLED, Booking.REJECTED]}
    if status in groups:
        qs = qs.filter(status__in=groups[status])
    return render(request, "bookings/my_bookings.html", {"bookings": qs, "status": status, "section": "bookings"})


# ------------------------------------------------------------------ booking
@customer_required
def booking_create(request, provider_id):
    provider = get_object_or_404(ProviderProfile, pk=provider_id, status=ProviderProfile.VERIFIED)
    initial = {"service_location": request.user.address,
               "latitude": request.user.latitude, "longitude": request.user.longitude}
    service_id = request.GET.get("service")
    if service_id and provider.services.filter(pk=service_id).exists():
        service = provider.services.get(pk=service_id)
        initial.update(service=service, offered_price=int(service.price))
    form = BookingForm(request.POST or None, provider=provider, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        booking = workflow.create_booking(
            request.user, provider=provider, category=data["service"].category, contact_phone=request.user.phone,
            **{k: data[k] for k in ["service", "service_location", "latitude", "longitude", "preferred_date",
                                    "preferred_time", "problem_description", "offered_price", "additional_instructions"]})
        messages.success(request, f"Booking request {booking.reference} sent to {provider.display_name}. "
                                  "You will see their reply here.")
        return redirect(booking)
    return render(request, "bookings/booking_form.html", {"form": form, "provider": provider, "section": "bookings"})


@customer_required
def booking_detail(request, pk):
    booking = my_booking(request, pk)
    context = {
        "booking": booking, "section": "bookings",
        "negotiations": booking.negotiations.all(),
        "payments": booking.payments.all(),
        "counter_form": CounterOfferForm(),
        "booking_messages": Message.objects.filter(customer=request.user, provider=booking.provider).order_by("-created_at")[:3][::-1] if booking.provider else [],
        "distance": booking.provider.distance_km(booking.latitude, booking.longitude) if booking.provider else None,
    }
    context["eta"] = ProviderProfile.eta_minutes(context["distance"])
    return render(request, "bookings/booking_detail.html", context)


@customer_required
@require_POST
def accept_counter(request, pk):
    booking = my_booking(request, pk)
    _run(request, workflow.customer_accept_counter, booking, success="Price accepted. Please pay the platform fee to confirm.")
    return redirect(booking)


@customer_required
@require_POST
def reject_counter(request, pk):
    booking = my_booking(request, pk)
    form = CounterOfferForm(request.POST)
    if form.is_valid():
        new_offer = form.cleaned_data["new_offer"]
        msg = "New offer sent to the provider." if new_offer else "Proposed price rejected. The booking was closed."
        _run(request, workflow.customer_reject_counter, booking, new_offer, form.cleaned_data["note"], success=msg)
    else:
        messages.error(request, "Please enter a valid price.")
    return redirect(booking)


@customer_required
@require_POST
def cancel_booking(request, pk):
    booking = my_booking(request, pk)
    _run(request, workflow.customer_cancel, booking, success="Booking cancelled.")
    return redirect(booking)


@customer_required
@require_POST
def confirm_completion(request, pk):
    booking = my_booking(request, pk)
    _run(request, workflow.customer_confirm_completion, booking)
    if booking.status == Booking.COMPLETED:
        messages.success(request, "Thanks for confirming! Now choose how to pay the provider.")
        return redirect("bookings:pay_service", pk=booking.pk)
    return redirect(booking)


# ------------------------------------------------------------------ payments
def _start_real_bkash(request, booking, kind, amount):
    """Redirect to the bKash sandbox checkout page (only when credentials are configured)."""
    callback = request.build_absolute_uri(reverse("bookings:bkash_callback"))
    try:
        token, payment_id, url = bkash.create_payment(amount, f"{booking.reference}-{kind}", request.user.phone, callback)
    except bkash.BkashError as e:
        messages.error(request, str(e))
        return redirect(booking)
    request.session["bkash"] = {"token": token, "payment_id": payment_id, "booking": booking.pk, "kind": kind}
    return redirect(url)


@customer_required
def pay_fee(request, pk):
    booking = my_booking(request, pk)
    if not booking.can_pay_fee:
        messages.info(request, "The platform fee for this booking is not due.")
        return redirect(booking)
    if request.method == "POST" and settings.BKASH_ENABLED:
        return _start_real_bkash(request, booking, "fee", booking.platform_fee)
    form = SimulatedBkashForm(request.POST or None, initial={"wallet_number": request.user.phone})
    if request.method == "POST" and form.is_valid():
        payment = _run(request, workflow.record_platform_fee, booking, workflow.simulated_transaction_id(),
                       form.cleaned_data["wallet_number"], simulated=True)
        if payment:
            messages.success(request, f"Platform fee recorded (simulated, Txn {payment.transaction_id}). Your booking is confirmed!")
            return redirect(booking)
    return render(request, "bookings/pay_fee.html", {"booking": booking, "form": form,
                                                     "bkash_enabled": settings.BKASH_ENABLED, "section": "bookings"})


@customer_required
def pay_service(request, pk):
    booking = my_booking(request, pk)
    if not booking.needs_service_payment:
        messages.info(request, "No service payment is due for this booking.")
        return redirect(booking)
    method = request.POST.get("method") or request.GET.get("method")
    form = SimulatedBkashForm(request.POST if method == "bkash" and "pin" in request.POST else None,
                              initial={"wallet_number": request.user.phone})
    if request.method == "POST":
        if method == "cash":
            if _run(request, workflow.pay_service_cash, booking, "customer"):
                messages.success(request, f"Cash payment of ৳{booking.agreed_price:,.0f} confirmed. Booking is fully paid.")
                return redirect(booking)
        elif method == "bkash" and settings.BKASH_ENABLED:
            return _start_real_bkash(request, booking, "service", booking.agreed_price)
        elif method == "bkash" and form.is_valid():
            payment = _run(request, workflow.pay_service_bkash, booking, workflow.simulated_transaction_id(),
                           form.cleaned_data["wallet_number"], simulated=True)
            if payment:
                messages.success(request, f"bKash payment submitted (simulated, Txn {payment.transaction_id}). "
                                          "NEH admin will verify it and release it to the provider.")
                return redirect(booking)
    return render(request, "bookings/pay_service.html", {"booking": booking, "form": form, "method": method,
                                                         "bkash_enabled": settings.BKASH_ENABLED, "section": "bookings"})


@customer_required
def bkash_callback(request):
    """bKash sandbox redirects here after the customer pays (real sandbox mode only)."""
    data = request.session.pop("bkash", None)
    if not data or request.GET.get("paymentID") != data["payment_id"]:
        raise Http404
    booking = my_booking(request, data["booking"])
    if request.GET.get("status") != "success":
        messages.error(request, "bKash payment was cancelled or failed.")
        return redirect(booking)
    try:
        trx_id, msisdn = bkash.execute_payment(data["token"], data["payment_id"])
    except bkash.BkashError as e:
        messages.error(request, str(e))
        return redirect(booking)
    if data["kind"] == "fee":
        _run(request, workflow.record_platform_fee, booking, trx_id, msisdn, simulated=False, success="Platform fee paid via bKash sandbox.")
    else:
        _run(request, workflow.pay_service_bkash, booking, trx_id, msisdn, simulated=False, success="Service payment sent via bKash sandbox.")
    return redirect(booking)


@customer_required
def payment_history(request):
    payments = Payment.objects.filter(payer=request.user).select_related("booking", "booking__provider", "booking__category")
    ptype = request.GET.get("type")
    if ptype in (Payment.TYPE_PLATFORM_FEE, Payment.TYPE_SERVICE):
        payments = payments.filter(payment_type=ptype)
    totals = Payment.objects.filter(payer=request.user, status__in=[Payment.STATUS_SUCCESS, Payment.STATUS_VERIFIED]).aggregate(
        fees=Sum("amount", filter=Q(payment_type=Payment.TYPE_PLATFORM_FEE)),
        services=Sum("amount", filter=Q(payment_type=Payment.TYPE_SERVICE)))
    return render(request, "bookings/payment_history.html", {"payments": payments, "totals": totals,
                                                             "ptype": ptype, "section": "payments"})


@customer_required
def receipt(request, payment_id):
    payment = get_object_or_404(Payment.objects.select_related("booking", "booking__provider"), pk=payment_id, payer=request.user)
    return render(request, "bookings/receipt.html", {"payment": payment, "booking": payment.booking})


# ------------------------------------------------------------------ reviews
@customer_required
def my_reviews(request):
    reviews = Review.objects.filter(customer=request.user).select_related("provider", "booking")
    to_review = Booking.objects.filter(customer=request.user, status=Booking.COMPLETED, review__isnull=True).select_related("provider", "category")
    return render(request, "bookings/reviews.html", {"reviews": reviews, "to_review": to_review, "section": "reviews"})


@customer_required
def review_form(request, pk):
    booking = my_booking(request, pk)
    review = Review.objects.filter(booking=booking).first()
    if booking.status != Booking.COMPLETED or not booking.provider:
        messages.error(request, "You can only review a service after it is completed.")
        return redirect(booking)
    if review and not review.can_edit:
        messages.error(request, f"Reviews can only be edited within {Review.EDIT_WINDOW_DAYS} days.")
        return redirect("bookings:reviews")
    form = ReviewForm(request.POST or None, instance=review)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.booking, obj.customer, obj.provider = booking, request.user, booking.provider
        obj.save()
        messages.success(request, "Review updated." if review else "Thank you! Your review was published.")
        return redirect("bookings:reviews")
    return render(request, "bookings/review_form.html", {"form": form, "booking": booking, "review": review, "section": "reviews"})


# ------------------------------------------------------------------ messages
@customer_required
def inbox(request):
    convs = (Message.objects.filter(customer=request.user).values("provider")
             .annotate(last=Max("created_at"), unread=Count("id", filter=Q(is_read=False) & ~Q(sender=request.user)))
             .order_by("-last"))
    providers = {p.pk: p for p in ProviderProfile.objects.filter(pk__in=[c["provider"] for c in convs])}
    conversations = []
    for c in convs:
        last_msg = Message.objects.filter(customer=request.user, provider_id=c["provider"]).last()
        conversations.append({"provider": providers[c["provider"]], "last": last_msg, "unread": c["unread"]})
    return render(request, "bookings/inbox.html", {"conversations": conversations, "section": "messages"})


@customer_required
def conversation(request, provider_id):
    provider = get_object_or_404(ProviderProfile, pk=provider_id)
    # A verified provider can always be contacted. If the account was suspended later,
    # only customers who already booked this provider can still open the chat.
    if not provider.is_verified and not provider.bookings.filter(customer=request.user).exists():
        raise Http404
    thread = Message.objects.filter(customer=request.user, provider=provider).select_related("sender")
    form = MessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        msg = form.save(commit=False)
        msg.customer, msg.provider, msg.sender = request.user, provider, request.user
        booking_id = request.POST.get("booking")
        if booking_id:
            msg.booking = Booking.objects.filter(pk=booking_id, customer=request.user).first()
        msg.save()
        return redirect(reverse("bookings:conversation", args=[provider.pk]) + "#bottom")
    thread.exclude(sender=request.user).filter(is_read=False).update(is_read=True)
    template = "bookings/_message_list.html" if request.GET.get("partial") else "bookings/conversation.html"
    return render(request, template, {"provider": provider, "thread": thread, "form": form, "section": "messages",
                                      "viewer": request.user})


# ------------------------------------------------------------------ emergency SOS
@customer_required
def sos_create(request):
    initial = {"service_location": request.user.address, "contact_phone": request.user.phone}
    if request.GET.get("category"):
        initial["category"] = request.GET["category"]
    form = SOSForm(request.POST or None, initial=initial)
    provider = None
    if request.GET.get("provider"):
        provider = ProviderProfile.objects.filter(pk=request.GET["provider"], status=ProviderProfile.VERIFIED, categories__is_emergency=True).first()
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        provider_id = request.POST.get("provider")
        provider = ProviderProfile.objects.filter(pk=provider_id, status=ProviderProfile.VERIFIED).first() if provider_id else None
        booking = workflow.create_booking(
            request.user, provider=provider, category=d["category"], service_location=d["service_location"],
            latitude=d["latitude"], longitude=d["longitude"], contact_phone=d["contact_phone"],
            problem_description=d["problem_description"] or f"SOS: {d['category'].name} needed urgently",
            preferred_date=timezone.localdate(), preferred_time=timezone.localtime().time().replace(second=0, microsecond=0),
            is_sos=True, priority=Booking.PRIORITY_HIGH)
        messages.success(request, f"SOS request {booking.reference} sent with HIGH priority. "
                                  "Nearby providers are being notified. For life-threatening emergencies call 999 too.")
        return redirect(booking)
    return render(request, "bookings/sos_form.html", {"form": form, "provider": provider})
