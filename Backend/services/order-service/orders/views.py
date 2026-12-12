import logging
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from sdyt_common.auth import require_roles
from sdyt_common.messaging import publish_event

from .models import MenuItem, Order, Restaurant
from .serializers import (
    MenuItemSerializer,
    OrderCreateSerializer,
    OrderV1Serializer,
    OrderV2Serializer,
    RestaurantSerializer,
)

logger = logging.getLogger("sdyt.orders")


def _check_order_access(user, order: Order):
    """Kullanıcının yalnızca kendiyle ilgili siparişi görmesini sağlar."""
    user_id = int(user.id)
    role = user.role
    if role == "ADMIN":
        return
    if role == "CUSTOMER" and order.customer_id == user_id:
        return
    if role == "RESTAURANT" and order.restaurant.owner_user_id == user_id:
        return
    if role == "COURIER" and order.courier_id == user_id:
        return
    raise PermissionDenied("Bu siparişe erişim yetkiniz yok.")


class RestaurantListCreateView(generics.ListCreateAPIView):
    queryset = Restaurant.objects.prefetch_related("menu_items").filter(is_active=True)
    serializer_class = RestaurantSerializer

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated(), require_roles("RESTAURANT", "ADMIN")()]

    def perform_create(self, serializer):
        serializer.save(owner_user_id=int(self.request.user.id))


class MenuItemCreateView(generics.CreateAPIView):
    serializer_class = MenuItemSerializer
    permission_classes = [IsAuthenticated, require_roles("RESTAURANT", "ADMIN")]

    def perform_create(self, serializer):
        restaurant = get_object_or_404(Restaurant, id=self.kwargs["restaurant_id"])
        if self.request.user.role == "RESTAURANT" and restaurant.owner_user_id != int(self.request.user.id):
            raise PermissionDenied("Sadece kendi restoranınıza menü ürünü ekleyebilirsiniz.")
        serializer.save(restaurant=restaurant)


class OrderListCreateView(generics.ListCreateAPIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), require_roles("CUSTOMER", "ADMIN")()]
        return [IsAuthenticated()]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return OrderCreateSerializer
        return OrderV1Serializer

    def get_queryset(self):
        user = self.request.user
        user_id = int(user.id)
        qs = Order.objects.select_related("restaurant").prefetch_related("items").order_by("-created_at")

        if user.role == "ADMIN":
            return qs
        if user.role == "CUSTOMER":
            return qs.filter(customer_id=user_id)
        if user.role == "RESTAURANT":
            return qs.filter(restaurant__owner_user_id=user_id)
        if user.role == "COURIER":
            return qs.filter(courier_id=user_id)
        return qs.none()

    def create(self, request, *args, **kwargs):
        serializer = OrderCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        order = serializer.save()

        logger.info("Sipariş #%s oluşturuldu (Müşteri=%s, Tutar=%s)", order.id, order.customer_id, order.total_amount)
        publish_event(
            "order.created",
            {
                "order_id": order.id,
                "customer_id": order.customer_id,
                "restaurant_id": order.restaurant_id,
                "total_amount": str(order.total_amount),
            },
        )
        return Response(OrderV1Serializer(order).data, status=status.HTTP_201_CREATED)


class OrderDetailV1View(generics.RetrieveAPIView):
    queryset = Order.objects.select_related("restaurant").prefetch_related("items")
    serializer_class = OrderV1Serializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        order = super().get_object()
        _check_order_access(self.request.user, order)
        return order


class OrderDetailV2View(generics.RetrieveAPIView):
    queryset = Order.objects.select_related("restaurant").prefetch_related("items", "state_history")
    serializer_class = OrderV2Serializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        order = super().get_object()
        _check_order_access(self.request.user, order)
        return order


class OrderAcceptView(APIView):
    permission_classes = [IsAuthenticated, require_roles("RESTAURANT", "ADMIN")]

    @extend_schema(request=None, responses=OrderV2Serializer)
    def post(self, request, pk):
        order = get_object_or_404(Order.objects.select_related("restaurant"), pk=pk)
        if request.user.role == "RESTAURANT" and order.restaurant.owner_user_id != int(request.user.id):
            raise PermissionDenied("Sadece kendi restoranınızın siparişini onaylayabilirsiniz.")
        try:
            order.transition_to(Order.Status.PREPARING, note="Restoran siparişi onayladı.")
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages)

        logger.info("Sipariş #%s restoran tarafından ONAYLANDI.", order.id)
        publish_event(
            "order.accepted",
            {
                "order_id": order.id,
                "restaurant_id": order.restaurant_id,
                "restaurant_name": order.restaurant.name,
                "delivery_address": order.delivery_address,
            },
        )
        return Response(OrderV2Serializer(order).data)


class OrderRejectView(APIView):
    permission_classes = [IsAuthenticated, require_roles("RESTAURANT", "ADMIN")]

    @extend_schema(request=None, responses=OrderV2Serializer)
    def post(self, request, pk):
        order = get_object_or_404(Order.objects.select_related("restaurant"), pk=pk)
        if request.user.role == "RESTAURANT" and order.restaurant.owner_user_id != int(request.user.id):
            raise PermissionDenied("Sadece kendi restoranınızın siparişini reddedebilirsiniz.")
        try:
            order.transition_to(Order.Status.REFUNDING, note="Restoran reddetti, Saga iadesi başlatıldı.")
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages)

        logger.info("Sipariş #%s restoran tarafından REDDEDİLDİ (Saga iadesi).", order.id)
        publish_event(
            "order.refund_requested",
            {
                "order_id": order.id,
                "reason": "Restoran siparişi reddetti.",
            },
        )
        return Response(OrderV2Serializer(order).data)