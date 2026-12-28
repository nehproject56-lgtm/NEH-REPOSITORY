"""
python manage.py seed_demo

Creates sample categories, providers, emergency contacts, a demo customer with bookings
in different states, and an admin account. Safe to run again (use --reset to start fresh).
"""
import io
import random
from datetime import time, timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from accounts.models import User
from bookings import workflow
from bookings.models import Booking, Message, Payment, PriceNegotiation, Review
from marketplace.models import (EmergencyContact, PlatformSettings, ProviderDocument, ProviderProfile, ProviderService,
                                ServiceCategory)

CATEGORIES = [
    # name, slug, icon, emergency, description
    ("Electrician", "electrician", "lightning-charge", False, "Wiring, switches, fans, short circuits and power issues."),
    ("Plumber", "plumber", "droplet", False, "Leaks, pipe bursts, taps, water pumps and bathroom fittings."),
    ("AC Repair", "ac-repair", "snow", False, "AC servicing, gas refill, cooling problems and installation."),
    ("Refrigerator Repair", "refrigerator-repair", "box", False, "Fridge not cooling, compressor and gas issues."),
    ("Appliance Repair", "appliance-repair", "plug", False, "Washing machine, oven, blender and other home appliances."),
    ("Computer Technician", "computer-technician", "pc-display", False, "PC / laptop repair, Windows, Wi-Fi and network setup."),
    ("CCTV Technician", "cctv-technician", "camera-video", False, "CCTV camera installation, DVR setup and maintenance."),
    ("Nurse", "nurse", "heart-pulse", True, "Home nursing, injections, dressing and elderly care."),
    ("Blood Donor", "blood-donor", "droplet-half", True, "Voluntary blood donors in your neighborhood."),
    ("Ambulance", "ambulance", "truck-front", True, "Private ambulance with AC / oxygen support."),
    ("Pharmacy", "pharmacy", "capsule", True, "Medicine home delivery, 24-hour pharmacies."),
]
# Police / Fire Service are official services -> EmergencyContact (not marketplace)

AREAS = {
    "Mirpur 10": (23.8069, 90.3687), "Dhanmondi": (23.7461, 90.3742), "Mohammadpur": (23.7662, 90.3589),
    "Uttara": (23.8759, 90.3795), "Gulshan": (23.7925, 90.4078), "Banani": (23.7937, 90.4066),
    "Bashundhara R/A": (23.8193, 90.4526), "Badda": (23.7806, 90.4265), "Farmgate": (23.7578, 90.3897),
    "Motijheel": (23.7330, 90.4172), "Rampura": (23.7612, 90.4208), "Malibagh": (23.7485, 90.4134),
}

