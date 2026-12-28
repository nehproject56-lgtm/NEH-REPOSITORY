"""
Tests for the service provider module.
Run with:  python manage.py test tests.test_providers
"""
import io
import shutil
import tempfile
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import User
from bookings import workflow
from bookings.models import Booking, Message
from marketplace.models import ProviderDocument, ProviderProfile, ProviderService, ServiceCategory

from .test_neh import PASSWORD, BaseData

TEMP_FILES = tempfile.mkdtemp()


def png(name="photo.png"):
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "teal").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=TEMP_FILES + "/media", PRIVATE_MEDIA_ROOT=TEMP_FILES + "/private")
class ProviderData(BaseData):
    def setUp(self):
        self.login(self.provider.user)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_FILES, ignore_errors=True)

    def act(self, booking, action, **data):
        r = self.client.post(reverse("providers:booking_action", args=[booking.pk, action]), data)
        booking.refresh_from_db()
        return r

    def finished_job(self, price=1000):
        b = self.new_booking(price)
        workflow.provider_accept(b, self.provider)
        workflow.record_platform_fee(b, "SIMFEE")
        workflow.provider_mark_completed(b)
        workflow.customer_confirm_completion(b)
        return b

    def admin(self):
        return User.objects.create_superuser("boss@test.com", PASSWORD, full_name="Boss", phone="01700000000")


# ---------------------------------------------------------------- 1. Registration and account status
class RegistrationTests(ProviderData):
    data = {"full_name": "Jamal Uddin", "email": "jamal@test.com", "phone": "01812345678", "password1": PASSWORD,
            "password2": PASSWORD, "address": "House 3, Road 2", "location": "Mirpur 10", "skills": "5 years of wiring"}

    def setUp(self):
        pass  # visitor, not logged in

    def test_new_provider_is_pending_hidden_and_can_use_the_dashboard(self):
        r = self.client.post(reverse("providers:register"), {**self.data, "category": self.elec.pk})
        self.assertRedirects(r, reverse("accounts:verify_email"))
        profile = ProviderProfile.objects.get(user__email="jamal@test.com")
        self.assertEqual((profile.user.role, profile.status, profile.location, profile.skills),
                         ("provider", "pending", "Mirpur 10", "5 years of wiring"))
        self.assertEqual(list(profile.categories.all()), [self.elec])
        self.assertContains(self.client.get(reverse("providers:dashboard")), "Pending verification")
        self.assertNotContains(self.client.get(reverse("marketplace:services")), "Jamal Uddin")
        self.client.post(reverse("accounts:logout"))
        r = self.client.post(reverse("accounts:login"), {"username": "jamal@test.com", "password": PASSWORD})
        self.assertRedirects(r, reverse("providers:dashboard"))

    def test_validation(self):
        r = self.client.post(reverse("providers:register"), {"email": "cust@test.com", "password1": "a", "password2": "b"})
        for field in ["full_name", "email", "phone", "address", "location", "category", "skills", "password2"]:
            self.assertIn(field, r.context["form"].errors)

    def test_only_verified_status_is_public(self):
        url = reverse("marketplace:provider_detail", args=[self.provider.pk])
        for status, code in [("verified", 200), ("pending", 404), ("rejected", 404), ("suspended", 404)]:
            ProviderProfile.objects.filter(pk=self.provider.pk).update(status=status)
            self.assertEqual(self.client.get(url).status_code, code, status)

    def test_admin_actions_change_status(self):
        self.login(self.admin())
        for action, status in [("verify_providers", "verified"), ("reject_providers", "rejected"), ("suspend_providers", "suspended")]:
            self.client.post(reverse("admin:marketplace_providerprofile_changelist"),
                             {"action": action, "_selected_action": [self.unapproved.pk]})
            self.unapproved.refresh_from_db()
            self.assertEqual(self.unapproved.status, status)

    def test_customer_cannot_open_provider_pages(self):
        self.login(self.customer)
        for name in ["dashboard", "profile", "documents", "services", "bookings", "inbox", "earnings"]:
            self.assertRedirects(self.client.get(reverse(f"providers:{name}")), reverse("marketplace:home"))


