"""Idempotent demo data: categories, CBR rates and 15 subscriptions of the demo user."""
import os
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from subscriptions.models import BillingPeriod as P
from subscriptions.models import Category, Subscription
from subscriptions.services.cbr_client import ParsedRate, RateRepository, RateService
from subscriptions.services.exceptions import RatesUnavailable

CATEGORIES = [
    ("Видео и кино", "video", "#e63946", "Онлайн-кинотеатры и стриминг"),
    ("Музыка", "music", "#2a9d8f", "Музыкальные сервисы"),
    ("Облачные хранилища", "cloud", "#457b9d", "Хранение файлов и бэкапы"),
    ("Софт и ИИ", "software", "#6f42c1", "Рабочие программы и ИИ-ассистенты"),
    ("Образование", "education", "#f4a261", "Курсы, языки, книги"),
    ("Игры", "games", "#264653", "Игровые подписки"),
]

# Used only when the CBR API is unreachable during seeding: code, name, nominal, value.
DEMO_RATES = [
    ("USD", "Доллар США", 1, "80.0000"),
    ("EUR", "Евро", 1, "93.0000"),
    ("CNY", "Китайский юань", 1, "11.0000"),
    ("KZT", "Казахстанских тенге", 100, "15.5000"),
    ("TRY", "Турецких лир", 10, "19.0000"),
    ("GBP", "Фунт стерлингов", 1, "106.0000"),
]

# name, category slug, price, currency, period, importance, alternative name, alternative price
SUBSCRIPTIONS = [
    ("Кинопоиск", "video", "449", "RUB", P.MONTH, 4, "", None),
    ("Netflix Standard", "video", "15.49", "USD", P.MONTH, 2, "Netflix Standard with ads", "7.99"),
    ("YouTube Premium", "video", "13.99", "USD", P.MONTH, 3, "YouTube Premium Lite", "7.99"),
    ("Bilibili Premium", "video", "25", "CNY", P.MONTH, 1, "", None),
    ("Spotify Premium", "music", "10.99", "EUR", P.MONTH, 4, "Spotify Student", "5.99"),
    ("Яндекс Музыка", "music", "299", "RUB", P.MONTH, 3, "", None),
    ("iCloud+ 200 ГБ", "cloud", "2.99", "USD", P.MONTH, 5, "", None),
    ("Google One 2 ТБ", "cloud", "99.99", "USD", P.YEAR, 2, "Google One 100 ГБ", "19.99"),
    ("ChatGPT Plus", "software", "20", "USD", P.MONTH, 5, "", None),
    ("JetBrains All Products", "software", "289", "USD", P.YEAR, 4, "PyCharm Professional", "99"),
    ("Adobe Creative Cloud", "software", "59.99", "USD", P.MONTH, 2, "Photoshop Plan", "22.99"),
    ("Coursera Plus", "education", "399", "USD", P.YEAR, 3, "", None),
    ("Skyeng разговорная практика", "education", "990", "RUB", P.WEEK, 3, "Skyeng клуб", "490"),
    ("Литрес Абонемент", "education", "999", "RUB", P.QUARTER, 2, "", None),
    ("Xbox Game Pass Ultimate", "games", "16.99", "USD", P.MONTH, 2, "PC Game Pass", "11.99"),
]


class Command(BaseCommand):
    help = "Fill the database with demo categories, CBR rates and subscriptions (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo", help="Demo user login.")
        parser.add_argument(
            "--password",
            default=os.environ.get("DEMO_PASSWORD", ""),
            help="Demo user password (default: DEMO_PASSWORD env variable).",
        )
        parser.add_argument(
            "--offline", action="store_true", help="Do not call the CBR API, use demo rates."
        )

    @transaction.atomic
    def handle(self, *args, **options):
        categories = self._seed_categories()
        self._seed_rates(options["offline"])
        user = self._seed_user(options["username"], options["password"])
        created = self._seed_subscriptions(user, categories)
        self.stdout.write(
            self.style.SUCCESS(
                f"Categories: {len(categories)}, subscriptions: {len(SUBSCRIPTIONS)} "
                f"({created} new) for user '{user.username}'."
            )
        )

    def _seed_categories(self):
        categories = {}
        for name, slug, color, description in CATEGORIES:
            category, _ = Category.objects.update_or_create(
                slug=slug, defaults={"name": name, "color": color, "description": description}
            )
            categories[slug] = category
        return categories

    def _seed_rates(self, offline):
        if not offline:
            try:
                snapshot = RateService().refresh()
            except RatesUnavailable:
                snapshot = None
            if snapshot and not snapshot.warning:
                self.stdout.write(f"CBR rates loaded for {snapshot.rate_date:%d.%m.%Y}.")
                return
            self.stdout.write(self.style.WARNING("CBR API unavailable, using demo rates."))
        RateRepository().save(
            timezone.localdate() - timedelta(days=1),
            [
                ParsedRate(char_code=code, name=name, nominal=nominal, value=Decimal(value))
                for code, name, nominal, value in DEMO_RATES
            ],
        )

    def _seed_user(self, username, password):
        user, created = get_user_model().objects.get_or_create(username=username)
        if password:
            user.set_password(password)
            user.save()
        elif created:
            user.set_unusable_password()
            user.save()
            self.stdout.write(
                self.style.WARNING("DEMO_PASSWORD is not set: demo user cannot log in.")
            )
        return user

    @staticmethod
    def _seed_subscriptions(user, categories):
        created_count = 0
        today = timezone.localdate()
        for index, row in enumerate(SUBSCRIPTIONS):
            name, slug, price, currency, period, importance, alt_name, alt_price = row
            _, created = Subscription.objects.update_or_create(
                owner=user,
                name=name,
                defaults={
                    "category": categories[slug],
                    "price": Decimal(price),
                    "currency": currency,
                    "billing_period": period,
                    "importance": importance,
                    "alternative_name": alt_name,
                    "alternative_price": Decimal(alt_price) if alt_price else None,
                    "is_active": True,
                    "started_at": today - timedelta(days=30 * (index + 1)),
                },
            )
            created_count += created
        return created_count
