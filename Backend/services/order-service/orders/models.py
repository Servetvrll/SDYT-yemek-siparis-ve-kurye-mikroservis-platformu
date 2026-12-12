from django.core.exceptions import ValidationError
from django.db import models


class Restaurant(models.Model):
    name = models.CharField(max_length=150)
    address = models.CharField(max_length=255)
    # auth-service'teki kullanıcının ID'si (ForeignKey değil!)
    owner_user_id = models.IntegerField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class MenuItem(models.Model):
    # Aynı servis içinde olduğu için burada yerel ForeignKey kullanabiliriz
    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.CASCADE, related_name="menu_items"
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, default="")
    price = models.DecimalField(max_digits=10, decimal_places=2)
    is_available = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.restaurant.name} - {self.name}"


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING_PAYMENT = "PENDING_PAYMENT", "Ödeme Bekleniyor"
        PAYMENT_FAILED = "PAYMENT_FAILED", "Ödeme Başarısız"
        WAITING_RESTAURANT = "WAITING_RESTAURANT", "Restoran Onayı Bekleniyor"
        PREPARING = "PREPARING", "Hazırlanıyor"
        REFUNDING = "REFUNDING", "İade Sürecinde (Restoran Reddi)"
        CANCELLED_REFUNDED = "CANCELLED_REFUNDED", "İptal Edildi (Ücret İade Edildi)"
        COURIER_ASSIGNED = "COURIER_ASSIGNED", "Kurye Atandı"
        REFUNDING_NO_COURIER = "REFUNDING_NO_COURIER", "İade Sürecinde (Kurye Yok)"
        CANCELLED_NO_COURIER = "CANCELLED_NO_COURIER", "İptal Edildi (Kurye Bulunamadı)"
        ON_THE_WAY = "ON_THE_WAY", "Yolda"
        DELIVERED = "DELIVERED", "Teslim Edildi"

    # Durum Diyagramı geçiş kuralları
    ALLOWED_TRANSITIONS = {
        Status.PENDING_PAYMENT: [Status.WAITING_RESTAURANT, Status.PAYMENT_FAILED],
        Status.WAITING_RESTAURANT: [Status.PREPARING, Status.REFUNDING],
        Status.REFUNDING: [Status.CANCELLED_REFUNDED],
        Status.PREPARING: [Status.COURIER_ASSIGNED, Status.REFUNDING_NO_COURIER],
        Status.REFUNDING_NO_COURIER: [Status.CANCELLED_NO_COURIER],
        Status.COURIER_ASSIGNED: [Status.ON_THE_WAY],
        Status.ON_THE_WAY: [Status.DELIVERED],
        Status.PAYMENT_FAILED: [],
        Status.CANCELLED_REFUNDED: [],
        Status.CANCELLED_NO_COURIER: [],
        Status.DELIVERED: [],
    }

    customer_id = models.IntegerField()
    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.PROTECT, related_name="orders"
    )
    delivery_address = models.CharField(max_length=300)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)
    delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=30, choices=Status.choices, default=Status.PENDING_PAYMENT
    )
    # Diğer servislerdeki kayıtların yalnızca ID referansları
    payment_id = models.IntegerField(null=True, blank=True)
    courier_id = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def transition_to(self, new_status: str, note: str = ""):
        """Siparişi yalnızca izin verilen bir sonraki duruma geçirir ve tarihçeye yazar."""
        allowed = self.ALLOWED_TRANSITIONS.get(self.status, [])
        if new_status not in allowed:
            raise ValidationError(
                f"'{self.status}' durumundan '{new_status}' durumuna geçilemez."
            )
        old_status = self.status
        self.status = new_status
        self.save(update_fields=["status", "updated_at"])
        OrderStateHistory.objects.create(
            order=self,
            from_status=old_status,
            to_status=new_status,
            note=note,
        )

    def __str__(self):
        return f"Sipariş #{self.id} ({self.status})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item_id = models.IntegerField()
    # Menü fiyatı ileride değişse bile sipariş anındaki isim ve fiyat sabit kalır
    item_name = models.CharField(max_length=150)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.quantity}x {self.item_name}"


class OrderStateHistory(models.Model):
    """v2 uç noktasında ve arayüzde Saga adım/telafi geçmişini göstermek için tutulur."""

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="state_history"
    )
    from_status = models.CharField(max_length=30, blank=True, default="")
    to_status = models.CharField(max_length=30)
    note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]