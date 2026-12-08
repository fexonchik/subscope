"""Building, saving and presenting budget reports (the main scenario)."""
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from ..models import BudgetReport, Recommendation
from .cbr_client import RateService
from .converter import HORIZON_MONTHS, CurrencyConverter, money
from .optimizer import BudgetOptimizer, SubscriptionAnalyzer

ZERO = Decimal("0")


@dataclass
class AnalysisResult:
    report: BudgetReport
    warning: str = ""


class ReportBuilder:
    """Rates -> monthly costs -> optimisation -> saved ``BudgetReport`` with recommendations."""

    def __init__(self, rate_service=None):
        self.rate_service = rate_service or RateService()

    def build(
        self,
        owner,
        *,
        monthly_limit,
        target_currency,
        horizon,
        excluded_categories=(),
        priority_categories=(),
    ):
        snapshot = self.rate_service.get_actual_rates()
        analyzer = SubscriptionAnalyzer(
            owner, CurrencyConverter(snapshot.rates), target_currency, excluded_categories
        )
        costs = analyzer.subscription_costs()
        stats = analyzer.category_stats()
        result = BudgetOptimizer(
            monthly_limit, [category.pk for category in priority_categories]
        ).optimize(costs)

        with transaction.atomic():
            report = BudgetReport.objects.create(
                owner=owner,
                monthly_limit=monthly_limit,
                target_currency=target_currency,
                horizon=horizon,
                subscriptions_count=len(costs),
                total_before=money(result.total_before),
                total_after=money(result.total_after),
                savings=money(result.savings),
                overspend=money(result.overspend),
                limit_reachable=result.limit_reachable,
                rates_date=snapshot.rate_date,
                rates_source=snapshot.source,
                category_breakdown=self._breakdown(stats, result.actions),
            )
            report.excluded_categories.set(excluded_categories)
            report.priority_categories.set(priority_categories)
            Recommendation.objects.bulk_create(
                [self._recommendation(report, action) for action in result.actions]
            )
        return AnalysisResult(report=report, warning=snapshot.warning)

    @staticmethod
    def _breakdown(stats, actions):
        saving_by_category = {}
        for action in actions:
            category_id = action.cost.category_id
            saving_by_category[category_id] = (
                saving_by_category.get(category_id, ZERO) + action.saving
            )
        return [
            {
                "name": stat.name,
                "color": stat.color,
                "count": stat.count,
                "avg_importance": str(stat.avg_importance),
                "share": str(stat.share),
                "before": str(stat.monthly_total),
                "after": str(
                    money(
                        max(
                            stat.monthly_total
                            - saving_by_category.get(stat.category_id, ZERO),
                            ZERO,
                        )
                    )
                ),
            }
            for stat in stats
        ]

    @staticmethod
    def _recommendation(report, action):
        subscription = action.cost.subscription
        if action.kind == Recommendation.Action.REPLACE:
            reason = (
                f"Перейти на «{subscription.alternative_name}»: "
                f"сервис сохраняется, важность {subscription.importance}/5"
            )
        else:
            reason = (
                f"Важность {subscription.importance}/5 — "
                f"лучшее соотношение экономии к потере ценности"
            )
        return Recommendation(
            report=report,
            subscription=subscription,
            action=action.kind,
            monthly_saving=money(action.saving),
            lost_value=money(action.lost_value),
            reason=reason,
        )


class ReportPresenter:
    """Scales monthly values of a saved report to its horizon and prepares chart data."""

    def __init__(self, report):
        self.report = report
        self.months = HORIZON_MONTHS[report.horizon]

    def _scale(self, amount):
        return money(Decimal(amount) * self.months)

    def totals(self):
        report = self.report
        savings_percent = (
            money(report.savings * 100 / report.total_before) if report.total_before else ZERO
        )
        return {
            "before": self._scale(report.total_before),
            "after": self._scale(report.total_after),
            "savings": self._scale(report.savings),
            "limit": self._scale(report.monthly_limit),
            "overspend": self._scale(report.overspend),
            "remaining_overspend": self._scale(
                max(report.total_after - report.monthly_limit, ZERO)
            ),
            "savings_percent": savings_percent,
            "within_budget": report.overspend == ZERO,
        }

    def categories(self):
        return [
            {
                "name": item["name"],
                "color": item["color"],
                "count": item["count"],
                "avg_importance": Decimal(item["avg_importance"]),
                "share": Decimal(item["share"]),
                "before": self._scale(item["before"]),
                "after": self._scale(item["after"]),
            }
            for item in self.report.category_breakdown
        ]

    def recommendations(self):
        return [
            {
                "subscription": recommendation.subscription,
                "action": recommendation.action,
                "action_label": recommendation.get_action_display(),
                "saving": self._scale(recommendation.monthly_saving),
                "lost_value": recommendation.lost_value,
                "reason": recommendation.reason,
            }
            for recommendation in self.report.recommendations.select_related(
                "subscription__category"
            )
        ]

    def chart_data(self, categories):
        return {
            "currency": self.report.target_currency,
            "labels": [item["name"] for item in categories],
            "colors": [item["color"] for item in categories],
            "before": [float(item["before"]) for item in categories],
            "after": [float(item["after"]) for item in categories],
        }

    def context(self):
        categories = self.categories()
        return {
            "totals": self.totals(),
            "categories": categories,
            "recommendations": self.recommendations(),
            "chart_data": self.chart_data(categories),
            "horizon_label": self.report.get_horizon_display().lower(),
        }
