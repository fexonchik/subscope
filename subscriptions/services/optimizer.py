"""Subscription analytics and budget optimisation.

``SubscriptionAnalyzer`` turns the user's subscriptions into monthly costs in one currency
(ORM annotations + aggregations), ``BudgetOptimizer`` chooses which subscriptions to cancel
or downgrade so that monthly spending fits the limit while losing as little value as possible.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Case, Count, DecimalField, F, Sum, Value, When

from ..models import Recommendation, Subscription
from .converter import MONTHLY_FACTORS, money

ZERO = Decimal("0")
FACTOR_FIELD = DecimalField(max_digits=24, decimal_places=10)

# Downgrading to a cheaper plan keeps most of the service: only 30% of its value is lost.
REPLACE_LOSS_SHARE = Decimal("0.3")


def monthly_expression(price_field):
    """ORM expression: ``price_field`` normalised to one month by billing period."""
    factor = Case(
        *[
            When(billing_period=period, then=Value(factor, output_field=FACTOR_FIELD))
            for period, factor in MONTHLY_FACTORS.items()
        ],
        output_field=FACTOR_FIELD,
    )
    return F(price_field) * factor


@dataclass(frozen=True)
class SubscriptionCost:
    subscription: Subscription
    monthly_cost: Decimal
    alternative_monthly_cost: Decimal | None = None

    @property
    def category_id(self):
        return self.subscription.category_id

    @property
    def importance(self):
        return Decimal(self.subscription.importance)


@dataclass(frozen=True)
class CategoryStat:
    category_id: int
    name: str
    color: str
    count: int
    monthly_total: Decimal
    avg_importance: Decimal
    share: Decimal


class SubscriptionAnalyzer:
    """Monthly costs of a user's active subscriptions in the target currency."""

    def __init__(self, owner, converter, target_currency, excluded_categories=()):
        self.owner = owner
        self.converter = converter
        self.target_currency = target_currency
        self.excluded_categories = list(excluded_categories)

    def queryset(self):
        return (
            Subscription.objects.filter(owner=self.owner, is_active=True)
            .exclude(category__in=self.excluded_categories)
            .select_related("category")
            .annotate(
                monthly_price=monthly_expression("price"),
                alternative_monthly_price=monthly_expression("alternative_price"),
            )
        )

    def _to_target(self, amount, currency):
        return self.converter.convert(amount, currency, self.target_currency)

    def subscription_costs(self):
        costs = []
        for subscription in self.queryset():
            alternative = subscription.alternative_monthly_price
            costs.append(
                SubscriptionCost(
                    subscription=subscription,
                    monthly_cost=money(
                        self._to_target(subscription.monthly_price, subscription.currency)
                    ),
                    alternative_monthly_cost=(
                        None
                        if alternative is None
                        else money(self._to_target(alternative, subscription.currency))
                    ),
                )
            )
        return costs

    def category_stats(self):
        """Per-category totals: SQL groups by category and currency, Python converts currencies."""
        rows = (
            self.queryset()
            .values("category_id", "category__name", "category__color", "currency")
            .annotate(
                monthly_total=Sum("monthly_price"),
                count=Count("id"),
                importance_sum=Sum("importance"),
            )
            .order_by("category__name")
        )
        grouped = {}
        for row in rows:
            entry = grouped.setdefault(
                row["category_id"],
                {
                    "name": row["category__name"],
                    "color": row["category__color"],
                    "total": ZERO,
                    "count": 0,
                    "importance_sum": 0,
                },
            )
            entry["total"] += self._to_target(row["monthly_total"], row["currency"])
            entry["count"] += row["count"]
            entry["importance_sum"] += row["importance_sum"]

        grand_total = sum((entry["total"] for entry in grouped.values()), ZERO)
        stats = [
            CategoryStat(
                category_id=category_id,
                name=entry["name"],
                color=entry["color"],
                count=entry["count"],
                monthly_total=money(entry["total"]),
                avg_importance=money(Decimal(entry["importance_sum"]) / entry["count"]),
                share=money(entry["total"] * 100 / grand_total) if grand_total else ZERO,
            )
            for category_id, entry in grouped.items()
        ]
        return sorted(stats, key=lambda stat: stat.monthly_total, reverse=True)


