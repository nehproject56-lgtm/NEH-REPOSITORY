from .models import PlatformSettings, ServiceCategory


def site_context(request):
    unread = 0
    pending_requests = 0
    user = request.user
    if user.is_authenticated and user.is_customer:
        from bookings.models import Message
        unread = Message.objects.filter(customer=user, is_read=False).exclude(sender=user).count()
    elif user.is_authenticated and user.is_provider and hasattr(user, "provider_profile"):
        from bookings.models import Booking, Message
        provider = user.provider_profile
        unread = Message.objects.filter(provider=provider, is_read=False).exclude(sender=user).count()
        pending_requests = Booking.objects.filter(provider=provider, status=Booking.REQUESTED).count()
    return {
        "nav_categories": ServiceCategory.objects.filter(is_emergency=False)[:10],
        "platform": PlatformSettings.load(),
        "unread_messages": unread,
        "pending_requests": pending_requests,
    }