PROVIDERS = [
    # name, categories, area, years, availability, featured, headline, services[(title, cat, price, negotiable, unit)]
    ("Rahim Electric Works", ["electrician"], "Mirpur 10", 9, "available", True, "Licensed electrician for homes and shops",
     [("Wiring & switch repair", "electrician", 500, True, "per visit"), ("Ceiling fan installation", "electrician", 400, True, "per fan"), ("Full flat rewiring", "electrician", 8000, True, "per flat")]),
    ("Karim Plumbing Service", ["plumber"], "Dhanmondi", 12, "available", True, "Fast leak repair, 7 days a week",
     [("Pipe leak repair", "plumber", 600, True, "per visit"), ("Water pump repair", "plumber", 1200, True, "per job"), ("Bathroom fitting", "plumber", 1500, False, "per set")]),
    ("CoolBreeze AC Care", ["ac-repair"], "Uttara", 7, "unavailable", True, "AC servicing and gas refill specialists",
     [("AC general servicing", "ac-repair", 1000, True, "per unit"), ("AC gas refill", "ac-repair", 2500, True, "per unit"), ("AC installation", "ac-repair", 3000, False, "per unit")]),
    ("Frost Fix Refrigeration", ["refrigerator-repair", "appliance-repair"], "Mohammadpur", 10, "available", False, "Fridge & freezer repair at your home",
     [("Fridge cooling problem", "refrigerator-repair", 800, True, "per visit"), ("Compressor replacement", "refrigerator-repair", 5500, True, "per job")]),
    ("HomeFix Appliance Center", ["appliance-repair"], "Badda", 6, "available", False, "Washing machine, oven & small appliances",
     [("Washing machine repair", "appliance-repair", 900, True, "per visit"), ("Microwave oven repair", "appliance-repair", 700, True, "per visit")]),
    ("TechMate Computer Solutions", ["computer-technician"], "Farmgate", 8, "available", True, "Laptop/PC repair and home Wi-Fi setup",
     [("Windows install & setup", "computer-technician", 800, True, "per device"), ("Wi-Fi router setup", "computer-technician", 500, True, "per visit"), ("Laptop hardware repair", "computer-technician", 1500, True, "per job")]),
    ("SecureEye CCTV", ["cctv-technician"], "Gulshan", 5, "unavailable", False, "CCTV installation for homes & offices",
     [("4-camera CCTV installation", "cctv-technician", 4000, True, "labour"), ("CCTV maintenance", "cctv-technician", 1000, True, "per visit")]),
    ("Sultana Akter, RN", ["nurse"], "Dhanmondi", 11, "available", True, "Registered nurse for home care",
     [("Home nursing (8 hours)", "nurse", 1500, True, "per shift"), ("Injection / dressing", "nurse", 400, False, "per visit")]),
    ("Tanvir Hossain (O+)", ["blood-donor"], "Mirpur 10", 0, "available", False, "Voluntary O+ blood donor",
     [("Blood donation (O+)", "blood-donor", 0, False, "voluntary")]),
    ("LifeLine Ambulance", ["ambulance"], "Mohammadpur", 6, "available", True, "24/7 AC ambulance with oxygen",
     [("AC ambulance (inside Dhaka)", "ambulance", 2500, True, "per trip"), ("ICU ambulance", "ambulance", 8000, True, "per trip")]),
    ("CityCare Ambulance", ["ambulance"], "Uttara", 4, "unavailable", False, "Non-AC & AC ambulance service",
     [("Non-AC ambulance", "ambulance", 1500, True, "per trip")]),
    ("Shafiq Electric & Appliance", ["electrician", "appliance-repair"], "Rampura", 15, "available", False, "Electrician with 15 years experience",
     [("Electrical fault finding", "electrician", 450, True, "per visit"), ("IPS installation", "electrician", 1200, True, "per job")]),
    ("Nabila Rahman, Nurse", ["nurse"], "Bashundhara R/A", 6, "unavailable", False, "Elderly & post-operative care",
     [("Elderly care (12 hours)", "nurse", 2000, True, "per shift")]),
    ("Lazz Pharma Home Delivery", ["pharmacy"], "Banani", 9, "available", False, "24-hour pharmacy with home delivery",
     [("Medicine home delivery", "pharmacy", 60, False, "delivery charge")]),
    ("Babul Plumber", ["plumber"], "Malibagh", 20, "available", False, "Experienced local plumber",
     [("Tap / basin repair", "plumber", 350, True, "per visit"), ("Drain cleaning", "plumber", 800, True, "per job")]),
    ("Digital Care IT", ["computer-technician", "cctv-technician"], "Motijheel", 7, "available", False, "Office IT support & CCTV",
     [("Office network setup", "computer-technician", 3000, True, "per job"), ("CCTV DVR configuration", "cctv-technician", 800, True, "per visit")]),
    # Not verified yet: must NOT appear for customers
    ("Unapproved Repair Shop", ["electrician", "plumber"], "Badda", 2, "available", False, "Waiting for admin approval",
     [("General repair", "electrician", 300, True, "per visit")]),
]

EMERGENCY_CONTACTS = [
    # Official public numbers in Bangladesh. Please re-check before a live demo; admins can edit them in /admin/.
    ("National Emergency Service", "999", "Police / Fire / Ambulance", "telephone-fill", "Free 24/7 line for police, fire service and ambulance"),
    ("Fire Service & Civil Defence", "16163", "Fire Service", "fire", "Fire Service hotline"),
    ("Police (through 999)", "999", "Police", "shield-shaded", "Call 999 and ask for police"),
    ("Health Hotline (Shastho Batayon)", "16263", "Health advice", "hospital", "Government health information & doctor advice"),
    ("National Helpline for Women & Children", "109", "Women & Children", "people", "Violence against women & children"),
    ("Child Helpline", "1098", "Children", "emoji-smile", "Support for children at risk"),
    ("Government Information Service", "333", "Information", "info-circle", "Government information & services"),
]

PALETTE = ["#17365D", "#159A91", "#2E5C8A", "#0E7C74", "#C27A1E", "#4B5D73", "#1F6F8B", "#7A4E9C"]


