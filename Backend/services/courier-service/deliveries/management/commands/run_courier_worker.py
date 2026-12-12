import logging
from django.core.management.base import BaseCommand
from django.db import transaction

from sdyt_common.messaging import consume_events, publish_event
from deliveries.models import Courier, Delivery

logger = logging.getLogger("sdyt.deliveries.worker")


def handle_order_accepted(data: dict):
    order_id = int(data["order_id"])
    restaurant_name = data.get("restaurant_name", "Restoran")
    delivery_address = data.get("delivery_address", "")

    # Idempotency: bu sipariş için zaten teslimat açıldıysa tekrar atama yapma
    if Delivery.objects.filter(order_id=order_id).exists():
        logger.info("Sipariş #%s için teslimat zaten mevcut.", order_id)
        return

    with transaction.atomic():
        # Eşzamanlı siparişlerde aynı kuryenin iki kez seçilmemesi için satır kilidi
        courier = (
            Courier.objects.select_for_update(skip_locked=True)
            .filter(status=Courier.Status.AVAILABLE)
            .order_by("updated_at", "id")
            .first()
        )

        if not courier:
            logger.warning("Sipariş #%s için müsait kurye BULUNAMADI (2. Saga telafisi tetikleniyor).", order_id)
            publish_event(
                "courier.not_available",
                {
                    "order_id": order_id,
                    "reason": "Bölgede müsait kurye bulunamadı.",
                },
            )
            return

        courier.status = Courier.Status.BUSY
        courier.save(update_fields=["status", "updated_at"])

        delivery = Delivery.objects.create(
            order_id=order_id,
            courier=courier,
            restaurant_name=restaurant_name,
            delivery_address=delivery_address,
            status=Delivery.Status.ASSIGNED,
        )

    logger.info(
        "Sipariş #%s -> Kurye #%s (%s) atandı (Teslimat #%s).",
        order_id,
        courier.id,
        courier.full_name,
        delivery.id,
    )
    publish_event(
        "courier.assigned",
        {
            "order_id": order_id,
            "delivery_id": delivery.id,
            "courier_id": courier.id,
            "courier_user_id": courier.user_id,
            "courier_name": courier.full_name,
        },
    )


def route_event(routing_key: str, data: dict):
    if routing_key == "order.accepted":
        handle_order_accepted(data)


class Command(BaseCommand):
    help = "RabbitMQ üzerinden order.accepted olaylarını dinleyip müsait kurye atar."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("courier-service RabbitMQ worker başlatıldı..."))
        consume_events(
            queue_name="courier_service_queue",
            routing_keys=["order.accepted"],
            callback=route_event,
        )