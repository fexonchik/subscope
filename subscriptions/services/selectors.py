"""Reusable read-only ORM queries for views."""
from django.db.models import Avg, Count, Q

from ..models import Category, Subscription


def user_subscriptions(owner):
    return Subscription.objects.filter(owner=owner).select_related("category")


def filter_subscriptions(queryset, filters):
    """Apply validated filter-form data: text search, category, currency and status."""
    query = filters.get("q")
    if query:
        queryset = queryset.filter(
            Q(name__icontains=query)
            | Q(alternative_name__icontains=query)
            | Q(category__name__icontains=query)
        )
    if filters.get("category"):
        queryset = queryset.filter(category=filters["category"])
    if filters.get("currency"):
        queryset = queryset.filter(currency=filters["currency"])
    if filters.get("only_active"):
        queryset = queryset.filter(is_active=True)
    return queryset.order_by(filters.get("ordering") or "name")


def subscription_summary(owner):
    """Dashboard counters in a single aggregate query."""
    active = Q(is_active=True)
    return Subscription.objects.filter(owner=owner).aggregate(
        total=Count("id"),
        active=Count("id", filter=active),
        with_alternative=Count("id", filter=active & Q(alternative_price__isnull=False)),
        categories=Count("category", filter=active, distinct=True),
        avg_importance=Avg("importance", filter=active),
    )


def categories_of(owner):
    """Categories in which the user has active subscriptions, with their counts."""
    return (
        Category.objects.filter(subscriptions__owner=owner, subscriptions__is_active=True)
        .annotate(active_count=Count("subscriptions"))
        .order_by("name")
    )