@dataclass(frozen=True)
class Action:
    cost: SubscriptionCost
    kind: str
    saving: Decimal
    lost_value: Decimal

    @property
    def efficiency(self):
        """Money saved per unit of lost value: the greedy selection criterion."""
        return self.saving / self.lost_value


@dataclass
class OptimizationResult:
    total_before: Decimal
    monthly_limit: Decimal
    actions: list = field(default_factory=list)

    @property
    def savings(self):
        return sum((action.saving for action in self.actions), ZERO)

    @property
    def total_after(self):
        return self.total_before - self.savings

    @property
    def overspend(self):
        return max(self.total_before - self.monthly_limit, ZERO)

    @property
    def remaining_overspend(self):
        return max(self.total_after - self.monthly_limit, ZERO)

    @property
    def limit_reachable(self):
        return self.remaining_overspend == ZERO


class BudgetOptimizer:
    """Greedy selection of cancel/replace actions that closes the overspend.

    1. overspend = total - limit; nothing to do if it is not positive.
    2. Each non-protected subscription has options: replace (if a cheaper plan exists)
       and cancel. Lost value: cancel = importance, replace = importance x 0.3.
    3. Repeatedly apply the step with the best ``extra saving / extra lost value``
       (a replaced subscription may later be upgraded to cancel) until the overspend is closed.
    4. Prune: starting from the least efficient action, drop it or downgrade cancel to
       replace if the limit is still met without it.
    """

    def __init__(self, monthly_limit, protected_category_ids=()):
        self.monthly_limit = Decimal(monthly_limit)
        self.protected_category_ids = set(protected_category_ids)

    def optimize(self, costs):
        total = sum((cost.monthly_cost for cost in costs), ZERO)
        overspend = max(total - self.monthly_limit, ZERO)
        plan = {}
        if overspend > ZERO:
            options = {
                cost.subscription.pk: self._options(cost)
                for cost in costs
                if cost.category_id not in self.protected_category_ids
            }
            self._select(plan, options, overspend)
            self._prune(plan, overspend)
        actions = sorted(plan.values(), key=lambda action: action.saving, reverse=True)
        return OptimizationResult(
            total_before=total, monthly_limit=self.monthly_limit, actions=actions
        )

    @staticmethod
    def _replace_option(cost):
        alternative = cost.alternative_monthly_cost
        if alternative is None or alternative >= cost.monthly_cost:
            return None
        return Action(
            cost=cost,
            kind=Recommendation.Action.REPLACE,
            saving=cost.monthly_cost - alternative,
            lost_value=cost.importance * REPLACE_LOSS_SHARE,
        )

    @staticmethod
    def _cancel_option(cost):
        return Action(
            cost=cost,
            kind=Recommendation.Action.CANCEL,
            saving=cost.monthly_cost,
            lost_value=cost.importance,
        )

    def _options(self, cost):
        replace = self._replace_option(cost)
        cancel = self._cancel_option(cost)
        return [replace, cancel] if replace else [cancel]

    @staticmethod
    def _saved(plan):
        return sum((action.saving for action in plan.values()), ZERO)

    @staticmethod
    def _best_step(plan, options):
        best, best_key = None, None
        for pk, subscription_options in options.items():
            current = plan.get(pk)
            base_saving = current.saving if current else ZERO
            base_loss = current.lost_value if current else ZERO
            for option in subscription_options:
                extra_saving = option.saving - base_saving
                if extra_saving <= ZERO:
                    continue
                key = (extra_saving / (option.lost_value - base_loss), extra_saving)
                if best_key is None or key > best_key:
                    best, best_key = option, key
        return best

    def _select(self, plan, options, overspend):
        while self._saved(plan) < overspend:
            step = self._best_step(plan, options)
            if step is None:
                return
            plan[step.cost.subscription.pk] = step

    def _prune(self, plan, overspend):
        for action in sorted(plan.values(), key=lambda item: item.efficiency):
            pk = action.cost.subscription.pk
            saved_without = self._saved(plan) - action.saving
            if saved_without >= overspend:
                del plan[pk]
                continue
            replace = self._replace_option(action.cost)
            if (
                action.kind == Recommendation.Action.CANCEL
                and replace
                and saved_without + replace.saving >= overspend
            ):
                plan[pk] = replace