def _font(size):
    for path in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
                 "C:/Windows/Fonts/arialbd.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def avatar_png(name, color):
    """Simple placeholder profile picture with initials."""
    size = 256
    img = Image.new("RGB", (size, size), color)
    d = ImageDraw.Draw(img)
    d.ellipse((-60, 150, 140, 350), fill=tuple(min(255, int(color[i:i + 2], 16) + 25) for i in (1, 3, 5)))
    initials = "".join(w[0] for w in name.replace(",", "").split()[:2]).upper()
    font = _font(96)
    box = d.textbbox((0, 0), initials, font=font)
    d.text(((size - (box[2] - box[0])) / 2 - box[0], (size - (box[3] - box[1])) / 2 - box[1]), initials, fill="white", font=font)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return ContentFile(buf.getvalue())


def sample_document_png(name):
    """A picture that is clearly a sample, not a real NID."""
    img = Image.new("RGB", (640, 400), "#EEF1F5")
    d = ImageDraw.Draw(img)
    d.text((40, 40), "SAMPLE DOCUMENT", fill="#B42318", font=_font(40))
    d.text((40, 120), "Demo file for the NEH project.", fill="#263238", font=_font(24))
    d.text((40, 160), "This is not a real identity card.", fill="#263238", font=_font(24))
    d.text((40, 240), name, fill="#17365D", font=_font(30))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return ContentFile(buf.getvalue())


