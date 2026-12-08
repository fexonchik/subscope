from django.core.management.base import BaseCommand, CommandError

from subscriptions.services.cbr_client import RateService
from subscriptions.services.exceptions import RatesUnavailable


class Command(BaseCommand):
    help = "Load today's exchange rates from the CBR API (safe to run repeatedly)."

    def handle(self, *args, **options):
        try:
            snapshot = RateService().refresh()
        except RatesUnavailable as exc:
            raise CommandError(str(exc)) from exc
        if snapshot.warning:
            self.stdout.write(self.style.WARNING(snapshot.warning))
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Saved {len(snapshot.rates)} rates for {snapshot.rate_date:%d.%m.%Y}."
                )
            )
