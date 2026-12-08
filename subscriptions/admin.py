from django.contrib import admin

from .models import BudgetReport, Category, CurrencyRate, Recommendation, Subscription


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "color")
    search_fields = ("name", "description")
    list_filter = ("color",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(CurrencyRate)
class CurrencyRateAdmin(admin.ModelAdmin):
    list_display = ("char_code", "name", "nominal", "value", "rate_date", "fetched_at")
    search_fields = ("char_code", "name")
    list_filter = ("rate_date", "char_code")
    date_hierarchy = "rate_date"


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "owner",
        "category",
        "price",
        "currency",
        "billing_period",
        "importance",
        "is_active",
    )
    search_fields = ("name", "alternative_name", "owner__username", "category__name")
    list_filter = ("is_active", "category", "currency", "billing_period", "importance")
    list_select_related = ("owner", "category")


class RecommendationInline(admin.TabularInline):
    model = Recommendation
    extra = 0
    readonly_fields = ("subscription", "action", "monthly_saving", "lost_value", "reason")
    can_delete = False


@admin.register(BudgetReport)
class BudgetReportAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "owner",
        "created_at",
        "monthly_limit",
        "target_currency",
        "horizon",
        "total_before",
        "total_after",
        "savings",
        "rates_source",
    )
    search_fields = ("owner__username",)
    list_filter = ("target_currency", "horizon", "rates_source", "limit_reachable")
    filter_horizontal = ("excluded_categories", "priority_categories")
    inlines = [RecommendationInline]


@admin.register(Recommendation)
class RecommendationAdmin(admin.ModelAdmin):
    list_display = ("subscription", "report", "action", "monthly_saving", "lost_value")
    search_fields = ("subscription__name", "reason")
    list_filter = ("action",)
    list_select_related = ("subscription", "report")
