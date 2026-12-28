import json

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def taka(value):
    """Format a number as Taka: 1000 -> ৳1,000"""
    if value is None or value == "":
        return "—"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return value
    return f"৳{value:,.0f}" if value == int(value) else f"৳{value:,.2f}"


@register.inclusion_tag("partials/stars.html")
def stars(rating, count=None, size="sm"):
    rating = float(rating or 0)
    full = int(rating)
    half = 1 if rating - full >= 0.5 else 0
    return {"full": range(full), "half": half, "empty": range(5 - full - half),
            "rating": rating, "count": count, "size": size}


@register.filter
def to_json(value):
    return mark_safe(json.dumps(value).replace("</", "<\\/"))


@register.simple_tag(takes_context=True)
def query_with(context, **kwargs):
    """Keep current GET filters and change some of them."""
    params = context["request"].GET.copy()
    for k, v in kwargs.items():
        if v in (None, ""):
            params.pop(k, None)
        else:
            params[k] = v
    return "?" + params.urlencode()


@register.filter
def initials(name):
    parts = (name or "?").split()
    return "".join(p[0] for p in parts[:2]).upper()
