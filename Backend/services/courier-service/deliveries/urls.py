from django.urls import path
from .views import (
    CourierListCreateView,
    CourierStatusUpdateView,
    DeliveryCompleteView,
    DeliveryListView,
    DeliveryPickupView,
)

urlpatterns = [
    path("couriers/", CourierListCreateView.as_view(), name="courier-list-create"),
    path("couriers/<int:pk>/status/", CourierStatusUpdateView.as_view(), name="courier-status"),
    path("deliveries/", DeliveryListView.as_view(), name="delivery-list"),
    path("deliveries/<int:pk>/pickup/", DeliveryPickupView.as_view(), name="delivery-pickup"),
    path("deliveries/<int:pk>/deliver/", DeliveryCompleteView.as_view(), name="delivery-deliver"),
]