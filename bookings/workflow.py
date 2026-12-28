"""
All booking / negotiation / payment state changes live here, so the rules are in one place
and the views stay small. Each function checks the current status before changing it.
"""
import secrets
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from marketplace.models import PlatformSettings

from .models import Booking, Payment, PriceNegotiation


class WorkflowError(Exception):
    pass


def _require(booking, *statuses):
    if booking.status not in statuses:
        raise WorkflowError(f"This action is not allowed while the booking is '{booking.get_status_display()}'.")


def _require_verified(provider):
    if not provider.is_verified:
        raise WorkflowError("Your account must be verified by NEH before you can accept bookings.")


def simulated_transaction_id():
    return "SIM" + secrets.token_hex(4).upper()


def _close_open_offers(booking, new_status=PriceNegotiation.SUPERSEDED):
    booking.negotiations.filter(status=PriceNegotiation.OPEN).update(status=new_status)


# ---------- creating ----------
@transaction.atomic
def create_booking(customer, **fields):
    booking = Booking.objects.create(customer=customer, **fields)
    if booking.offered_price is not None:
        PriceNegotiation.objects.create(booking=booking, proposed_by=PriceNegotiation.BY_CUSTOMER,
                                        amount=booking.offered_price, note="Customer's initial offer")
    return booking


# ---------- negotiation ----------
@transaction.atomic
def _agree_on_price(booking, amount):
    settings = PlatformSettings.load()
    booking.agreed_price = Decimal(amount)
    booking.platform_fee = settings.calculate_fee(amount, is_sos=booking.is_sos)
    if booking.platform_fee <= 0:
        # Free platform fee (e.g. SOS): booking is confirmed straight away
        booking.status = Booking.CONFIRMED
        booking.payment_status = Booking.PAY_FEE_PAID
        booking.confirmed_at = timezone.now()
    else:
        booking.status = Booking.AWAITING_FEE
    booking.save()


def provider_accept(booking, provider):
    """Provider accepts the customer's latest offer."""
    _require_verified(provider)
    _require(booking, Booking.REQUESTED)
    offer = booking.negotiations.filter(proposed_by=PriceNegotiation.BY_CUSTOMER, status=PriceNegotiation.OPEN).first()
    if not offer:
        raise WorkflowError("There is no customer price to accept. Propose a price instead.")
    if booking.provider_id is None:
        booking.provider = provider
    offer.status = PriceNegotiation.ACCEPTED
    offer.save(update_fields=["status"])
    _agree_on_price(booking, offer.amount)


@transaction.atomic
def provider_propose(booking, provider, amount, note=""):
    """Provider proposes a different price (counter offer)."""
    _require_verified(provider)
    _require(booking, Booking.REQUESTED)
    if Decimal(amount) < 0:
        raise WorkflowError("Price cannot be negative.")
    if booking.provider_id is None:
        booking.provider = provider
    _close_open_offers(booking)
    PriceNegotiation.objects.create(booking=booking, proposed_by=PriceNegotiation.BY_PROVIDER, amount=amount, note=note)
    booking.status = Booking.COUNTERED
    booking.save()


def provider_reject(booking):
    _require(booking, Booking.REQUESTED)
    if booking.provider_id is None:
        # An open SOS request belongs to nobody yet: one provider must not close it for the others
        raise WorkflowError("This SOS request is open to other providers. You can simply ignore it.")
    _close_open_offers(booking, PriceNegotiation.REJECTED)
    booking.status = Booking.REJECTED
    booking.save()


def customer_accept_counter(booking):
    _require(booking, Booking.COUNTERED)
    offer = booking.pending_counter
    if not offer:
        raise WorkflowError("No proposed price found.")
    offer.status = PriceNegotiation.ACCEPTED
    offer.save(update_fields=["status"])
    _agree_on_price(booking, offer.amount)


@transaction.atomic
def customer_reject_counter(booking, new_offer=None, note=""):
    """Reject the provider's price. With a new offer the negotiation continues, otherwise it ends."""
    _require(booking, Booking.COUNTERED)
    _close_open_offers(booking, PriceNegotiation.REJECTED)
    if new_offer:
        PriceNegotiation.objects.create(booking=booking, proposed_by=PriceNegotiation.BY_CUSTOMER,
                                        amount=new_offer, note=note or "Customer's new offer")
        booking.status = Booking.REQUESTED
    else:
        booking.status = Booking.CANCELLED
        booking.cancelled_at = timezone.now()
    booking.save()


