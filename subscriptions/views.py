"""Thin views: validate forms, call services, render prepared results."""
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
    View,
)

from .forms import BudgetAnalysisForm, RegisterForm, SubscriptionFilterForm, SubscriptionForm
from .models import BudgetReport, Subscription
from .services.cbr_client import RateRepository, RateService
from .services.exceptions import RatesUnavailable
from .services.report import ReportBuilder, ReportPresenter
from .services.selectors import (
    categories_of,
    filter_subscriptions,
    subscription_summary,
    user_subscriptions,
)


class HomeView(TemplateView):
    template_name = "subscriptions/home.html"

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("subscriptions:dashboard")
        return super().get(request, *args, **kwargs)


class RegisterView(CreateView):
    form_class = RegisterForm
    template_name = "registration/register.html"
    success_url = reverse_lazy("subscriptions:subscription_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        messages.success(self.request, "Аккаунт создан. Добавьте свои подписки.")
        return response


class DashboardView(LoginRequiredMixin, FormView):
    """Main scenario: analysis parameters -> ReportBuilder -> redirect to the report."""

    template_name = "subscriptions/dashboard.html"
    form_class = BudgetAnalysisForm
    initial = {"monthly_limit": 5000}

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["categories"] = categories_of(self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["summary"] = subscription_summary(self.request.user)
        context["recent_reports"] = self.request.user.reports.all()[:5]
        return context

    def form_valid(self, form):
        try:
            result = ReportBuilder().build(self.request.user, **form.cleaned_data)
        except RatesUnavailable as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        if result.warning:
            messages.warning(self.request, result.warning)
        return redirect(result.report)


class OwnedSubscriptionMixin(LoginRequiredMixin):
    """Restricts every subscription query to the current user (others get 404)."""

    model = Subscription
    success_url = reverse_lazy("subscriptions:subscription_list")

    def get_queryset(self):
        return user_subscriptions(self.request.user)


class SubscriptionListView(OwnedSubscriptionMixin, ListView):
    template_name = "subscriptions/subscription_list.html"
    context_object_name = "subscriptions"
    paginate_by = 20

    def get_queryset(self):
        self.filter_form = SubscriptionFilterForm(self.request.GET or None)
        queryset = super().get_queryset()
        if self.filter_form.is_valid():
            queryset = filter_subscriptions(queryset, self.filter_form.cleaned_data)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_form"] = self.filter_form
        params = self.request.GET.copy()
        params.pop("page", None)
        context["query_string"] = params.urlencode()
        return context


class SubscriptionCreateView(OwnedSubscriptionMixin, CreateView):
    form_class = SubscriptionForm
    template_name = "subscriptions/subscription_form.html"

    def form_valid(self, form):
        form.instance.owner = self.request.user
        messages.success(self.request, f"Подписка «{form.instance.name}» добавлена.")
        return super().form_valid(form)


class SubscriptionUpdateView(OwnedSubscriptionMixin, UpdateView):
    form_class = SubscriptionForm
    template_name = "subscriptions/subscription_form.html"

    def form_valid(self, form):
        messages.success(self.request, f"Подписка «{form.instance.name}» сохранена.")
        return super().form_valid(form)


class SubscriptionDeleteView(OwnedSubscriptionMixin, DeleteView):
    template_name = "subscriptions/subscription_confirm_delete.html"

    def form_valid(self, form):
        messages.success(self.request, f"Подписка «{self.object.name}» удалена.")
        return super().form_valid(form)


class OwnedReportMixin(LoginRequiredMixin):
    model = BudgetReport

    def get_queryset(self):
        return BudgetReport.objects.filter(owner=self.request.user)


class ReportListView(OwnedReportMixin, ListView):
    template_name = "subscriptions/report_list.html"
    context_object_name = "reports"
    paginate_by = 15


class ReportDetailView(OwnedReportMixin, DetailView):
    template_name = "subscriptions/report_detail.html"
    context_object_name = "report"

    def get_queryset(self):
        return super().get_queryset().prefetch_related(
            "excluded_categories", "priority_categories"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(ReportPresenter(self.object).context())
        return context


class RatesView(TemplateView):
    template_name = "subscriptions/rates.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rates"] = RateRepository().latest_queryset()
        return context


class RatesRefreshView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        try:
            snapshot = RateService().refresh()
        except RatesUnavailable as exc:
            messages.error(request, str(exc))
        else:
            if snapshot.warning:
                messages.warning(request, snapshot.warning)
            else:
                messages.success(
                    request, f"Курсы ЦБ РФ на {snapshot.rate_date:%d.%m.%Y} обновлены."
                )
        return redirect("subscriptions:rates")
