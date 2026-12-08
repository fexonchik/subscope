"""User input: Django forms with server-side validation only."""
from decimal import Decimal

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import Category, Currency, Horizon, Subscription

MAX_MONTHLY_LIMIT = Decimal("100000000")


class BootstrapFormMixin:
    """Adds Bootstrap 5 CSS classes to every widget."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)):
                css = "form-check-input"
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css = "form-select"
            else:
                css = "form-control"
            widget.attrs.setdefault("class", css)


class SubscriptionForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Subscription
        fields = [
            "name",
            "category",
            "price",
            "currency",
            "billing_period",
            "importance",
            "alternative_name",
            "alternative_price",
            "started_at",
            "is_active",
        ]
        widgets = {
            "started_at": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "price": forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
            "alternative_price": forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
            "importance": forms.NumberInput(attrs={"min": 1, "max": 5}),
        }

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_price(self):
        price = self.cleaned_data["price"]
        if price is not None and price <= 0:
            raise forms.ValidationError("Цена должна быть больше нуля.")
        return price

    def clean_alternative_price(self):
        alternative_price = self.cleaned_data.get("alternative_price")
        if alternative_price is not None and alternative_price <= 0:
            raise forms.ValidationError("Цена альтернативы должна быть больше нуля.")
        return alternative_price

    def clean(self):
        cleaned = super().clean()
        price = cleaned.get("price")
        alternative_name = (cleaned.get("alternative_name") or "").strip()
        alternative_price = cleaned.get("alternative_price")
        if bool(alternative_name) != (alternative_price is not None):
            raise forms.ValidationError(
                "Для альтернативы укажите и название, и цену (или оставьте оба поля пустыми)."
            )
        if price and alternative_price is not None and alternative_price >= price:
            self.add_error("alternative_price", "Альтернатива должна быть дешевле текущей цены.")
        cleaned["alternative_name"] = alternative_name
        return cleaned


class BudgetAnalysisForm(BootstrapFormMixin, forms.Form):
    monthly_limit = forms.DecimalField(
        label="Лимит бюджета в месяц",
        max_digits=12,
        decimal_places=2,
        help_text="В валюте отчёта. 0 — показать, что отключить, чтобы не тратить ничего.",
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
    )
    target_currency = forms.ChoiceField(
        label="Валюта отчёта", choices=Currency.choices, initial=Currency.RUB
    )
    horizon = forms.ChoiceField(label="Горизонт", choices=Horizon.choices, initial=Horizon.MONTH)
    excluded_categories = forms.ModelMultipleChoiceField(
        label="Исключить из анализа",
        queryset=Category.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Эти траты не учитываются вовсе.",
    )
    priority_categories = forms.ModelMultipleChoiceField(
        label="Приоритетные (не трогать)",
        queryset=Category.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Учитываются в тратах, но не предлагаются к отключению.",
    )

    def __init__(self, *args, categories=None, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = categories if categories is not None else Category.objects.all()
        self.fields["excluded_categories"].queryset = queryset
        self.fields["priority_categories"].queryset = queryset

    def clean_monthly_limit(self):
        limit = self.cleaned_data["monthly_limit"]
        if limit < 0:
            raise forms.ValidationError("Бюджет не может быть отрицательным.")
        if limit > MAX_MONTHLY_LIMIT:
            raise forms.ValidationError("Слишком большой лимит бюджета.")
        return limit

    def clean(self):
        cleaned = super().clean()
        excluded = set(cleaned.get("excluded_categories") or [])
        priority = set(cleaned.get("priority_categories") or [])
        overlap = excluded & priority
        if overlap:
            names = ", ".join(sorted(category.name for category in overlap))
            raise forms.ValidationError(
                f"Категория не может быть одновременно исключённой и приоритетной: {names}."
            )
        return cleaned


class SubscriptionFilterForm(BootstrapFormMixin, forms.Form):
    ORDERING_CHOICES = [
        ("name", "По названию"),
        ("-importance", "Сначала важные"),
        ("importance", "Сначала неважные"),
        ("-created_at", "Сначала новые"),
    ]

    q = forms.CharField(label="Поиск", required=False, max_length=100)
    category = forms.ModelChoiceField(
        label="Категория", queryset=Category.objects.all(), required=False, empty_label="Все"
    )
    currency = forms.ChoiceField(
        label="Валюта", choices=[("", "Все")] + list(Currency.choices), required=False
    )
    only_active = forms.BooleanField(label="Только активные", required=False)
    ordering = forms.ChoiceField(label="Сортировка", choices=ORDERING_CHOICES, required=False)


class RegisterForm(BootstrapFormMixin, UserCreationForm):
    email = forms.EmailField(label="Email", required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")
