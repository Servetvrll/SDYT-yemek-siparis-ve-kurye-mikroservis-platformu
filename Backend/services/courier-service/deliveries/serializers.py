from rest_framework import serializers
from .models import Courier, Delivery


class CourierSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(required=False)

    class Meta:
        model = Courier
        fields = [
            "id",
            "user_id",
            "full_name",
            "vehicle_type",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class CourierStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[Courier.Status.AVAILABLE, Courier.Status.OFFLINE]
    )


class DeliverySerializer(serializers.ModelSerializer):
    courier_name = serializers.CharField(source="courier.full_name", read_only=True)
    courier_user_id = serializers.IntegerField(source="courier.user_id", read_only=True)

    class Meta:
        model = Delivery
        fields = [
            "id",
            "order_id",
            "courier",
            "courier_user_id",
            "courier_name",
            "restaurant_name",
            "delivery_address",
            "status",
            "assigned_at",
            "picked_up_at",
            "delivered_at",
        ]
        read_only_fields = fields