# ---------------------------------------------------------------- 2. Profile, availability, documents
class ProfileTests(ProviderData):
    def test_edit_profile_updates_account_and_public_page(self):
        r = self.client.post(reverse("providers:profile_edit"), {
            "full_name": "Better Electric", "phone": "01799999999", "address": "New road", "location": "Banani",
            "service_area": "Banani, Gulshan", "experience_years": 8, "description": "Hello bio", "skills": "Rewiring",
            "headline": "", "photo": png()})
        self.assertRedirects(r, reverse("providers:profile"))
        self.provider.refresh_from_db()
        self.assertEqual((self.provider.user.full_name, self.provider.user.phone, self.provider.user.address),
                         ("Better Electric", "01799999999", "New road"))
        self.assertTrue(self.provider.photo)
        self.assertTrue(self.provider.is_verified)
        page = self.client.get(self.provider.get_absolute_url())
        for text in ["Better Electric", "Hello bio", "Rewiring", "Banani, Gulshan"]:
            self.assertContains(page, text)
        self.assertNotContains(page, "New road")  # home address is private

    def test_availability_is_shown_to_customers(self):
        self.client.post(reverse("providers:set_availability"), {"availability": "unavailable"})
        self.assertContains(self.client.get(self.provider.get_absolute_url()), "Unavailable")
        self.client.post(reverse("providers:set_availability"), {"availability": "wrong"})
        self.provider.refresh_from_db()
        self.assertEqual(self.provider.availability, "unavailable")

    def test_change_password(self):
        r = self.client.post(reverse("providers:change_password"), {
            "old_password": PASSWORD, "new_password1": "Newer#Pass789", "new_password2": "Newer#Pass789"})
        self.assertRedirects(r, reverse("providers:profile"))


