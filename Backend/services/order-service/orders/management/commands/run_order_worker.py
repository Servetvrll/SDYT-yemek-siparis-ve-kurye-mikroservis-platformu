import logging
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management.base import BaseCommand

from sdyt_common.messaging import consume_events, publish_event
from orders.models import Order

logger = logging.getLogger("sdyt.orders.worker")


def handle_payment_completed(data: dict):
    order_id = int(data["order_id"])
    payment_id = int(data["payment_id"])

    order = Order.objects.filter(id=order_id).first()
    if not order:
        logger.warning("Ödeme onayı gelen sipariş #%s bulunamadı.", order_id)
        return

    order.payment_id = payment_id
    order.save(update_fields=["payment_id", "updated_at"])

    try:
        order.transition_to(
            Order.Status.WAITING_RESTAURANT,
            note=f"Ödeme #{payment_id} onaylandı, restoran onayı bekleniyor.",
        )
        logger.info("Sipariş #%s -> WAITING_RESTAURANT (Ödeme #%s)", order_id, payment_id)
    except DjangoValidationError as exc:
        logger.warning("Sipariş #%s geçişi atlandı: %s", order_id, exc.messages)


def handle_payment_failed(data: dict):
    order_id = int(data["order_id"])
    payment_id = data.get("payment_id")
    reason = data.get("reason", "Ödeme reddedildi.")

    order = Order.objects.filter(id=order_id).first()
    if not order:
        logger.warning("Ödeme hatası gelen sipariş #%s bulunamadı.", order_id)
        return

    if payment_id is not None:
        order.payment_id = int(payment_id)
        order.save(update_fields=["payment_id", "updated_at"])

    try:
        order.transition_to(
            Order.Status.PAYMENT_FAILED,
            note=f"Ödeme başarısız: {reason}",
        )
        logger.warning("Sipariş #%s -> PAYMENT_FAILED (%s)", order_id, reason)
    except DjangoValidationError as exc:
        logger.warning("Sipariş #%s geçişi atlandı: %s", order_id, exc.messages)


def handle_payment_refunded(data: dict):
    order_id = int(data["order_id"])
    reason = data.get("reason", "Ücret iade edildi.")

    order = Order.objects.filter(id=order_id).first()
    if not order:
        logger.warning("İade onayı gelen sipariş #%s bulunamadı.", order_id)
        return

    target_status = (
        Order.Status.CANCELLED_NO_COURIER
        if order.status == Order.Status.REFUNDING_NO_COURIER
        else Order.Status.CANCELLED_REFUNDED
    )

    try:
        order.transition_to(
            target_status,
            note=f"Saga telafisi tamamlandı: {reason}",
        )
        logger.info("Sipariş #%s -> %s (Saga iade tamamlandı)", order_id, target_status)
    except DjangoValidationError as exc:
        logger.warning("Sipariş #%s iade geçişi atlandı: %s", order_id, exc.messages)


def handle_courier_assigned(data: dict):
    order_id = int(data["order_id"])
    courier_user_id = int(data["courier_user_id"])
    courier_name = data.get("courier_name", "Kurye")

    order = Order.objects.filter(id=order_id).first()
    if not order:
        logger.warning("Kurye atanan sipariş #%s bulunamadı.", order_id)
        return

    order.courier_id = courier_user_id
    order.save(update_fields=["courier_id", "updated_at"])

    try:
        order.transition_to(
            Order.Status.COURIER_ASSIGNED,
            note=f"Kurye atandı: {courier_name} (user_id={courier_user_id}).",
        )
        logger.info("Sipariş #%s -> COURIER_ASSIGNED (%s)", order_id, courier_name)
    except DjangoValidationError as exc:
        logger.warning("Sipariş #%s kurye atama geçişi atlandı: %s", order_id, exc.messages)


def handle_courier_not_available(data: dict):
    order_id = int(data["order_id"])
    reason = data.get("reason", "Müsait kurye bulunamadı.")

    order = Order.objects.filter(id=order_id).first()
    if not order:
        logger.warning("Kurye bulunamayan sipariş #%s bulunamadı.", order_id)
        return

    try:
        order.transition_to(
            Order.Status.REFUNDING_NO_COURIER,
            note=f"{reason} Saga iadesi başlatıldı.",
        )
        logger.warning("Sipariş #%s -> REFUNDING_NO_COURIER (Saga iadesi isteniyor)", order_id)
        publish_event(
            "order.refund_requested",
            {
                "order_id": order.id,
                "reason": reason,
            },
        )
    except DjangoValidationError as exc:
        logger.warning("Sipariş #%s kuryesizlik geçişi atlandı: %s", order_id, exc.messages)


def handle_delivery_picked_up(data: dict):
    order_id = int(data["order_id"])
    courier_name = data.get("courier_name", "Kurye")

    order = Order.objects.filter(id=order_id).first()
    if not order:
        return

    try:
        order.transition_to(
            Order.Status.ON_THE_WAY,
            note=f"{courier_name} siparişi restorandan aldı, yola çıktı.",
        )
        logger.info("Sipariş #%s -> ON_THE_WAY", order_id)
    except DjangoValidationError as exc:
        logger.warning("Sipariş #%s yolda geçişi atlandı: %s", order_id, exc.messages)


def handle_delivery_completed(data: dict):
    order_id = int(data["order_id"])
    courier_name = data.get("courier_name", "Kurye")

    order = Order.objects.filter(id=order_id).first()
    if not order:
        return

    try:
        order.transition_to(
            Order.Status.DELIVERED,
            note=f"{courier_name} siparişi müşteriye teslim etti.",
        )
        logger.info("Sipariş #%s -> DELIVERED", order_id)
    except DjangoValidationError as exc:
        logger.warning("Sipariş #%s teslim geçişi atlandı: %s", order_id, exc.messages)


def route_event(routing_key: str, data: dict):
    handlers = {
        "payment.completed": handle_payment_completed,
        "payment.failed": handle_payment_failed,
        "payment.refunded": handle_payment_refunded,
        "courier.assigned": handle_courier_assigned,
        "courier.not_available": handle_courier_not_available,
        "delivery.picked_up": handle_delivery_picked_up,
        "delivery.completed": handle_delivery_completed,
    }
    handler = handlers.get(routing_key)
    if handler:
        handler(data)


class Command(BaseCommand):
    help = "RabbitMQ üzerinden ödeme ve kurye olaylarını dinleyip sipariş durumunu günceller."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("order-service RabbitMQ worker başlatıldı..."))
        consume_events(
            queue_name="order_service_queue",
            routing_keys=[
                "payment.completed",
                "payment.failed",
                "payment.refunded",
                "courier.assigned",
                "courier.not_available",
                "delivery.picked_up",
                "delivery.completed",
            ],
            callback=route_event,
        )