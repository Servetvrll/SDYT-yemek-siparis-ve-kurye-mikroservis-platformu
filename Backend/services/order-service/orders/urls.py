from django.urls import path
from .views import (
    MenuItemCreateView,
    OrderAcceptView,
    OrderDetailV1View,
    OrderDetailV2View,
    OrderListCreateView,
    OrderRejectView,
    RestaurantListCreateView,
)

urlpatterns = [
    path("v1/restaurants/", RestaurantListCreateView.as_view(), name="restaurant-list-create"),
    path("v1/restaurants/<int:restaurant_id>/menu-items/", MenuItemCreateView.as_view(), name="menu-item-create"),
    path("v1/orders/", OrderListCreateView.as_view(), name="order-list-create"),
    path("v1/orders/<int:pk>/", OrderDetailV1View.as_view(), name="order-detail-v1"),
    path("v2/orders/<int:pk>/", OrderDetailV2View.as_view(), name="order-detail-v2"),
    path("v1/orders/<int:pk>/accept/", OrderAcceptView.as_view(), name="order-accept"),
    path("v1/orders/<int:pk>/reject/", OrderRejectView.as_view(), name="order-reject"),
]