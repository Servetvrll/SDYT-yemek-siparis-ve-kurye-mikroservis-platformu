import logging
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from sdyt_common.auth import require_roles
from sdyt_common.messaging import publish_event

from .models import Courier, Delivery
from .serializers import (
    CourierSerializer,
    CourierStatusUpdateSerializer,
    DeliverySerializer,
)

logger = logging.getLogger("sdyt.deliveries")


def _check_delivery_owner(user, delivery: Delivery):
    if user.role == "ADMIN":
        return
    if user.role == "COURIER" and delivery.courier.user_id == int(user.id):
        return
    raise PermissionDenied("Sadece kendinize atanmış teslimatları güncelleyebilirsiniz.")


class CourierListCreateView(generics.ListCreateAPIView):
    serializer_class = CourierSerializer
    permission_classes = [IsAuthenticated, require_roles("COURIER", "ADMIN")]

    def get_queryset(self):
        user = self.request.user
        qs = Courier.objects.all().order_by("id")
        if user.role == "ADMIN":
            return qs
        return qs.filter(user_id=int(user.id))

    def perform_create(self, serializer):
        user = self.request.user
        # COURIER sadece kendi adına profil açabilir; ADMIN test/yönetim için user_id verebilir
        target_user_id = (
            int(user.id)
            if user.role == "COURIER"
            else serializer.validated_data.get("user_id", int(user.id))
        )
        if Courier.objects.filter(user_id=target_user_id).exists():
            raise ValidationError({"user_id": "Bu kullanıcı için kurye profili zaten mevcut."})
        courier = serializer.save(user_id=target_user_id)
        logger.info("Kurye profili oluşturuldu: Kurye #%s (user_id=%s)", courier.id, courier.user_id)


class CourierStatusUpdateView(APIView):
    permission_classes = [IsAuthenticated, require_roles("COURIER", "ADMIN")]

    @extend_schema(request=CourierStatusUpdateSerializer, responses=CourierSerializer)
    def patch(self, request, pk):
        courier = get_object_or_404(Courier, pk=pk)
        if request.user.role == "COURIER" and courier.user_id != int(request.user.id):
            raise PermissionDenied("Sadece kendi müsaitlik durumunuzu değiştirebilirsiniz.")
        if courier.status == Courier.Status.BUSY:
            raise ValidationError("Aktif teslimatı olan kuryenin durumu manuel değiştirilemez.")

        serializer = CourierStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        courier.status = serializer.validated_data["status"]
        courier.save(update_fields=["status", "updated_at"])
        logger.info("Kurye #%s durumu güncellendi -> %s", courier.id, courier.status)
        return Response(CourierSerializer(courier).data)


class DeliveryListView(generics.ListAPIView):
    serializer_class = DeliverySerializer
    permission_classes = [IsAuthenticated, require_roles("COURIER", "ADMIN")]

    def get_queryset(self):
        user = self.request.user
        qs = Delivery.objects.select_related("courier").order_by("-assigned_at")
        if user.role == "ADMIN":
            return qs
        return qs.filter(courier__user_id=int(user.id))


class DeliveryPickupView(APIView):
    permission_classes = [IsAuthenticated, require_roles("COURIER", "ADMIN")]

    @extend_schema(request=None, responses=DeliverySerializer)
    def post(self, request, pk):
        delivery = get_object_or_404(Delivery.objects.select_related("courier"), pk=pk)
        _check_delivery_owner(request.user, delivery)

        if delivery.status != Delivery.Status.ASSIGNED:
            raise ValidationError(
                f"'{delivery.status}' durumundaki teslimat restorandan alınamaz."
            )

        delivery.status = Delivery.Status.PICKED_UP
        delivery.picked_up_at = timezone.now()
        delivery.save(update_fields=["status", "picked_up_at"])

        logger.info("Sipariş #%s kurye tarafından restorandan ALINDI (Teslimat #%s).", delivery.order_id, delivery.id)
        publish_event(
            "delivery.picked_up",
            {
                "order_id": delivery.order_id,
                "delivery_id": delivery.id,
                "courier_user_id": delivery.courier.user_id,
                "courier_name": delivery.courier.full_name,
            },
        )
        return Response(DeliverySerializer(delivery).data)


class DeliveryCompleteView(APIView):
    permission_classes = [IsAuthenticated, require_roles("COURIER", "ADMIN")]

    @extend_schema(request=None, responses=DeliverySerializer)
    def post(self, request, pk):
        with transaction.atomic():
            delivery = get_object_or_404(
                Delivery.objects.select_related("courier").select_for_update(), pk=pk
            )
            _check_delivery_owner(request.user, delivery)

            if delivery.status != Delivery.Status.PICKED_UP:
                raise ValidationError(
                    f"'{delivery.status}' durumundaki teslimat tamamlanamaz (önce pickup yapılmalı)."
                )

            delivery.status = Delivery.Status.DELIVERED
            delivery.delivered_at = timezone.now()
            delivery.save(update_fields=["status", "delivered_at"])

            # Teslimat bitince kuryeyi tekrar müsait duruma çek
            courier = delivery.courier
            courier.status = Courier.Status.AVAILABLE
            courier.save(update_fields=["status", "updated_at"])

        logger.info("Sipariş #%s TESLİM EDİLDİ (Kurye #%s tekrar AVAILABLE).", delivery.order_id, courier.id)
        publish_event(
            "delivery.completed",
            {
                "order_id": delivery.order_id,
                "delivery_id": delivery.id,
                "courier_user_id": courier.user_id,
                "courier_name": courier.full_name,
            },
        )
        return Response(DeliverySerializer(delivery).data)