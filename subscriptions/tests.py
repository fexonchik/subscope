"""Unit and integration tests for services, forms, views and commands."""
from datetime import date
from decimal import Decimal
from io import StringIO
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .forms import BudgetAnalysisForm, SubscriptionForm
from .models import (
    BillingPeriod,
    BudgetReport,
    Category,
    Currency,
    CurrencyRate,
    Horizon,
    Recommendation,
    Subscription,
)
from .services.cbr_client import CbrClient, ParsedRate, RateRepository, RateService
from .services.converter import CurrencyConverter, money
from .services.exceptions import CbrApiError, RatesUnavailable
from .services.optimizer import BudgetOptimizer, SubscriptionAnalyzer, SubscriptionCost

User = get_user_model()

SAMPLE_CBR_XML = """<?xml version="1.0" encoding="windows-1251"?>
<ValCurs Date="08.12.2026" name="Foreign Currency Market">
  <Valute ID="R01235">
    <NumCode>840</NumCode>
    <CharCode>USD</CharCode>
    <Nominal>1</Nominal>
    <Name>Доллар США</Name>
    <Value>80,0000</Value>
  </Valute>
  <Valute ID="R01239">
    <NumCode>978</NumCode>
    <CharCode>EUR</CharCode>
    <Nominal>1</Nominal>
    <Name>Евро</Name>
    <Value>96,0000</Value>
  </Valute>
  <Valute ID="R01335">
    <NumCode>398</NumCode>
    <CharCode>KZT</CharCode>
    <Nominal>100</Nominal>
    <Name>Казахстанских тенге</Name>
    <Value>16,0000</Value>
  </Valute>
</ValCurs>
""".encode("windows-1251")


class CbrClientAndRatesTests(TestCase):
    def test_parse_valid_xml(self):
        rate_date, rates = CbrClient.parse(SAMPLE_CBR_XML)
        self.assertEqual(rate_date, date(2026, 12, 8))
        self.assertEqual(len(rates), 3)
        kzt = next(r for r in rates if r.char_code == "KZT")
        self.assertEqual(kzt.nominal, 100)
        self.assertEqual(kzt.value, Decimal("16.0000"))

    def test_parse_invalid_xml_raises(self):
        with self.assertRaises(CbrApiError):
            CbrClient.parse(b"<not-closed")
        with self.assertRaises(CbrApiError):
            CbrClient.parse(b"<OtherRoot Date='08.12.2026'/>")
        with self.assertRaises(CbrApiError):
            CbrClient.parse(b"<ValCurs Date='08.12.2026'></ValCurs>")

    def test_repository_save_is_idempotent(self):
        repo = RateRepository()
        d = date(2026, 12, 8)
        repo.save(d, [ParsedRate("USD", "Доллар США", 1, Decimal("80.0000"))])
        repo.save(d, [ParsedRate("USD", "Доллар США", 1, Decimal("81.5000"))])
        self.assertEqual(CurrencyRate.objects.filter(char_code="USD", rate_date=d).count(), 1)
        self.assertEqual(CurrencyRate.objects.get(char_code="USD").value, Decimal("81.5000"))

    @patch("subscriptions.services.cbr_client.requests.get")
    def test_fallback_on_timeout_connection_and_bad_response(self, mock_get):
        RateRepository().save(
            date(2026, 12, 1),
            [ParsedRate("USD", "Доллар США", 1, Decimal("79.0000"))],
        )
        service = RateService()
        for error in (
            requests.Timeout("timed out"),
            requests.ConnectionError("dns failed"),
            requests.HTTPError("500"),
        ):
            mock_get.side_effect = error
            snap = service.refresh()
            self.assertEqual(snap.source, BudgetReport.RatesSource.FALLBACK)
            self.assertEqual(snap.rates["USD"], Decimal("79.0000"))
            self.assertIn("01.12.2026", snap.warning)

        bad_resp = Mock()
        bad_resp.content = b"<html>502 Bad Gateway</html>"
        bad_resp.raise_for_status.return_value = None
        mock_get.side_effect = None
        mock_get.return_value = bad_resp
        snap = service.refresh()
        self.assertEqual(snap.source, BudgetReport.RatesSource.FALLBACK)

    @patch("subscriptions.services.cbr_client.requests.get")
    def test_empty_db_and_api_failure_raises_rates_unavailable(self, mock_get):
        mock_get.side_effect = requests.Timeout("timed out")
        with self.assertRaises(RatesUnavailable):
            RateService().refresh()


