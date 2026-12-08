"""Loading official exchange rates from the Central Bank of Russia.

``CbrClient`` talks to the API, ``RateRepository`` stores rates without duplicates,
``RateService`` combines them and falls back to saved rates when the API fails.
"""
import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from ..models import BudgetReport, CurrencyRate
from .exceptions import CbrApiError, RatesUnavailable

logger = logging.getLogger(__name__)

Source = BudgetReport.RatesSource


@dataclass(frozen=True)
class ParsedRate:
    char_code: str
    name: str
    nominal: int
    value: Decimal


@dataclass
class RatesSnapshot:
    """Rates ready for conversion: ``rates`` maps currency code to roubles per 1 unit."""

    rates: dict = field(default_factory=dict)
    rate_date: date | None = None
    source: str = Source.API
    warning: str = ""


class CbrClient:
    """HTTP client for https://www.cbr.ru/scripts/XML_daily.asp."""

    DATE_FORMAT = "%d.%m.%Y"

    def __init__(self, url=None, timeout=None):
        self.url = url or settings.CBR_DAILY_URL
        self.timeout = timeout or settings.CBR_TIMEOUT

    def fetch(self):
        """Download today's rates. Returns ``(rate_date, [ParsedRate, ...])``."""
        try:
            response = requests.get(self.url, timeout=self.timeout)
            response.raise_for_status()
        except requests.Timeout as exc:
            raise CbrApiError(f"ЦБ РФ не ответил за {self.timeout} с") from exc
        except requests.RequestException as exc:
            raise CbrApiError(f"Ошибка запроса к ЦБ РФ: {exc}") from exc
        return self.parse(response.content)

    @classmethod
    def parse(cls, content):
        """Validate the XML structure and convert it to ``ParsedRate`` objects."""
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            raise CbrApiError("ЦБ РФ вернул некорректный XML") from exc
        if root.tag != "ValCurs":
            raise CbrApiError("Неожиданная структура ответа ЦБ РФ")
        try:
            rate_date = datetime.strptime(root.get("Date", ""), cls.DATE_FORMAT).date()
        except ValueError as exc:
            raise CbrApiError("В ответе ЦБ РФ нет корректной даты") from exc

        rates = [cls._parse_valute(valute) for valute in root.findall("Valute")]
        if not rates:
            raise CbrApiError("В ответе ЦБ РФ нет курсов валют")
        return rate_date, rates

    @staticmethod
    def _parse_valute(valute):
        try:
            nominal = int(valute.findtext("Nominal"))
            value = Decimal(valute.findtext("Value").replace(",", "."))
            char_code = valute.findtext("CharCode").strip().upper()
            name = valute.findtext("Name", default=char_code).strip()
        except (TypeError, ValueError, AttributeError, InvalidOperation) as exc:
            raise CbrApiError("Некорректная запись о валюте в ответе ЦБ РФ") from exc
        if nominal < 1 or value <= 0 or len(char_code) != 3:
            raise CbrApiError(f"Недопустимые значения курса {char_code}")
        return ParsedRate(char_code=char_code, name=name, nominal=nominal, value=value)


class RateRepository:
    """Persistence of rates in the ``CurrencyRate`` model."""

    @transaction.atomic
    def save(self, rate_date, rates):
        """Insert or update rates; repeated calls for the same date never create duplicates."""
        for rate in rates:
            CurrencyRate.objects.update_or_create(
                char_code=rate.char_code,
                rate_date=rate_date,
                defaults={"name": rate.name, "nominal": rate.nominal, "value": rate.value},
            )
        return len(rates)

    def latest_queryset(self):
        """The most recent saved rate for every currency (one query with a subquery)."""
        newest = CurrencyRate.objects.filter(char_code=OuterRef("char_code")).order_by(
            "-rate_date"
        )
        return CurrencyRate.objects.filter(pk=Subquery(newest.values("pk")[:1])).order_by(
            "char_code"
        )

    def fetched_today(self):
        return CurrencyRate.objects.filter(fetched_at__date=timezone.localdate()).exists()

    def latest_snapshot(self, source):
        rates = list(self.latest_queryset())
        return RatesSnapshot(
            rates={rate.char_code: rate.rub_per_unit for rate in rates},
            rate_date=max((rate.rate_date for rate in rates), default=None),
            source=source,
        )


class RateService:
    """Gives actual rates: today's from DB, otherwise from the API, otherwise fallback."""

    def __init__(self, client=None, repository=None):
        self.client = client or CbrClient()
        self.repository = repository or RateRepository()

    def get_actual_rates(self):
        if self.repository.fetched_today():
            return self.repository.latest_snapshot(Source.DATABASE)
        return self.refresh()

    def refresh(self):
        """Force loading from the API; on any API error use the last saved rates."""
        try:
            rate_date, rates = self.client.fetch()
        except CbrApiError as exc:
            logger.warning("CBR API failed, using saved rates: %s", exc)
            return self._fallback(str(exc))
        self.repository.save(rate_date, rates)
        return self.repository.latest_snapshot(Source.API)

    def _fallback(self, reason):
        snapshot = self.repository.latest_snapshot(Source.FALLBACK)
        if not snapshot.rates:
            raise RatesUnavailable(
                f"{reason}. Сохранённых курсов нет — пересчёт валют невозможен."
            )
        snapshot.warning = (
            f"{reason}. Использованы сохранённые курсы на {snapshot.rate_date:%d.%m.%Y}."
        )
        return snapshot
