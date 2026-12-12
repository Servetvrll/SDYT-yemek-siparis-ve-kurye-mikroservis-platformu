from django.db import models


class Courier(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Müsait"
        BUSY = "BUSY", "Teslimatta"
        OFFLINE = "OFFLINE", "Çevrimdışı"

    # auth-service kullanıcısının ID'si
    user_id = models.IntegerField(unique=True)
    full_name = models.CharField(max_length=150)
    vehicle_type = models.CharField(max_length=50, default="Motor")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.AVAILABLE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Kurye #{self.id} - {self.full_name} ({self.status})"


class Delivery(models.Model):
    class Status(models.TextChoices):
        ASSIGNED = "ASSIGNED", "Kurye Atandı"
        PICKED_UP = "PICKED_UP", "Yolda (Restorandan Alındı)"
        DELIVERED = "DELIVERED", "Teslim Edildi"

    order_id = models.IntegerField(unique=True)
    courier = models.ForeignKey(
        Courier, on_delete=models.PROTECT, related_name="deliveries"
    )
    restaurant_name = models.CharField(max_length=150)
    delivery_address = models.CharField(max_length=300)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ASSIGNED
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    picked_up_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Teslimat #{self.id} | Sipariş #{self.order_id} ({self.status})"