class ConverterTests(TestCase):
    def test_cross_currency_and_nominal(self):
        conv = CurrencyConverter(
            {"USD": Decimal("80"), "EUR": Decimal("96"), "KZT": Decimal("0.16")}
        )
        self.assertEqual(conv.convert(Decimal("10"), "USD", "RUB"), Decimal("800"))
        self.assertEqual(conv.convert(Decimal("120"), "USD", "EUR"), Decimal("100"))
        self.assertEqual(conv.convert(Decimal("1000"), "KZT", "RUB"), Decimal("160.00"))

    def test_missing_currency_raises(self):
        conv = CurrencyConverter({})
        with self.assertRaises(RatesUnavailable):
            conv.convert(Decimal("10"), "USD", "RUB")


class AnalyzerAndOptimizerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("alice", password="secret")
        self.cat_video = Category.objects.create(name="Видео", slug="video", color="#e63946")
        self.cat_work = Category.objects.create(name="Работа", slug="work", color="#457b9d")
        self.converter = CurrencyConverter({"USD": Decimal("80")})

    def test_analyzer_empty_database(self):
        analyzer = SubscriptionAnalyzer(self.user, self.converter, Currency.RUB)
        self.assertEqual(analyzer.subscription_costs(), [])
        self.assertEqual(analyzer.category_stats(), [])

    def test_analyzer_excludes_category_and_normalizes_periods(self):
        Subscription.objects.create(
            owner=self.user,
            category=self.cat_video,
            name="Service A",
            price=Decimal("1200"),
            currency=Currency.RUB,
            billing_period=BillingPeriod.YEAR,
            importance=2,
        )
        Subscription.objects.create(
            owner=self.user,
            category=self.cat_work,
            name="Service B",
            price=Decimal("10"),
            currency=Currency.USD,
            billing_period=BillingPeriod.MONTH,
            importance=5,
        )
        analyzer = SubscriptionAnalyzer(
            self.user, self.converter, Currency.RUB, excluded_categories=[self.cat_work]
        )
        costs = analyzer.subscription_costs()
        self.assertEqual(len(costs), 1)
        self.assertEqual(costs[0].monthly_cost, Decimal("100.00"))
        stats = analyzer.category_stats()
        self.assertEqual(len(stats), 1)
        self.assertEqual(stats[0].share, Decimal("100.00"))

    def _cost(self, pk, category_id, monthly, importance, alt=None):
        sub = Subscription(
            id=pk,
            owner=self.user,
            category_id=category_id,
            name=f"Sub {pk}",
            price=monthly,
            importance=importance,
            alternative_name="Lite" if alt else "",
            alternative_price=alt,
        )
        return SubscriptionCost(
            subscription=sub,
            monthly_cost=Decimal(monthly),
            alternative_monthly_cost=Decimal(alt) if alt is not None else None,
        )

    def test_optimizer_budget_greater_than_total(self):
        costs = [self._cost(1, 1, "500", 3)]
        res = BudgetOptimizer(monthly_limit=1000).optimize(costs)
        self.assertEqual(res.overspend, Decimal("0"))
        self.assertEqual(res.actions, [])
        self.assertTrue(res.limit_reachable)

    def test_optimizer_zero_budget_cancels_all_non_protected(self):
        costs = [
            self._cost(1, self.cat_video.pk, "500", 2, alt="200"),
            self._cost(2, self.cat_work.pk, "800", 5),
        ]
        res = BudgetOptimizer(
            monthly_limit=0, protected_category_ids=[self.cat_work.pk]
        ).optimize(costs)
        self.assertEqual(len(res.actions), 1)
        self.assertEqual(res.actions[0].kind, Recommendation.Action.CANCEL)
        self.assertEqual(res.total_after, Decimal("800"))
        self.assertFalse(res.limit_reachable)

    def test_optimizer_prefers_replace_before_cancel_and_prunes(self):
        costs = [
            self._cost(1, 1, "1000", 4, alt="400"),  # replace saves 600, loss 1.2 (eff 500)
            self._cost(2, 1, "300", 1),  # cancel saves 300, loss 1.0 (eff 300)
        ]
        # Total 1300, limit 800 -> overspend 500. Replace #1 saves 600 -> enough without #2.
        res = BudgetOptimizer(monthly_limit=800).optimize(costs)
        self.assertEqual(len(res.actions), 1)
        self.assertEqual(res.actions[0].kind, Recommendation.Action.REPLACE)
        self.assertEqual(res.total_after, Decimal("700"))
        self.assertTrue(res.limit_reachable)


class FormsTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Кино", slug="cinema")

    def test_subscription_form_rejects_negative_price_and_bad_alternative(self):
        form = SubscriptionForm(
            data={
                "name": "Test",
                "category": self.category.pk,
                "price": "-10",
                "currency": Currency.RUB,
                "billing_period": BillingPeriod.MONTH,
                "importance": 3,
                "is_active": True,
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("price", form.errors)

        form_alt = SubscriptionForm(
            data={
                "name": "Test",
                "category": self.category.pk,
                "price": "500",
                "currency": Currency.RUB,
                "billing_period": BillingPeriod.MONTH,
                "importance": 3,
                "alternative_name": "Pro",
                "alternative_price": "600",
                "is_active": True,
            }
        )
        self.assertFalse(form_alt.is_valid())
        self.assertIn("alternative_price", form_alt.errors)

    def test_budget_analysis_form_validation(self):
        form_neg = BudgetAnalysisForm(
            data={
                "monthly_limit": "-1",
                "target_currency": Currency.RUB,
                "horizon": Horizon.MONTH,
            },
            categories=Category.objects.all(),
        )
        self.assertFalse(form_neg.is_valid())
        self.assertIn("monthly_limit", form_neg.errors)

        form_overlap = BudgetAnalysisForm(
            data={
                "monthly_limit": "1000",
                "target_currency": Currency.RUB,
                "horizon": Horizon.MONTH,
                "excluded_categories": [self.category.pk],
                "priority_categories": [self.category.pk],
            },
            categories=Category.objects.all(),
        )
        self.assertFalse(form_overlap.is_valid())


class ViewsAndCommandTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("bob", password="secret")
        self.other = User.objects.create_user("eve", password="secret")
        self.category = Category.objects.create(name="Музыка", slug="music", color="#2a9d8f")
        self.sub = Subscription.objects.create(
            owner=self.user,
            category=self.category,
            name="Spotify",
            price=Decimal("10"),
            currency=Currency.USD,
            billing_period=BillingPeriod.MONTH,
            importance=2,
        )
        RateRepository().save(
            date(2026, 12, 1),
            [ParsedRate("USD", "Доллар США", 1, Decimal("80.0000"))],
        )

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse("subscriptions:dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/accounts/login/", resp.url)

    def test_user_cannot_access_other_users_subscription(self):
        self.client.force_login(self.other)
        resp = self.client.get(reverse("subscriptions:subscription_edit", args=[self.sub.pk]))
        self.assertEqual(resp.status_code, 404)

    @patch("subscriptions.services.cbr_client.requests.get")
    def test_dashboard_post_with_api_fallback_does_not_crash(self, mock_get):
        mock_get.side_effect = requests.Timeout("timeout")
        self.client.force_login(self.user)
        resp = self.client.post(
            reverse("subscriptions:dashboard"),
            data={
                "monthly_limit": "500",
                "target_currency": Currency.RUB,
                "horizon": Horizon.YEAR,
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        report = BudgetReport.objects.get(owner=self.user)
        self.assertEqual(report.rates_source, BudgetReport.RatesSource.FALLBACK)
        self.assertEqual(report.total_before, money(Decimal("800")))
        self.assertContains(resp, "9600")  # scaled to year: 800 * 12

    def test_seed_data_command_is_idempotent(self):
        out = StringIO()
        call_command("seed_data", "--offline", stdout=out)
        first_count = Subscription.objects.count()
        call_command("seed_data", "--offline", stdout=out)
        self.assertEqual(Subscription.objects.count(), first_count)
        self.assertGreaterEqual(first_count, 12)
