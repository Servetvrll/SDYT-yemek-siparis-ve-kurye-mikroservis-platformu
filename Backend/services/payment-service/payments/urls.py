from django.urls import path
from .views import PaymentByOrderView, PaymentListView

urlpatterns = [
    path("", PaymentListView.as_view(), name="payment-list"),
    path("by-order/<int:order_id>/", PaymentByOrderView.as_view(), name="payment-by-order"),
]