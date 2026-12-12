import logging
from decimal import Decimal
from django.core.management.base import BaseCommand

from sdyt_common.messaging import consume_events, publish_event
from payments.models import Payment

logger = logging.getLogger("sdyt.payments")

MAX_SIMULATED_LIMIT = Decimal("5000.00")


def handle_order_created(data: dict):
    order_id = int(data["order_id"])
    customer_id = int(data["customer_id"])
    amount = Decimal(str(data["total_amount"]))

    # Idempotency: aynı sipariş için ödeme daha önce işlendiyse tekrar çekme
    existing = Payment.objects.filter(order_id=order_id).first()
    if existing:
        logger.info("Sipariş #%s için ödeme zaten işlenmiş (%s).", order_id, existing.status)
        return

    if amount > MAX_SIMULATED_LIMIT:
        payment = Payment.objects.create(
            order_id=order_id,
            customer_id=customer_id,
            amount=amount,
            status=Payment.Status.FAILED,
            failure_reason=f"Simüle kart limiti ({MAX_SIMULATED_LIMIT} TL) aşıldı.",
        )
        logger.warning("Sipariş #%s ödemesi BAŞARISIZ (Tutar=%s)", order_id, amount)
        publish_event(
            "payment.failed",
            {
                "order_id": order_id,
                "payment_id": payment.id,
                "reason": payment.failure_reason,
            },
        )
        return

    payment = Payment.objects.create(
        order_id=order_id,
        customer_id=customer_id,
        amount=amount,
        status=Payment.Status.SUCCEEDED,
    )
    logger.info("Sipariş #%s ödemesi ONAYLANDI (Ödeme #%s, Tutar=%s)", order_id, payment.id, amount)
    publish_event(
        "payment.completed",
        {
            "order_id": order_id,
            "payment_id": payment.id,
            "amount": str(amount),
        },
    )


def handle_refund_requested(data: dict):
    order_id = int(data["order_id"])
    reason = data.get("reason", "Saga telafi iadesi")

    payment = Payment.objects.filter(order_id=order_id).first()
    if not payment:
        logger.warning("İade istenen sipariş #%s için ödeme kaydı bulunamadı.", order_id)
        return

    if payment.status == Payment.Status.REFUNDED:
        logger.info("Sipariş #%s ödemesi zaten iade edilmiş.", order_id)
        return

    if payment.status != Payment.Status.SUCCEEDED:
        logger.warning("Sipariş #%s ödemesi iade edilebilir durumda değil (%s).", order_id, payment.status)
        return

    payment.status = Payment.Status.REFUNDED
    payment.refund_reason = reason
    payment.save(update_fields=["status", "refund_reason", "updated_at"])

    logger.info("Sipariş #%s ödemesi İADE EDİLDİ (Ödeme #%s, Neden=%s)", order_id, payment.id, reason)
    publish_event(
        "payment.refunded",
        {
            "order_id": order_id,
            "payment_id": payment.id,
            "amount": str(payment.amount),
            "reason": reason,
        },
    )


def route_event(routing_key: str, data: dict):
    if routing_key == "order.created":
        handle_order_created(data)
    elif routing_key == "order.refund_requested":
        handle_refund_requested(data)


class Command(BaseCommand):
    help = "RabbitMQ üzerinden sipariş ödeme ve iade olaylarını dinler."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("payment-service RabbitMQ worker başlatıldı..."))
        consume_events(
            queue_name="payment_service_queue",
            routing_keys=["order.created", "order.refund_requested"],
            callback=route_event,
        )