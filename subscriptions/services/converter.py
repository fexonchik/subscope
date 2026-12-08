"""Normalisation of subscription prices by billing period and currency."""
from decimal import ROUND_HALF_UP, Decimal

from ..models import BillingPeriod, Currency, Horizon
from .exceptions import RatesUnavailable

CENT = Decimal("0.01")

# Price per billing period x factor = price per month.
MONTHLY_FACTORS = {
    BillingPeriod.WEEK: Decimal(52) / Decimal(12),
    BillingPeriod.MONTH: Decimal(1),
    BillingPeriod.QUARTER: Decimal(1) / Decimal(3),
    BillingPeriod.YEAR: Decimal(1) / Decimal(12),
}

HORIZON_MONTHS = {
    Horizon.MONTH: 1,
    Horizon.YEAR: 12,
}


def money(amount):
    """Round a Decimal to kopecks/cents."""
    return Decimal(amount).quantize(CENT, rounding=ROUND_HALF_UP)


class CurrencyConverter:
    """Converts amounts between currencies through the rouble using CBR rates."""

    def __init__(self, rates):
        self._rub_per_unit = {Currency.RUB.value: Decimal(1), **rates}

    def rub_per_unit(self, currency):
        try:
            return self._rub_per_unit[currency]
        except KeyError as exc:
            raise RatesUnavailable(f"Нет курса ЦБ РФ для валюты {currency}") from exc

    def convert(self, amount, from_currency, to_currency):
        """``amount`` in ``from_currency`` -> ``to_currency`` (not rounded)."""
        if from_currency == to_currency:
            return Decimal(amount)
        rub = Decimal(amount) * self.rub_per_unit(from_currency)
        return rub / self.rub_per_unit(to_currency)