class DocumentTests(ProviderData):
    def upload(self, file=None):
        self.client.post(reverse("providers:documents"), {"document_type": "nid", "file": file or png("nid.png")})
        return ProviderDocument.objects.first()

    def test_upload_waits_for_admin_and_file_is_private(self):
        document = self.upload()
        self.assertEqual(document.status, "pending")
        self.assertNotIn("media", document.file.path.replace(TEMP_FILES, "").split("/")[1])
        url = reverse("providers:document_file", args=[document.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        for user, code in [(self.customer, 404), (self.amb_provider.user, 404), (self.admin(), 200)]:
            self.login(user)
            self.assertEqual(self.client.get(url).status_code, code)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_fake_or_wrong_files_are_refused(self):
        for name, content in [("a.exe", b"MZ"), ("a.pdf", b"<script>"), ("a.png", b"not an image")]:
            self.assertIsNone(self.upload(SimpleUploadedFile(name, content)), name)
        self.assertIsNotNone(self.upload(SimpleUploadedFile("real.pdf", b"%PDF-1.4 test")))

    def test_replacement_needs_approval(self):
        old = self.upload()
        old.approve()
        # an approved document cannot simply be removed
        self.assertEqual(self.client.post(reverse("providers:document_delete", args=[old.pk])).status_code, 404)
        self.client.post(reverse("providers:document_replace", args=[old.pk]), {"file": png("new.png")})
        old.refresh_from_db()
        new = ProviderDocument.objects.get(replaces=old)
        self.assertEqual((old.status, new.status, new.document_type), ("approved", "pending", "nid"))
        self.login(self.admin())
        self.client.post(reverse("admin:marketplace_providerdocument_changelist"),
                         {"action": "approve_documents", "_selected_action": [new.pk]})
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual((old.status, new.status), ("replaced", "approved"))

    def test_admin_can_reject_with_a_note(self):
        document = self.upload()
        self.login(self.admin())
        self.client.post(reverse("admin:marketplace_providerdocument_change", args=[document.pk]),
                         {"status": "rejected", "admin_note": "Photo is not clear"})
        self.login(self.provider.user)
        self.assertContains(self.client.get(reverse("providers:documents")), "Photo is not clear")


# ---------------------------------------------------------------- 3. Services and prices
class ServiceTests(ProviderData):
    def data(self, **changes):
        return {"title": "Fan installation", "category": self.elec.pk, "description": "Ceiling fans", "price": "800",
                "price_unit": "per fan", "price_type": "negotiable", **changes}

    def test_add_edit_delete(self):
        self.assertRedirects(self.client.post(reverse("providers:service_add"), self.data(image=png())), reverse("providers:services"))
        service = ProviderService.objects.get(title="Fan installation")
        self.assertTrue(service.is_negotiable and service.image)
        page = self.client.get(self.provider.get_absolute_url())
        self.assertContains(page, "৳800")
        self.assertContains(page, "Negotiable")
        self.client.post(reverse("providers:service_edit", args=[service.pk]), self.data(price="950", price_type="fixed"))
        service.refresh_from_db()
        self.assertEqual((service.price, service.is_negotiable), (Decimal("950"), False))
        self.client.post(reverse("providers:service_delete", args=[service.pk]))
        self.assertFalse(ProviderService.objects.filter(pk=service.pk).exists())

    def test_validation(self):
        r = self.client.post(reverse("providers:service_add"), self.data(title="", price="0", price_type="x"))
        for field in ["title", "price", "price_type"]:
            self.assertIn(field, r.context["form"].errors)

    def test_cannot_touch_another_providers_service(self):
        other = self.amb_provider.services.first()
        for name in ["service_edit", "service_delete"]:
            self.assertEqual(self.client.post(reverse(f"providers:{name}", args=[other.pk]), self.data()).status_code, 404)

    def test_new_category_is_searchable_but_emergency_needs_admin(self):
        plumber = ServiceCategory.objects.create(name="Plumber", slug="plumber")
        self.client.post(reverse("providers:service_add"), self.data(category=plumber.pk))
        self.assertContains(self.client.get(reverse("marketplace:services"), {"category": "plumber"}), "Good Electric")
        r = self.client.post(reverse("providers:service_add"), self.data(category=self.amb.pk))
        self.assertIn("category", r.context["form"].errors)

    def test_old_booking_keeps_service_name_after_delete(self):
        b = self.new_booking()
        self.client.post(reverse("providers:service_delete", args=[self.service.pk]))
        b.refresh_from_db()
        self.assertEqual(b.service_name, "Wiring repair")


# ---------------------------------------------------------------- 4. Bookings and jobs
class ProviderBookingTests(ProviderData):
    def test_full_job_from_request_to_cash(self):
        b = self.new_booking(800)
        self.assertContains(self.client.get(reverse("providers:bookings")), b.reference)
        self.act(b, "propose", amount="1000", note="with parts")
        self.assertEqual(b.status, Booking.COUNTERED)
        workflow.customer_accept_counter(b)
        workflow.record_platform_fee(b, "SIM1")
        self.act(b, "start")
        self.assertEqual(b.status, Booking.IN_PROGRESS)
        self.act(b, "complete")
        self.assertEqual(b.status, Booking.PROVIDER_COMPLETED)
        workflow.customer_confirm_completion(b)
        self.act(b, "cash-received")
        self.assertEqual(b.payment_status, Booking.PAY_PAID)
        self.assertEqual(self.client.get(reverse("providers:booking_detail", args=[b.pk])).status_code, 200)

    def test_accept_reject_and_wrong_order(self):
        a, b = self.new_booking(), self.new_booking()
        self.act(a, "accept")
        self.act(b, "reject")
        self.assertEqual((a.status, b.status), (Booking.AWAITING_FEE, Booking.REJECTED))
        self.act(a, "start")  # fee is not paid yet
        self.assertEqual(a.status, Booking.AWAITING_FEE)

    def test_cannot_open_another_providers_booking(self):
        b = self.new_booking()
        self.login(self.amb_provider.user)
        self.assertEqual(self.client.get(reverse("providers:booking_detail", args=[b.pk])).status_code, 404)
        self.assertEqual(self.act(b, "accept").status_code, 404)

    def test_suspended_provider_cannot_accept(self):
        b = self.new_booking()
        ProviderProfile.objects.filter(pk=self.provider.pk).update(status="suspended")
        self.act(b, "accept")
        self.assertEqual(b.status, Booking.REQUESTED)

    def test_open_sos_only_for_verified_and_cannot_be_rejected(self):
        b = workflow.create_booking(self.customer, category=self.amb, service_location="Secret road", problem_description="sos", is_sos=True)
        self.login(self.amb_provider.user)
        self.act(b, "reject")
        self.assertEqual(b.status, Booking.REQUESTED)
        self.assertContains(self.client.get(reverse("providers:dashboard")), b.reference)
        ProviderProfile.objects.filter(pk=self.amb_provider.pk).update(status="pending")
        self.assertNotContains(self.client.get(reverse("providers:dashboard")), "Secret road")
        self.assertEqual(self.client.get(reverse("providers:booking_detail", args=[b.pk])).status_code, 404)

    def test_free_service_can_be_booked_without_any_fee(self):
        free = ProviderService.objects.create(provider=self.amb_provider, category=self.amb, title="Blood", price=0, is_negotiable=False)
        self.login(self.customer)
        self.client.post(reverse("bookings:booking_create", args=[self.amb_provider.pk]), {
            "service": free.pk, "service_location": "Dhanmondi", "preferred_date": date.today(), "preferred_time": "10:00",
            "problem_description": "Need O+", "offered_price": "0"})
        b = Booking.objects.get()
        self.login(self.amb_provider.user)
        self.act(b, "accept")
        self.assertEqual((b.status, b.platform_fee), (Booking.CONFIRMED, Decimal("0")))
        self.act(b, "complete")
        workflow.customer_confirm_completion(b)
        self.assertEqual(b.payment_status, Booking.PAY_PAID)


# ---------------------------------------------------------------- 5. Dashboard numbers, earnings, messages
class EarningsTests(ProviderData):
    def test_dashboard_numbers_and_payouts(self):
        self.new_booking()
        workflow.pay_service_cash(self.finished_job(500), "provider")
        payment = workflow.pay_service_bkash(self.finished_job(1000), "SIMB")
        r = self.client.get(reverse("providers:dashboard"))
        self.assertEqual(r.context["stats"], {"total": 3, "pending": 1, "accepted": 0, "active": 0, "completed": 2})
        self.assertEqual((r.context["earnings"]["total"], r.context["earnings"]["pending"]), (500, 1000))
        workflow.admin_verify_payment(payment)
        workflow.admin_release_earnings(payment)
        e = self.client.get(reverse("providers:earnings")).context["earnings"]
        self.assertEqual((e["total"], e["cash"], e["bkash"], e["pending"]), (1500, 500, 1000, 0))

    def test_other_providers_money_is_not_shown(self):
        workflow.pay_service_bkash(self.finished_job(), "SIMSECRET")
        self.login(self.amb_provider.user)
        self.assertNotContains(self.client.get(reverse("providers:earnings")), "SIMSECRET")


class ProviderMessageTests(ProviderData):
    def test_reply_to_customer(self):
        Message.objects.create(customer=self.customer, provider=self.provider, sender=self.customer, body="Are you free?")
        self.assertContains(self.client.get(reverse("providers:inbox")), "Are you free?")
        url = reverse("providers:conversation", args=[self.customer.pk])
        self.client.post(url, {"body": "Yes, at 5 PM"})
        self.assertContains(self.client.get(url + "?partial=1"), "Yes, at 5 PM")
        self.assertTrue(Message.objects.get(sender=self.customer).is_read)
        self.login(self.customer)
        self.assertContains(self.client.get(reverse("bookings:conversation", args=[self.provider.pk])), "Yes, at 5 PM")

    def test_cannot_write_to_a_stranger(self):
        self.assertEqual(self.client.get(reverse("providers:conversation", args=[self.other.pk])).status_code, 404)

    def test_can_write_to_a_customer_who_booked(self):
        self.new_booking()
        self.assertEqual(self.client.get(reverse("providers:conversation", args=[self.customer.pk])).status_code, 200)
