from django.urls import path

from . import views

app_name = "subscriptions"

urlpatterns = [
    path("", views.HomeView.as_view(), name="home"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
    path("subscriptions/", views.SubscriptionListView.as_view(), name="subscription_list"),
    path(
        "subscriptions/add/",
        views.SubscriptionCreateView.as_view(),
        name="subscription_add",
    ),
    path(
        "subscriptions/<int:pk>/edit/",
        views.SubscriptionUpdateView.as_view(),
        name="subscription_edit",
    ),
    path(
        "subscriptions/<int:pk>/delete/",
        views.SubscriptionDeleteView.as_view(),
        name="subscription_delete",
    ),
    path("reports/", views.ReportListView.as_view(), name="report_list"),
    path("reports/<int:pk>/", views.ReportDetailView.as_view(), name="report_detail"),
    path("rates/", views.RatesView.as_view(), name="rates"),
    path("rates/refresh/", views.RatesRefreshView.as_view(), name="rates_refresh"),
]
