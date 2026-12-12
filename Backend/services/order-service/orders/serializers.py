from decimal import Decimal
from django.db import transaction
from rest_framework import serializers
import logging
import os
import requests
from sdyt_common.correlation import get_correlation_id
from .models import MenuItem, Order, OrderItem, OrderStateHistory, Restaurant


class MenuItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = MenuItem
        fields = ["id", "name", "description", "price", "is_available"]
        read_only_fields = ["id"]


class RestaurantSerializer(serializers.ModelSerializer):
    menu_items = MenuItemSerializer(many=True, read_only=True)

    class Meta:
        model = Restaurant
        fields = ["id", "name", "address", "owner_user_id", "is_active", "menu_items", "created_at"]
        read_only_fields = ["id", "owner_user_id", "created_at"]


class OrderItemCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["id", "menu_item_id", "item_name", "unit_price", "quantity"]


class OrderStateHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderStateHistory
        fields = ["from_status", "to_status", "note", "created_at"]


fee_logger = logging.getLogger("sdyt.orders.fee")


def fetch_delivery_fee(subtotal: Decimal, distance_km: float) -> Decimal:
    """Serverless fonksiyondan teslimat ücreti alır; erişilemezse 25.00 TL fallback döner."""
    url = os.getenv("DELIVERY_FEE_FN_URL", "http://127.0.0.1:8005/calculate")
    try:
        resp = requests.post(
            url,
            json={"subtotal": str(subtotal), "distance_km": distance_km},
            headers={"X-Correlation-ID": get_correlation_id()},
            timeout=2.0,
        )
        resp.raise_for_status()
        return Decimal(str(resp.json()["delivery_fee"]))
    except Exception as exc:
        fee_logger.warning(
            "delivery-fee-fn erişilemedi (%s), varsayılan 25.00 TL uygulanıyor.", exc
        )
        return Decimal("25.00")


class OrderCreateSerializer(serializers.Serializer):
    restaurant_id = serializers.IntegerField()
    delivery_address = serializers.CharField(max_length=300)
    distance_km = serializers.FloatField(default=3.0, min_value=0.1, max_value=50.0, required=False)
    items = OrderItemCreateSerializer(many=True, allow_empty=False)

    def validate(self, attrs):
        try:
            restaurant = Restaurant.objects.get(id=attrs["restaurant_id"], is_active=True)
        except Restaurant.DoesNotExist:
            raise serializers.ValidationError({"restaurant_id": "Aktif restoran bulunamadı."})

        resolved_items = []
        subtotal = Decimal("0.00")

        for item in attrs["items"]:
            try:
                menu_item = MenuItem.objects.get(
                    id=item["menu_item_id"],
                    restaurant=restaurant,
                    is_available=True,
                )
            except MenuItem.DoesNotExist:
                raise serializers.ValidationError(
                    {"items": f"Menü ürünü (id={item['menu_item_id']}) bu restoranda mevcut değil."}
                )

            # Fiyat istemciden değil her zaman sunucudan hesaplanır
            line_total = menu_item.price * item["quantity"]
            subtotal += line_total
            resolved_items.append((menu_item, item["quantity"]))

        attrs["restaurant"] = restaurant
        attrs["resolved_items"] = resolved_items
        attrs["subtotal"] = subtotal
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        request = self.context["request"]
        customer_id = int(request.user.id)
        subtotal = validated_data["subtotal"]
        # Serverless fonksiyonu ekleyene kadar varsayılan teslimat ücreti
        delivery_fee = fetch_delivery_fee(
        subtotal=subtotal,
        distance_km=validated_data.get("distance_km", 3.0),
    )

        order = Order.objects.create(
            customer_id=customer_id,
            restaurant=validated_data["restaurant"],
            delivery_address=validated_data["delivery_address"],
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            total_amount=subtotal + delivery_fee,
            status=Order.Status.PENDING_PAYMENT,
        )

        for menu_item, quantity in validated_data["resolved_items"]:
            OrderItem.objects.create(
                order=order,
                menu_item_id=menu_item.id,
                item_name=menu_item.name,
                unit_price=menu_item.price,
                quantity=quantity,
            )

        OrderStateHistory.objects.create(
            order=order,
            from_status="",
            to_status=Order.Status.PENDING_PAYMENT,
            note="Sipariş oluşturuldu, ödeme bekleniyor.",
        )
        return order


class OrderV1Serializer(serializers.ModelSerializer):
    """v1: Temel sipariş özeti."""

    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True)
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "customer_id",
            "restaurant",
            "restaurant_name",
            "delivery_address",
            "total_amount",
            "status",
            "items",
            "created_at",
        ]


class OrderV2Serializer(OrderV1Serializer):
    """v2: Ücret kırılımı, ödeme/kurye ID'leri ve Saga durum tarihçesi."""

    api_version = serializers.SerializerMethodField()
    state_history = OrderStateHistorySerializer(many=True, read_only=True)

    class Meta(OrderV1Serializer.Meta):
        fields = OrderV1Serializer.Meta.fields + [
            "api_version",
            "subtotal",
            "delivery_fee",
            "payment_id",
            "courier_id",
            "state_history",
            "updated_at",
        ]

    def get_api_version(self, obj) -> str:
        return "v2"