class Command(BaseCommand):
    help = "Load sample data for the NEH demo"

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing demo data first")

    def handle(self, *args, **opts):
        random.seed(7)
        if opts["reset"]:
            Booking.objects.all().delete()
            Message.objects.all().delete()
            ProviderProfile.objects.all().delete()
            User.objects.filter(is_superuser=False).delete()
            ServiceCategory.objects.all().delete()
            EmergencyContact.objects.all().delete()

        PlatformSettings.load()
        cats = {}
        for i, (name, slug, icon, emergency, desc) in enumerate(CATEGORIES):
            cats[slug], _ = ServiceCategory.objects.update_or_create(
                slug=slug, defaults=dict(name=name, icon=icon, is_emergency=emergency, description=desc, order=i, is_popular=slug != "pharmacy"))

        for i, (name, phone, cat, icon, desc) in enumerate(EMERGENCY_CONTACTS):
            EmergencyContact.objects.update_or_create(name=name, defaults=dict(phone=phone, category=cat, icon=icon, description=desc, order=i))

        if not User.objects.filter(email="admin@neh.test").exists():
            User.objects.create_superuser("admin@neh.test", "Admin@1234", full_name="NEH Admin", phone="01700000000")

        providers = {}
        for idx, (name, pcats, area, years, avail, featured, headline, services) in enumerate(PROVIDERS):
            email = f"provider{idx + 1}@neh.test"
            user, created = User.objects.get_or_create(email=email, defaults=dict(
                full_name=name, phone=f"0171{idx + 1:07d}", role=User.ROLE_PROVIDER, email_verified=True, address=area))
            if created:
                user.set_password("Provider@1234")
                user.save()
            lat, lng = AREAS[area]
            lat += random.uniform(-0.006, 0.006)
            lng += random.uniform(-0.006, 0.006)
            verified = not name.startswith("Unapproved")
            profile, _ = ProviderProfile.objects.update_or_create(user=user, defaults=dict(
                display_name=name, headline=headline, experience_years=years, location=f"{area}, Dhaka",
                service_area=f"{area} and nearby areas (about 5 km)", latitude=lat, longitude=lng,
                phone=user.phone, status=ProviderProfile.VERIFIED if verified else ProviderProfile.PENDING, is_featured=featured, availability=avail,
                skills=f"{', '.join(service[0] for service in services)}." + (f"\n{years} years of practical work in {area}." if years else ""),
                description=(f"{headline}. Serving {area} and nearby neighborhoods for {years}+ years. "
                             "Honest pricing, tools carried, clean work and on-time arrival.") if years else
                            f"{headline}. Registered with NEH to help neighbors in emergencies. Please call first."))
            if not profile.photo:
                profile.photo.save(f"provider_{idx + 1}.png", avatar_png(name, PALETTE[idx % len(PALETTE)]), save=True)
            profile.categories.set([cats[c] for c in pcats])
            profile.services.all().delete()
            for title, cslug, price, nego, unit in services:
                ProviderService.objects.create(provider=profile, category=cats[cslug], title=title, price=Decimal(price),
                                               is_negotiable=nego, price_unit=unit, description=f"{title} by {name}.")
            if not profile.documents.exists():
                nid = ProviderDocument(provider=profile, document_type=ProviderDocument.NID, title="Sample NID")
                nid.file.save("nid.png", sample_document_png(name), save=True)
                if verified:
                    nid.approve()
            providers[name] = profile

        self._reviews(providers)
        self._demo_customer(providers)
        self.stdout.write(self.style.SUCCESS(
            "Demo data ready.\n  Customer: customer@neh.test / Demo@1234\n  Provider: provider1@neh.test / Provider@1234 (Rahim Electric Works)\n"
            "  Admin:    admin@neh.test / Admin@1234  (/admin/)"))

    def _make_customer(self, email, name, phone, area):
        lat, lng = AREAS[area]
        user, created = User.objects.get_or_create(email=email, defaults=dict(
            full_name=name, phone=phone, address=f"{area}, Dhaka", latitude=lat, longitude=lng, email_verified=True))
        if created:
            user.set_password("Demo@1234")
            user.save()
        return user

    def _completed_booking(self, customer, provider, price, days_ago, rating, comment):
        service = provider.services.first()
        b = workflow.create_booking(customer, provider=provider, service=service, category=service.category,
                                    service_location=customer.address, problem_description="Sample completed job",
                                    offered_price=Decimal(price), preferred_date=timezone.localdate() - timedelta(days=days_ago),
                                    preferred_time=time(10, 0), contact_phone=customer.phone)
        workflow.provider_accept(b, provider)
        workflow.record_platform_fee(b, workflow.simulated_transaction_id(), customer.phone)
        workflow.provider_mark_completed(b)
        workflow.customer_confirm_completion(b)
        workflow.pay_service_cash(b, "provider")
        Booking.objects.filter(pk=b.pk).update(created_at=timezone.now() - timedelta(days=days_ago),
                                               completed_at=timezone.now() - timedelta(days=days_ago))
        Review.objects.create(booking=b, customer=customer, provider=provider, rating=rating, comment=comment)
        return b

    def _reviews(self, providers):
        if Review.objects.exists():
            return
        neighbors = [self._make_customer(f"neighbor{i}@neh.test", n, f"0181{i:07d}", a) for i, (n, a) in enumerate([
            ("Farhana Islam", "Dhanmondi"), ("Mahmud Hasan", "Mirpur 10"), ("Shirin Akter", "Uttara"),
            ("Arif Chowdhury", "Gulshan"), ("Rumana Kabir", "Mohammadpur")], start=1)]
        comments = {5: ["Excellent work, came on time and fixed everything.", "Very professional and polite. Highly recommended!",
                        "Quick response even late at night. Thank you!"],
                    4: ["Good service, price was fair after negotiation.", "Did the job well, arrived 20 minutes late."],
                    3: ["Work was okay but took longer than expected."]}
        for i, p in enumerate(providers.values()):
            if p.display_name.startswith("Unapproved") or p.services.first().price == 0:
                continue
            for j in range(random.randint(1, 4)):
                rating = random.choice([5, 5, 5, 4, 4, 3]) if i % 4 else random.choice([5, 4])
                self._completed_booking(neighbors[(i + j) % len(neighbors)], p, p.services.first().price,
                                        random.randint(5, 60), rating, random.choice(comments[rating]))

    def _demo_customer(self, providers):
        c = self._make_customer("customer@neh.test", "Nusrat Jahan", "01712345678", "Dhanmondi")
        c.address = "House 12, Road 7, Dhanmondi, Dhaka"
        c.save()
        if Booking.objects.filter(customer=c).exists():
            return
        today = timezone.localdate()

        def new(provider_name, offer, days, problem, svc=0):
            p = providers[provider_name]
            s = list(p.services.all())[svc]
            return workflow.create_booking(c, provider=p, service=s, category=s.category, service_location=c.address,
                                           latitude=c.latitude, longitude=c.longitude, problem_description=problem,
                                           offered_price=Decimal(offer), preferred_date=today + timedelta(days=days),
                                           preferred_time=time(11, 0), contact_phone=c.phone)

        # 1. Waiting for provider
        new("TechMate Computer Solutions", 700, 2, "Laptop is very slow, need Windows reinstall and antivirus.")
        # 2. Provider proposed another price
        b = new("CoolBreeze AC Care", 800, 3, "Bedroom AC not cooling. Needs servicing.")
        workflow.provider_propose(b, b.provider, 1000, "Includes cleaning of indoor and outdoor units")
        # 3. Price agreed -> pay fee
        b = new("Karim Plumbing Service", 500, 1, "Kitchen sink pipe leaking under the cabinet.")
        workflow.provider_accept(b, b.provider)
        # 4. Confirmed + in progress
        b = new("Rahim Electric Works", 1000, 0, "Two switch boards sparking, need replacement.", svc=1)
        workflow.provider_propose(b, b.provider, 1100, "Includes 2 new switch boards")
        workflow.customer_reject_counter(b, Decimal(1000), "Can you do 1000 including parts?")
        workflow.provider_accept(b, b.provider)
        workflow.record_platform_fee(b, workflow.simulated_transaction_id(), c.phone)
        workflow.provider_start(b)
        # 5. Provider marked completed -> customer must confirm
        b = new("Sultana Akter, RN", 400, -1, "Insulin injection and dressing for my mother.", svc=1)
        workflow.provider_accept(b, b.provider)
        workflow.record_platform_fee(b, workflow.simulated_transaction_id(), c.phone)
        workflow.provider_mark_completed(b)
        # 6. Completed, paid via bKash (awaiting admin verification), not reviewed
        b = new("Frost Fix Refrigeration", 800, -5, "Fridge freezer not cooling.")
        workflow.provider_accept(b, b.provider)
        workflow.record_platform_fee(b, workflow.simulated_transaction_id(), c.phone)
        workflow.provider_mark_completed(b)
        workflow.customer_confirm_completion(b)
        workflow.pay_service_bkash(b, workflow.simulated_transaction_id(), c.phone)
        # 7. Completed, cash, reviewed
        b = new("Shafiq Electric & Appliance", 450, -12, "Fan regulator not working.")
        workflow.provider_accept(b, b.provider)
        workflow.record_platform_fee(b, workflow.simulated_transaction_id(), c.phone)
        workflow.provider_mark_completed(b)
        workflow.customer_confirm_completion(b)
        workflow.pay_service_cash(b, "customer")
        Review.objects.create(booking=b, customer=c, provider=b.provider, rating=5, comment="Shafiq bhai fixed it in 15 minutes. Great!")
        # 8. Cancelled
        b = new("HomeFix Appliance Center", 600, 4, "Washing machine making noise.")
        workflow.customer_cancel(b)

        # 9. More work for Rahim Electric Works, so the provider dashboard has every kind of booking
        new("Rahim Electric Works", 350, 2, "Need to install one ceiling fan in the drawing room.")
        b = new("Rahim Electric Works", 500, 1, "Bathroom light switch is not working.", svc=1)
        workflow.provider_accept(b, b.provider)
        workflow.record_platform_fee(b, workflow.simulated_transaction_id(), c.phone)
        for days, price, problem, released in [(-3, 600, "Fuse box repair.", False), (-9, 750, "New socket for the oven.", True)]:
            b = new("Rahim Electric Works", price, days, problem, svc=1)
            workflow.provider_accept(b, b.provider)
            workflow.record_platform_fee(b, workflow.simulated_transaction_id(), c.phone)
            workflow.provider_mark_completed(b)
            workflow.customer_confirm_completion(b)
            payment = workflow.pay_service_bkash(b, workflow.simulated_transaction_id(), c.phone)
            if released:
                workflow.admin_verify_payment(payment)
                workflow.admin_release_earnings(payment)
        # 10. Open SOS request: every verified ambulance provider can see it
        workflow.create_booking(c, category=providers["LifeLine Ambulance"].categories.first(), service_location=c.address,
                                latitude=c.latitude, longitude=c.longitude, contact_phone=c.phone, preferred_date=today,
                                preferred_time=time(9, 0), problem_description="Need an ambulance to go to hospital.",
                                is_sos=True, priority=Booking.PRIORITY_HIGH)

        # Messages
        for prov, lines in [
            ("CoolBreeze AC Care", [(c, "Hi, my bedroom AC is not cooling. Can you come on Friday?"),
                                   (None, "Assalamu alaikum! Yes, Friday 11 AM is fine. Servicing will be around ৳1,000."),
                                   (c, "Ok, I will check the price you proposed.")]),
            ("Rahim Electric Works", [(c, "Bhai, are you on the way?"), (None, "Yes, I will reach in 15 minutes.")]),
        ]:
            p = providers[prov]
            for sender, text in lines:
                Message.objects.create(customer=c, provider=p, sender=sender or p.user, body=text, is_read=sender is not None)
