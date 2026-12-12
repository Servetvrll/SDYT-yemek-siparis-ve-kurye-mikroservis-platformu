from django.db import models


class Payment(models.Model):
    class Status(models.TextChoices):
        SUCCEEDED = "SUCCEEDED", "Başarılı"
        FAILED = "FAILED", "Başarısız"
        REFUNDED = "REFUNDED", "İade Edildi"

    # order-service ve auth-service kayıtlarına yalnızca ID referansı
    order_id = models.IntegerField(unique=True)
    customer_id = models.IntegerField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status.choices)
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    refund_reason = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Ödeme #{self.id} | Sipariş #{self.order_id} ({self.status})"