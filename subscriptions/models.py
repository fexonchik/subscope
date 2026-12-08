"""Data models of the subscription optimizer.

Main chain: CurrencyRate (CBR API) + Subscription (user input, grouped by Category)
-> BudgetReport (analysis parameters and totals) -> Recommendation (what to cancel/replace).
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import (
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

MIN_PRICE = Decimal("0.01")


class Currency(models.TextChoices):
    RUB = "RUB", "Российский рубль (₽)"
    USD = "USD", "Доллар США ($)"
    EUR = "EUR", "Евро (€)"
    CNY = "CNY", "Китайский юань (¥)"
    KZT = "KZT", "Казахстанский тенге (₸)"
    TRY = "TRY", "Турецкая лира (₺)"
    GBP = "GBP", "Фунт стерлингов (£)"


class BillingPeriod(models.TextChoices):
    WEEK = "week", "Неделя"
    MONTH = "month", "Месяц"
    QUARTER = "quarter", "Квартал"
    YEAR = "year", "Год"


class Horizon(models.TextChoices):
    MONTH = "month", "Месяц"
    YEAR = "year", "Год"


class Category(models.Model):
    name = models.CharField("Название", max_length=60, unique=True)
    slug = models.SlugField("Слаг", max_length=60, unique=True)
    color = models.CharField(
        "Цвет на графике",
        max_length=7,
        default="#0d6efd",
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Цвет в формате #RRGGBB.")],
    )
    description = models.TextField("Описание", blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Категория"
        verbose_name_plural = "Категории"

    def __str__(self):
        return self.name


class CurrencyRate(models.Model):
    """Official CBR rate: ``value`` roubles for ``nominal`` units of currency."""

    char_code = models.CharField("Код валюты", max_length=3)
    name = models.CharField("Название", max_length=100)
    nominal = models.PositiveIntegerField("Номинал", validators=[MinValueValidator(1)])
    value = models.DecimalField(
        "Курс, ₽ за номинал",
        max_digits=14,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    rate_date = models.DateField("Дата курса")
    fetched_at = models.DateTimeField("Загружено", auto_now=True)

    class Meta:
        ordering = ["-rate_date", "char_code"]
        verbose_name = "Курс валюты"
        verbose_name_plural = "Курсы валют"
        constraints = [
            models.UniqueConstraint(
                fields=["char_code", "rate_date"], name="unique_rate_per_currency_and_date"
            ),
        ]

    def __str__(self):
        return f"{self.char_code} {self.value}/{self.nominal} на {self.rate_date:%d.%m.%Y}"

    @property
    def rub_per_unit(self):
        return self.value / self.nominal


class Subscription(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="subscriptions",
        verbose_name="Владелец",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="subscriptions",
        verbose_name="Категория",
    )
    name = models.CharField("Сервис", max_length=100)
    price = models.DecimalField(
        "Цена за период",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(MIN_PRICE)],
    )
    currency = models.CharField(
        "Валюта", max_length=3, choices=Currency.choices, default=Currency.RUB
    )
    billing_period = models.CharField(
        "Период списания",
        max_length=10,
        choices=BillingPeriod.choices,
        default=BillingPeriod.MONTH,
    )
    importance = models.PositiveSmallIntegerField(
        "Важность (1–5)",
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="1 — почти не пользуюсь, 5 — незаменимо.",
    )
    alternative_name = models.CharField(
        "Более дешёвая альтернатива", max_length=100, blank=True
    )
    alternative_price = models.DecimalField(
        "Цена альтернативы",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(MIN_PRICE)],
        help_text="В той же валюте и за тот же период.",
    )
    is_active = models.BooleanField("Активна", default=True)
    started_at = models.DateField("Дата подключения", default=timezone.localdate)
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Подписка"
        verbose_name_plural = "Подписки"
        constraints = [
            models.CheckConstraint(
                condition=Q(alternative_price__isnull=True) | Q(alternative_price__lt=F("price")),
                name="alternative_cheaper_than_price",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.price} {self.currency}/{self.get_billing_period_display()})"

    def get_absolute_url(self):
        return reverse("subscriptions:subscription_edit", args=[self.pk])

    @property
    def has_alternative(self):
        return self.alternative_price is not None


class BudgetReport(models.Model):
    """Snapshot of one analysis run. All money fields are monthly, in ``target_currency``."""

    class RatesSource(models.TextChoices):
        API = "api", "API ЦБ РФ"
        DATABASE = "db", "Сохранённые сегодня"
        FALLBACK = "fallback", "Резервные (API недоступен)"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reports",
        verbose_name="Владелец",
    )
    monthly_limit = models.DecimalField(
        "Лимит в месяц",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )
    target_currency = models.CharField(
        "Валюта отчёта", max_length=3, choices=Currency.choices, default=Currency.RUB
    )
    horizon = models.CharField(
        "Горизонт", max_length=10, choices=Horizon.choices, default=Horizon.MONTH
    )
    excluded_categories = models.ManyToManyField(
        Category,
        blank=True,
        related_name="excluded_in_reports",
        verbose_name="Исключённые категории",
    )
    priority_categories = models.ManyToManyField(
        Category,
        blank=True,
        related_name="prioritized_in_reports",
        verbose_name="Приоритетные категории",
    )
    subscriptions_count = models.PositiveIntegerField("Подписок в анализе", default=0)
    total_before = models.DecimalField("Траты до", max_digits=14, decimal_places=2, default=0)
    total_after = models.DecimalField("Траты после", max_digits=14, decimal_places=2, default=0)
    savings = models.DecimalField("Экономия", max_digits=14, decimal_places=2, default=0)
    overspend = models.DecimalField("Перерасход", max_digits=14, decimal_places=2, default=0)
    limit_reachable = models.BooleanField("Лимит достижим", default=True)
    rates_date = models.DateField("Дата курсов", null=True, blank=True)
    rates_source = models.CharField(
        "Источник курсов", max_length=10, choices=RatesSource.choices, default=RatesSource.API
    )
    category_breakdown = models.JSONField("Разбивка по категориям", default=list, blank=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Отчёт по бюджету"
        verbose_name_plural = "Отчёты по бюджету"

    def __str__(self):
        return f"Отчёт #{self.pk} от {self.created_at:%d.%m.%Y %H:%M}"

    def get_absolute_url(self):
        return reverse("subscriptions:report_detail", args=[self.pk])


class Recommendation(models.Model):
    class Action(models.TextChoices):
        CANCEL = "cancel", "Отключить"
        REPLACE = "replace", "Заменить на дешёвый тариф"

    report = models.ForeignKey(
        BudgetReport,
        on_delete=models.CASCADE,
        related_name="recommendations",
        verbose_name="Отчёт",
    )
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.CASCADE,
        related_name="recommendations",
        verbose_name="Подписка",
    )
    action = models.CharField("Действие", max_length=10, choices=Action.choices)
    monthly_saving = models.DecimalField(
        "Экономия в месяц",
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )
    lost_value = models.DecimalField("Потеря ценности", max_digits=5, decimal_places=2)
    reason = models.CharField("Обоснование", max_length=255)

    class Meta:
        ordering = ["-monthly_saving"]
        verbose_name = "Рекомендация"
        verbose_name_plural = "Рекомендации"
        constraints = [
            models.UniqueConstraint(
                fields=["report", "subscription"], name="one_recommendation_per_subscription"
            ),
        ]

    def __str__(self):
        return f"{self.get_action_display()}: {self.subscription.name}"
