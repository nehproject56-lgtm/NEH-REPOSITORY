"""
Tests for every section of the NEH customer module (provider pages: see test_providers.py).
Run with:  python manage.py test tests
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import EmailOTP, User
from bookings import workflow
from bookings.models import Booking, Message, Payment, PriceNegotiation, Review
from marketplace.models import EmergencyContact, PlatformSettings, ProviderProfile, ProviderService, ServiceCategory

PASSWORD = "Strong#Pass123"


class BaseData(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.elec = ServiceCategory.objects.create(name="Electrician", slug="electrician", icon="lightning")
        cls.amb = ServiceCategory.objects.create(name="Ambulance", slug="ambulance", icon="truck", is_emergency=True)
        cls.customer = User.objects.create_user("cust@test.com", PASSWORD, full_name="Test Customer", phone="01711111111",
                                                address="Dhanmondi", latitude=23.746, longitude=90.374)
        cls.other = User.objects.create_user("other@test.com", PASSWORD, full_name="Other Customer", phone="01722222222")
        cls.provider = cls.make_provider("p1@test.com", "Good Electric", [cls.elec], approved=True,
                                         lat=23.75, lng=90.37)
        cls.unapproved = cls.make_provider("p2@test.com", "Hidden Shop", [cls.elec], approved=False)
        cls.amb_provider = cls.make_provider("p3@test.com", "Fast Ambulance", [cls.amb], approved=True)
        cls.service = ProviderService.objects.create(provider=cls.provider, category=cls.elec, title="Wiring repair",
                                                     price=Decimal("1000"), is_negotiable=True)
        ProviderService.objects.create(provider=cls.unapproved, category=cls.elec, title="X", price=100)
        ProviderService.objects.create(provider=cls.amb_provider, category=cls.amb, title="Trip", price=2000)
        EmergencyContact.objects.create(name="National Emergency", phone="999", category="All")
        PlatformSettings.objects.create(pk=1, fee_type="percent", fee_value=Decimal("5"), minimum_fee=Decimal("20"))

    @classmethod
    def make_provider(cls, email, name, cats, approved=True, lat=None, lng=None):
        u = User.objects.create_user(email, PASSWORD, full_name=name, phone="01733333333", role=User.ROLE_PROVIDER)
        p = ProviderProfile.objects.create(user=u, display_name=name, location="Dhaka",
                                           status=ProviderProfile.VERIFIED if approved else ProviderProfile.PENDING, latitude=lat, longitude=lng, phone="01733333333")
        p.categories.set(cats)
        return p

    def login(self, user=None):
        self.client.force_login(user or self.customer)

    def new_booking(self, price=800, customer=None):
        return workflow.create_booking(
            customer or self.customer, provider=self.provider, service=self.service, category=self.elec,
            service_location="Dhanmondi", problem_description="Switch sparking", offered_price=Decimal(price),
            preferred_date=date.today() + timedelta(days=1))


# ---------------------------------------------------------------- 1. Auth
class AuthTests(BaseData):
    def test_register_hashes_password_sends_otp_and_logs_in(self):
        r = self.client.post(reverse("accounts:register"), {
            "full_name": "Nusrat Jahan", "email": "New@Test.com", "phone": "01812345678", "address": "Mirpur 10",
            "password1": PASSWORD, "password2": PASSWORD})
        self.assertRedirects(r, reverse("accounts:verify_email"))
        u = User.objects.get(email="new@test.com")
        self.assertNotEqual(u.password, PASSWORD)
        self.assertTrue(u.check_password(PASSWORD))
        self.assertEqual(u.role, User.ROLE_CUSTOMER)
        self.assertEqual(len(mail.outbox), 1)
        code = EmailOTP.objects.get(user=u).code
        self.assertIn(code, mail.outbox[0].body)
        r = self.client.post(reverse("accounts:verify_email"), {"code": code})
        self.assertRedirects(r, reverse("bookings:dashboard"))
        u.refresh_from_db()
        self.assertTrue(u.email_verified)

    def test_register_validation(self):
        r = self.client.post(reverse("accounts:register"), {
            "full_name": "A", "email": "cust@test.com", "phone": "123", "address": "",
            "password1": "abc", "password2": "xyz"})
        form = r.context["form"]
        for f in ["full_name", "email", "phone", "address", "password2"]:
            self.assertIn(f, form.errors)

    def test_wrong_otp_rejected(self):
        self.login()
        EmailOTP.create_for(self.customer)
        r = self.client.post(reverse("accounts:verify_email"), {"code": "000000" if EmailOTP.objects.get().code != "000000" else "111111"})
        self.assertFormError(r.context["form"], "code", "This code is wrong or has expired.")

    def test_login_redirects_to_dashboard_and_logout(self):
        r = self.client.post(reverse("accounts:login"), {"username": "cust@test.com", "password": PASSWORD})
        self.assertRedirects(r, reverse("bookings:dashboard"))
        r = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(r, reverse("marketplace:home"))

    def test_bad_login(self):
        r = self.client.post(reverse("accounts:login"), {"username": "cust@test.com", "password": "nope"})
        self.assertContains(r, "Incorrect email or password")

    def test_password_reset_flow(self):
        self.client.post(reverse("accounts:password_reset"), {"email": "cust@test.com"})
        self.assertEqual(len(mail.outbox), 1)
        link = [line for line in mail.outbox[0].body.splitlines() if "/reset/" in line][0]
        path = link.split("testserver")[1]
        r = self.client.get(path, follow=True)
        r = self.client.post(r.redirect_chain[-1][0], {"new_password1": "Another#Pass456", "new_password2": "Another#Pass456"})
        self.assertRedirects(r, reverse("accounts:password_reset_complete"))
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password("Another#Pass456"))

    def test_dashboard_requires_login(self):
        r = self.client.get(reverse("bookings:dashboard"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r.url)

    @override_settings(EMAIL_OTP_REQUIRED=True)
    def test_unverified_login_goes_to_otp_when_required(self):
        r = self.client.post(reverse("accounts:login"), {"username": "cust@test.com", "password": PASSWORD})
        self.assertRedirects(r, reverse("accounts:verify_email"))

    def test_profile_update_and_password_change(self):
        self.login()
        r = self.client.post(reverse("accounts:profile"), {"p-full_name": "Renamed", "p-phone": "01799999999", "p-address": "Uttara"})
        self.assertRedirects(r, reverse("accounts:profile"))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.full_name, "Renamed")
        r = self.client.post(reverse("accounts:profile"), {"change_password": "1", "pw-old_password": PASSWORD,
                                                          "pw-new_password1": "Newer#Pass789", "pw-new_password2": "Newer#Pass789"})
        self.assertRedirects(r, reverse("accounts:profile"))
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password("Newer#Pass789"))


# ---------------------------------------------------------------- 2. Homepage, search, details
class MarketplaceTests(BaseData):
    def test_public_pages_load(self):
        for name in ["home", "services", "how_it_works", "emergency", "become_provider"]:
            self.assertEqual(self.client.get(reverse(f"marketplace:{name}")).status_code, 200, name)

    def test_home_content(self):
        r = self.client.get(reverse("marketplace:home"))
        self.assertContains(r, "Find Trusted Help in Your Neighborhood.")
        self.assertContains(r, "What service do you need?")

    def test_only_approved_providers_shown(self):
        r = self.client.get(reverse("marketplace:services"))
        self.assertContains(r, "Good Electric")
        self.assertNotContains(r, "Hidden Shop")
        self.assertEqual(self.client.get(reverse("marketplace:provider_detail", args=[self.unapproved.pk])).status_code, 404)

    def test_filters(self):
        url = reverse("marketplace:services")
        names = lambda r: [p.display_name for p in r.context["providers"]]
        self.assertEqual(names(self.client.get(url, {"category": "ambulance"})), ["Fast Ambulance"])
        self.assertEqual(sorted(names(self.client.get(url, {"verified": "1"}))), ["Fast Ambulance", "Good Electric"])
        self.assertEqual(names(self.client.get(url, {"q": "wiring"})), ["Good Electric"])
        self.assertEqual(names(self.client.get(url, {"location": "Chittagong"})), [])
        self.amb_provider.availability = "unavailable"
        self.amb_provider.save()
        self.assertNotIn("Fast Ambulance", names(self.client.get(url, {"availability": "available"})))
        self.assertEqual(names(self.client.get(url, {"availability": "unavailable"})), ["Fast Ambulance"])

    def test_rating_filter_and_nearest(self):
        b = self.new_booking()
        Review.objects.create(booking=b, customer=self.customer, provider=self.provider, rating=5)
        r = self.client.get(reverse("marketplace:services"), {"rating": "4.5"})
        self.assertEqual([p.display_name for p in r.context["providers"]], ["Good Electric"])
        r = self.client.get(reverse("marketplace:services"), {"lat": "23.746", "lng": "90.374", "sort": "nearest"})
        first = r.context["providers"][0]
        self.assertEqual(first.display_name, "Good Electric")
        self.assertIsNotNone(first.distance)
        self.assertIsNotNone(first.eta)

    def test_provider_detail(self):
        r = self.client.get(reverse("marketplace:provider_detail", args=[self.provider.pk]))
        self.assertContains(r, "Wiring repair")
        self.assertContains(r, "Book Now")
        self.assertContains(r, "Contact Provider")
        self.assertContains(r, "tel:01733333333")

    def test_emergency_page_separates_official_contacts(self):
        r = self.client.get(reverse("marketplace:emergency"))
        self.assertContains(r, "Official emergency numbers")
        self.assertContains(r, "tel:999")
        self.assertContains(r, "Fast Ambulance")


# ---------------------------------------------------------------- 3. Booking & negotiation
class BookingTests(BaseData):
    def test_create_booking_via_form(self):
        self.login()
        r = self.client.post(reverse("bookings:booking_create", args=[self.provider.pk]), {
            "service": self.service.pk, "service_location": "House 1, Dhanmondi", "preferred_date": date.today() + timedelta(days=1),
            "preferred_time": "10:30", "problem_description": "Fan not working", "offered_price": "900",
            "additional_instructions": "Call first"})
        b = Booking.objects.get()
        self.assertRedirects(r, b.get_absolute_url())
        self.assertEqual(b.status, Booking.REQUESTED)
        self.assertEqual(b.negotiations.get().amount, Decimal("900"))
        self.assertContains(self.client.get(reverse("bookings:my_bookings")), b.reference)

    def test_booking_form_validation(self):
        self.login()
        r = self.client.post(reverse("bookings:booking_create", args=[self.provider.pk]), {
            "service": self.service.pk, "service_location": "", "preferred_date": date.today() - timedelta(days=1),
            "preferred_time": "", "problem_description": "", "offered_price": "-5"})
        for f in ["service_location", "preferred_date", "preferred_time", "problem_description", "offered_price"]:
            self.assertIn(f, r.context["form"].errors)
        self.assertFalse(Booking.objects.exists())

    def test_cannot_book_unapproved_provider(self):
        self.login()
        self.assertEqual(self.client.get(reverse("bookings:booking_create", args=[self.unapproved.pk])).status_code, 404)

    def test_provider_accepts_offer(self):
        b = self.new_booking(1000)
        workflow.provider_accept(b, self.provider)
        self.assertEqual(b.status, Booking.AWAITING_FEE)
        self.assertEqual(b.agreed_price, Decimal("1000"))
        self.assertEqual(b.platform_fee, Decimal("50"))  # 5% of 1000

    def test_provider_rejects(self):
        b = self.new_booking()
        workflow.provider_reject(b)
        self.assertEqual(b.status, Booking.REJECTED)

    def test_counter_offer_accept_by_customer(self):
        self.login()
        b = self.new_booking(800)
        workflow.provider_propose(b, self.provider, Decimal("1000"), "parts included")
        r = self.client.get(b.get_absolute_url())
        self.assertContains(r, "The provider proposed a new price")
        self.client.post(reverse("bookings:accept_counter", args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, Booking.AWAITING_FEE)
        self.assertEqual(b.agreed_price, Decimal("1000"))
        self.assertEqual(b.negotiations.filter(status=PriceNegotiation.ACCEPTED).count(), 1)

    def test_counter_offer_reject_with_new_offer_then_reject_closes(self):
        self.login()
        b = self.new_booking(800)
        workflow.provider_propose(b, self.provider, Decimal("1200"))
        self.client.post(reverse("bookings:reject_counter", args=[b.pk]), {"new_offer": "950"})
        b.refresh_from_db()
        self.assertEqual(b.status, Booking.REQUESTED)
        self.assertEqual(b.negotiations.count(), 3)
        workflow.provider_propose(b, self.provider, Decimal("1100"))
        self.client.post(reverse("bookings:reject_counter", args=[b.pk]), {"new_offer": ""})
        b.refresh_from_db()
        self.assertEqual(b.status, Booking.CANCELLED)

    def test_cancel_only_when_eligible(self):
        self.login()
        b = self.new_booking()
        self.client.post(reverse("bookings:cancel_booking", args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, Booking.CANCELLED)
        b2 = self.new_booking()
        workflow.provider_accept(b2, self.provider)
        workflow.record_platform_fee(b2, "SIM1")
        self.client.post(reverse("bookings:cancel_booking", args=[b2.pk]))
        b2.refresh_from_db()
        self.assertEqual(b2.status, Booking.CONFIRMED)

    def test_invalid_transition_raises(self):
        b = self.new_booking()
        with self.assertRaises(workflow.WorkflowError):
            workflow.customer_confirm_completion(b)


# ---------------------------------------------------------------- 4. Payments
class PaymentTests(BaseData):
    def agreed(self, price=1000):
        b = self.new_booking(price)
        workflow.provider_accept(b, self.provider)
        return b

    def test_fee_is_admin_configurable(self):
        s = PlatformSettings.load()
        self.assertEqual(s.calculate_fee(1000), Decimal("50"))
        self.assertEqual(s.calculate_fee(100), Decimal("20"))  # minimum fee
        s.fee_type, s.fee_value = "fixed", Decimal("75")
        s.save()
        self.assertEqual(PlatformSettings.load().calculate_fee(1000), Decimal("75"))

    def test_simulated_platform_fee_payment(self):
        self.login()
        b = self.agreed()
        r = self.client.get(reverse("bookings:pay_fee", args=[b.pk]))
        self.assertContains(r, "SIMULATED bKash payment")
        r = self.client.post(reverse("bookings:pay_fee", args=[b.pk]), {"wallet_number": "01711111111", "pin": "12345"})
        self.assertRedirects(r, b.get_absolute_url())
        b.refresh_from_db()
        self.assertEqual(b.status, Booking.CONFIRMED)
        self.assertEqual(b.payment_status, Booking.PAY_FEE_PAID)
        p = Payment.objects.get()
        self.assertEqual((p.payment_type, p.amount, p.status, p.is_simulated), ("platform_fee", Decimal("50"), "success", True))
        self.assertTrue(p.transaction_id.startswith("SIM"))
        self.assertIn("*", p.bkash_number)

    def test_fee_form_validation(self):
        self.login()
        b = self.agreed()
        r = self.client.post(reverse("bookings:pay_fee", args=[b.pk]), {"wallet_number": "123", "pin": "ab"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Payment.objects.exists())

    def full_service(self):
        b = self.agreed()
        workflow.record_platform_fee(b, "SIMFEE")
        workflow.provider_start(b)
        workflow.provider_mark_completed(b)
        return b

    def test_completion_then_cash_payment(self):
        self.login()
        b = self.full_service()
        r = self.client.post(reverse("bookings:confirm_completion", args=[b.pk]))
        self.assertRedirects(r, reverse("bookings:pay_service", args=[b.pk]))
        self.client.post(reverse("bookings:pay_service", args=[b.pk]), {"method": "cash"})
        b.refresh_from_db()
        self.assertEqual(b.payment_status, Booking.PAY_PAID)
        self.assertEqual(b.payments.count(), 2)  # fee and service are separate
        svc = b.payments.get(payment_type="service")
        self.assertEqual((svc.amount, svc.method, svc.is_simulated), (Decimal("1000"), "cash", False))

    def test_bkash_service_payment_needs_admin_verification(self):
        self.login()
        b = self.full_service()
        workflow.customer_confirm_completion(b)
        self.client.post(reverse("bookings:pay_service", args=[b.pk]), {"method": "bkash", "wallet_number": "01711111111", "pin": "12345"})
        b.refresh_from_db()
        self.assertEqual(b.payment_status, Booking.PAY_SERVICE_PENDING)
        p = b.payments.get(payment_type="service")
        self.assertEqual(p.status, Payment.STATUS_AWAITING)
        self.assertFalse(workflow.admin_release_earnings(p))  # not verified yet
        self.assertTrue(workflow.admin_verify_payment(p))
        self.assertTrue(workflow.admin_release_earnings(p))
        b.refresh_from_db()
        self.assertEqual(b.payment_status, Booking.PAY_PAID)

    def test_cannot_pay_service_before_completion(self):
        b = self.agreed()
        with self.assertRaises(workflow.WorkflowError):
            workflow.pay_service_cash(b)

    def test_payment_history_and_receipt(self):
        self.login()
        b = self.agreed()
        p = workflow.record_platform_fee(b, "SIMABC")
        r = self.client.get(reverse("bookings:payment_history"))
        self.assertContains(r, "SIMABC")
        self.assertContains(r, "SIMULATED")
        r = self.client.get(reverse("bookings:receipt", args=[p.pk]))
        self.assertContains(r, "NOT A REAL TRANSACTION")


# ---------------------------------------------------------------- 5. Privacy
class PrivacyTests(BaseData):
    def test_customer_cannot_see_others_booking_or_payment(self):
        b = self.new_booking(customer=self.other)
        workflow.provider_accept(b, self.provider)
        p = workflow.record_platform_fee(b, "SIMX")
        self.login(self.customer)
        for url in [b.get_absolute_url(), reverse("bookings:pay_fee", args=[b.pk]), reverse("bookings:receipt", args=[p.pk]),
                    reverse("bookings:review_form", args=[b.pk])]:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        for name in ["cancel_booking", "accept_counter", "confirm_completion"]:
            self.assertEqual(self.client.post(reverse(f"bookings:{name}", args=[b.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("bookings:my_bookings")), b.reference)
        self.assertNotContains(self.client.get(reverse("bookings:payment_history")), "SIMX")

    def test_messages_are_private(self):
        Message.objects.create(customer=self.other, provider=self.provider, sender=self.other, body="secret text")
        self.login()
        self.assertNotContains(self.client.get(reverse("bookings:conversation", args=[self.provider.pk])), "secret text")

    def test_provider_cannot_open_customer_pages(self):
        self.login(self.provider.user)
        r = self.client.get(reverse("bookings:dashboard"))
        self.assertRedirects(r, reverse("providers:dashboard"))


# ---------------------------------------------------------------- 6. Messages
class MessageTests(BaseData):
    def test_send_and_receive(self):
        self.login()
        url = reverse("bookings:conversation", args=[self.provider.pk])
        self.client.post(url, {"body": "Hello, are you free today?"})
        self.assertEqual(Message.objects.get().sender, self.customer)
        Message.objects.create(customer=self.customer, provider=self.provider, sender=self.provider.user, body="Yes at 5pm")
        r = self.client.get(url + "?partial=1")
        self.assertContains(r, "Yes at 5pm")
        self.assertContains(r, "Hello, are you free today?")
        self.assertContains(self.client.get(reverse("bookings:inbox")), "Good Electric")

    def test_empty_message_rejected(self):
        self.login()
        self.client.post(reverse("bookings:conversation", args=[self.provider.pk]), {"body": "   "})
        self.assertFalse(Message.objects.exists())


# ---------------------------------------------------------------- 7. Reviews
class ReviewTests(BaseData):
    def completed(self):
        b = self.new_booking(1000)
        workflow.provider_accept(b, self.provider)
        workflow.record_platform_fee(b, "S")
        workflow.provider_mark_completed(b)
        workflow.customer_confirm_completion(b)
        return b

    def test_cannot_review_incomplete_booking(self):
        self.login()
        b = self.new_booking()
        self.client.post(reverse("bookings:review_form", args=[b.pk]), {"rating": 5, "comment": "x"})
        self.assertFalse(Review.objects.exists())

    def test_review_create_edit_and_show_on_profile(self):
        self.login()
        b = self.completed()
        self.client.post(reverse("bookings:review_form", args=[b.pk]), {"rating": 4, "comment": "Good job"})
        self.assertEqual(Review.objects.get().rating, 4)
        self.client.post(reverse("bookings:review_form", args=[b.pk]), {"rating": 5, "comment": "Great job"})
        self.assertEqual(Review.objects.count(), 1)
        self.assertEqual(Review.objects.get().rating, 5)
        r = self.client.get(reverse("marketplace:provider_detail", args=[self.provider.pk]))
        self.assertContains(r, "Great job")
        self.assertEqual(self.provider.avg_rating, 5)

    def test_rating_range(self):
        self.login()
        b = self.completed()
        self.client.post(reverse("bookings:review_form", args=[b.pk]), {"rating": 9})
        self.assertFalse(Review.objects.exists())


# ---------------------------------------------------------------- 8. SOS
class SOSTests(BaseData):
    def test_sos_is_high_priority_and_free_fee(self):
        self.login()
        r = self.client.post(reverse("bookings:sos_create"), {"category": self.amb.pk, "service_location": "Road 7",
                                                               "contact_phone": "01711111111"})
        b = Booking.objects.get()
        self.assertRedirects(r, b.get_absolute_url())
        self.assertTrue(b.is_sos)
        self.assertEqual(b.priority, Booking.PRIORITY_HIGH)
        self.assertIsNone(b.provider)
        # Emergency provider in the same category sees and takes it
        self.client.force_login(self.amb_provider.user)
        self.assertContains(self.client.get(reverse("providers:dashboard")), b.reference)
        self.client.post(reverse("providers:booking_action", args=[b.pk, "propose"]), {"amount": "2000"})
        b.refresh_from_db()
        self.assertEqual(b.provider, self.amb_provider)
        workflow.customer_accept_counter(b)
        self.assertEqual(b.status, Booking.CONFIRMED)  # SOS fee is 0 -> confirmed at once
        self.assertEqual(b.platform_fee, Decimal("0"))

    def test_sos_listed_first(self):
        self.new_booking()
        workflow.create_booking(self.customer, category=self.amb, service_location="x", problem_description="sos",
                                is_sos=True, priority=Booking.PRIORITY_HIGH)
        self.assertTrue(Booking.objects.filter(customer=self.customer).first().is_sos)

    def test_other_provider_category_cannot_take_sos(self):
        b = workflow.create_booking(self.customer, category=self.amb, service_location="x", problem_description="sos", is_sos=True)
        self.client.force_login(self.provider.user)  # electrician
        r = self.client.post(reverse("providers:booking_action", args=[b.pk, "propose"]), {"amount": "100"})
        self.assertEqual(r.status_code, 404)


# ---------------------------------------------------------------- 9. Dashboard
class DashboardTests(BaseData):
    def test_counts(self):
        self.login()
        self.new_booking()
        b = self.new_booking()
        workflow.provider_accept(b, self.provider)
        workflow.record_platform_fee(b, "S")
        r = self.client.get(reverse("bookings:dashboard"))
        self.assertEqual(r.context["stats"], {"total": 2, "pending": 1, "active": 1, "completed": 0})
        for name in ["my_bookings", "payment_history", "reviews", "inbox"]:
            self.assertEqual(self.client.get(reverse(f"bookings:{name}")).status_code, 200)

    def test_full_customer_journey_through_provider_dashboard(self):
        """Register -> book -> provider counters -> accept -> pay fee -> provider completes -> confirm -> pay cash -> review."""
        self.client.post(reverse("accounts:register"), {
            "full_name": "Journey User", "email": "j@test.com", "phone": "01855555555", "address": "Banani",
            "password1": PASSWORD, "password2": PASSWORD})
        self.client.post(reverse("bookings:booking_create", args=[self.provider.pk]), {
            "service": self.service.pk, "service_location": "Banani", "preferred_date": date.today(),
            "preferred_time": "09:00", "problem_description": "No power", "offered_price": "700"})
        b = Booking.objects.get(customer__email="j@test.com")
        customer_client = self.client
        provider_client = self.client_class()
        provider_client.force_login(self.provider.user)
        provider_client.post(reverse("providers:booking_action", args=[b.pk, "propose"]), {"amount": "900", "note": "parts"})
        customer_client.post(reverse("bookings:accept_counter", args=[b.pk]))
        customer_client.post(reverse("bookings:pay_fee", args=[b.pk]), {"wallet_number": "01855555555", "pin": "11111"})
        provider_client.post(reverse("providers:booking_action", args=[b.pk, "start"]))
        provider_client.post(reverse("providers:booking_action", args=[b.pk, "complete"]))
        customer_client.post(reverse("bookings:confirm_completion", args=[b.pk]))
        customer_client.post(reverse("bookings:pay_service", args=[b.pk]), {"method": "cash"})
        customer_client.post(reverse("bookings:review_form", args=[b.pk]), {"rating": 5, "comment": "Perfect"})
        b.refresh_from_db()
        self.assertEqual((b.status, b.payment_status, b.agreed_price, b.platform_fee),
                         (Booking.COMPLETED, Booking.PAY_PAID, Decimal("900"), Decimal("45")))
        self.assertEqual(b.payments.count(), 2)
        self.assertEqual(b.review.rating, 5)
