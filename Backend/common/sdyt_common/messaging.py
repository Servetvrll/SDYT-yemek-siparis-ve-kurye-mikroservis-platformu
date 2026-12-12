import json
import logging
import os
import time
import pika

from .correlation import get_correlation_id, set_correlation_id

logger = logging.getLogger("sdyt.messaging")

EXCHANGE_NAME = "sdyt.events"


def _get_connection():
    host = os.getenv("RABBITMQ_HOST", "127.0.0.1")
    port = int(os.getenv("RABBITMQ_PORT", "5672"))
    user = os.getenv("RABBITMQ_USER", "sdyt_rabbit")
    password = os.getenv("RABBITMQ_PASS", "sdyt_rabbit_pass")

    credentials = pika.PlainCredentials(user, password)
    params = pika.ConnectionParameters(
        host=host,
        port=port,
        credentials=credentials,
        heartbeat=60,
    )
    return pika.BlockingConnection(params)


def publish_event(routing_key: str, payload: dict) -> None:
    """RabbitMQ'ya olay yayınlar ve mevcut Correlation ID'yi mesaj başlığına ekler."""
    cid = get_correlation_id()
    connection = _get_connection()
    try:
        channel = connection.channel()
        channel.exchange_declare(
            exchange=EXCHANGE_NAME,
            exchange_type="topic",
            durable=True,
        )
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        properties = pika.BasicProperties(
            content_type="application/json",
            delivery_mode=2,  # Mesaj diskte kalıcı saklansın
            correlation_id=cid,
        )
        channel.basic_publish(
            exchange=EXCHANGE_NAME,
            routing_key=routing_key,
            body=body,
            properties=properties,
        )
        logger.info("Event yayınlandı: %s | payload=%s", routing_key, payload)
    finally:
        connection.close()


def consume_events(queue_name: str, routing_keys: list[str], callback) -> None:
    """Belirtilen olayları sürekli dinler; her mesajda Correlation ID'yi geri yükler."""
    while True:
        try:
            connection = _get_connection()
            channel = connection.channel()
            channel.exchange_declare(
                exchange=EXCHANGE_NAME,
                exchange_type="topic",
                durable=True,
            )
            channel.queue_declare(queue=queue_name, durable=True)
            for key in routing_keys:
                channel.queue_bind(
                    exchange=EXCHANGE_NAME,
                    queue=queue_name,
                    routing_key=key,
                )

            channel.basic_qos(prefetch_count=1)

            def _on_message(ch, method, properties, body):
                cid = properties.correlation_id if properties else None
                set_correlation_id(cid)
                try:
                    data = json.loads(body.decode("utf-8"))
                    logger.info("Event alındı: %s | payload=%s", method.routing_key, data)
                    callback(method.routing_key, data)
                    ch.basic_ack(delivery_tag=method.delivery_tag)
                except Exception as exc:
                    logger.exception("Event işlenirken hata (%s): %s", method.routing_key, exc)
                    ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)

            channel.basic_consume(queue=queue_name, on_message_callback=_on_message)
            logger.info("Kuyruk dinleniyor: %s -> %s", queue_name, routing_keys)
            channel.start_consuming()
        except pika.exceptions.AMQPConnectionError:
            logger.warning("RabbitMQ hazır değil, 3 sn sonra tekrar deneniyor...")
            time.sleep(3)