def customer_cancel(booking):
    _require(booking, *Booking.CANCELLABLE_STATUSES)
    _close_open_offers(booking)
    booking.status = Booking.CANCELLED
    booking.cancelled_at = timezone.now()
    booking.save()


# ---------- step 1: platform fee ----------
@transaction.atomic
def record_platform_fee(booking, transaction_id, wallet_number="", simulated=True):
    _require(booking, Booking.AWAITING_FEE)
    payment = Payment.objects.create(
        booking=booking, payer=booking.customer, payment_type=Payment.TYPE_PLATFORM_FEE,
        method=Payment.METHOD_BKASH, amount=booking.platform_fee, transaction_id=transaction_id,
        bkash_number=mask_number(wallet_number), status=Payment.STATUS_SUCCESS, is_simulated=simulated,
        verified_at=timezone.now())
    booking.status = Booking.CONFIRMED
    booking.payment_status = Booking.PAY_FEE_PAID
    booking.confirmed_at = timezone.now()
    booking.save()
    return payment


# ---------- step 2: service ----------
def provider_start(booking):
    _require(booking, Booking.CONFIRMED)
    booking.status = Booking.IN_PROGRESS
    booking.save()


def provider_mark_completed(booking):
    _require(booking, Booking.CONFIRMED, Booking.IN_PROGRESS)
    booking.status = Booking.PROVIDER_COMPLETED
    booking.provider_completed_at = timezone.now()
    booking.save()


def customer_confirm_completion(booking):
    _require(booking, Booking.PROVIDER_COMPLETED)
    booking.status = Booking.COMPLETED
    booking.completed_at = timezone.now()
    if booking.agreed_price == 0:
        booking.payment_status = Booking.PAY_PAID  # voluntary service, nothing to pay
    booking.save()


# ---------- step 3: pay the provider ----------
def _require_service_payment_due(booking):
    _require(booking, Booking.COMPLETED)
    if booking.payment_status != Booking.PAY_FEE_PAID:
        raise WorkflowError("The service payment has already been recorded.")


@transaction.atomic
def pay_service_cash(booking, confirmed_by="customer"):
    _require_service_payment_due(booking)
    payment = Payment.objects.create(
        booking=booking, payer=booking.customer, payment_type=Payment.TYPE_SERVICE, method=Payment.METHOD_CASH,
        amount=booking.agreed_price, transaction_id=f"CASH-{booking.reference}", status=Payment.STATUS_SUCCESS,
        is_simulated=False, confirmed_by=confirmed_by, verified_at=timezone.now())
    booking.service_payment_method = Booking.METHOD_CASH
    booking.payment_status = Booking.PAY_PAID
    booking.save()
    return payment


@transaction.atomic
def pay_service_bkash(booking, transaction_id, wallet_number="", simulated=True):
    _require_service_payment_due(booking)
    payment = Payment.objects.create(
        booking=booking, payer=booking.customer, payment_type=Payment.TYPE_SERVICE, method=Payment.METHOD_BKASH,
        amount=booking.agreed_price, transaction_id=transaction_id, bkash_number=mask_number(wallet_number),
        status=Payment.STATUS_AWAITING, is_simulated=simulated)
    booking.service_payment_method = Booking.METHOD_BKASH
    booking.payment_status = Booking.PAY_SERVICE_PENDING
    booking.save()
    return payment


# ---------- admin ----------
@transaction.atomic
def admin_verify_payment(payment):
    if payment.status != Payment.STATUS_AWAITING:
        return False
    payment.status = Payment.STATUS_VERIFIED
    payment.verified_at = timezone.now()
    payment.save()
    booking = payment.booking
    booking.payment_status = Booking.PAY_PAID
    booking.save()
    return True


def admin_release_earnings(payment):
    if payment.status != Payment.STATUS_VERIFIED or payment.booking.status != Booking.COMPLETED:
        return False
    payment.provider_released = True
    payment.released_at = timezone.now()
    payment.save()
    return True


def mask_number(number):
    number = (number or "").strip()
    if len(number) < 6:
        return number
    return number[:3] + "*" * (len(number) - 6) + number[-3:]
