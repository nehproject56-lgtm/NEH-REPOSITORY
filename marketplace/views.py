from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, render

from bookings.models import Booking

from .models import EmergencyContact, ProviderProfile, ServiceCategory


def approved_providers():
    """Customers only ever see providers that an admin has verified."""
    return (ProviderProfile.objects.filter(status=ProviderProfile.VERIFIED, user__is_active=True)
            .annotate(rating_avg=Avg("reviews__rating"), rating_count=Count("reviews", distinct=True))
            .prefetch_related("categories", "services"))


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def provider_card_data(providers, lat=None, lng=None):
    """Attach distance / ETA to each provider for the cards and the map."""
    items = []
    for p in providers:
        p.distance = p.distance_km(lat, lng)
        p.eta = ProviderProfile.eta_minutes(p.distance)
        items.append(p)
    return items


def map_points(providers):
    return [
        {"id": p.pk, "name": p.display_name, "lat": p.latitude, "lng": p.longitude,
         "category": p.primary_category.name if p.primary_category else "", "location": p.location,
         "available": p.is_available_now, "url": p.get_absolute_url(),
         "rating": round(p.rating_avg or 0, 1)}
        for p in providers if p.latitude is not None and p.longitude is not None
    ]


def home(request):
    categories = ServiceCategory.objects.filter(is_popular=True)
    featured = approved_providers().filter(is_featured=True)[:8]
    emergency_categories = ServiceCategory.objects.filter(is_emergency=True)
    contacts = EmergencyContact.objects.all()[:4]
    return render(request, "marketplace/home.html", {
        "categories": categories, "featured": featured,
        "emergency_categories": emergency_categories, "contacts": contacts,
        "provider_count": approved_providers().count(),
    })


def services(request):
    categories = ServiceCategory.objects.all()
    q = request.GET.get("q", "").strip()
    category_slug = request.GET.get("category", "")
    location = request.GET.get("location", "").strip()
    min_rating = _float(request.GET.get("rating"))
    verified_only = request.GET.get("verified") == "1"
    availability = request.GET.get("availability", "")
    if availability not in dict(ProviderProfile.AVAILABILITY_CHOICES):
        availability = ""
    sort = request.GET.get("sort", "recommended")
    lat, lng = _float(request.GET.get("lat")), _float(request.GET.get("lng"))
    if lat is None and request.user.is_authenticated and request.user.latitude:
        lat, lng = request.user.latitude, request.user.longitude

    providers = approved_providers()
    selected_category = None
    if category_slug:
        selected_category = categories.filter(slug=category_slug).first()
        if selected_category:
            providers = providers.filter(categories=selected_category)
    if q:
        providers = providers.filter(
            Q(display_name__icontains=q) | Q(categories__name__icontains=q) | Q(services__title__icontains=q)
            | Q(headline__icontains=q) | Q(location__icontains=q)).distinct()
    if location:
        providers = providers.filter(Q(location__icontains=location) | Q(service_area__icontains=location))
    if min_rating:
        providers = providers.filter(rating_avg__gte=min_rating)
    if verified_only:
        providers = providers.filter(status=ProviderProfile.VERIFIED)
    if availability:
        providers = providers.filter(availability=availability)

    if sort == "rating":
        providers = providers.order_by("-rating_avg", "display_name")
    items = provider_card_data(providers, lat, lng)
    if sort == "price":
        items.sort(key=lambda p: (p.starting_price is None, p.starting_price or 0))
    elif sort == "nearest" or (sort == "recommended" and lat is not None):
        items.sort(key=lambda p: (p.distance is None, p.distance or 0))

    filters_active = any([q, category_slug, location, min_rating, verified_only, availability])
    return render(request, "marketplace/services.html", {
        "categories": categories, "providers": items, "selected_category": selected_category,
        "q": q, "location": location, "min_rating": request.GET.get("rating", ""),
        "verified_only": verified_only, "availability": availability, "sort": sort,
        "lat": lat, "lng": lng, "map_points": map_points(items), "filters_active": filters_active,
        "show_categories": not filters_active,
    })


def provider_detail(request, pk):
    provider = get_object_or_404(approved_providers(), pk=pk)
    lat = _float(request.GET.get("lat")) or (request.user.latitude if request.user.is_authenticated else None)
    lng = _float(request.GET.get("lng")) or (request.user.longitude if request.user.is_authenticated else None)
    distance = provider.distance_km(lat, lng)
    reviews = provider.reviews.select_related("customer")[:20]
    breakdown = []
    total = provider.rating_count or 0
    for star in range(5, 0, -1):
        n = provider.reviews.filter(rating=star).count()
        breakdown.append({"star": star, "count": n, "pct": int(n * 100 / total) if total else 0})
    completed_jobs = provider.bookings.filter(status=Booking.COMPLETED).count()
    return render(request, "marketplace/provider_detail.html", {
        "provider": provider, "services": provider.services.select_related("category"),
        "reviews": reviews, "breakdown": breakdown, "distance": distance,
        "eta": ProviderProfile.eta_minutes(distance), "completed_jobs": completed_jobs,
        "map_points": map_points([provider]),
    })


def how_it_works(request):
    return render(request, "marketplace/how_it_works.html")


def become_provider(request):
    return render(request, "marketplace/become_provider.html")


def emergency(request):
    emergency_categories = ServiceCategory.objects.filter(is_emergency=True)
    providers = provider_card_data(approved_providers().filter(categories__is_emergency=True).distinct()
                                   .order_by("availability", "display_name"))
    my_sos = []
    if request.user.is_authenticated:
        my_sos = Booking.objects.filter(customer=request.user, is_sos=True).select_related("category", "provider")[:5]
    return render(request, "marketplace/emergency.html", {
        "emergency_categories": emergency_categories, "providers": providers,
        "contacts": EmergencyContact.objects.all(), "my_sos": my_sos,
        "map_points": map_points(providers),
    })
