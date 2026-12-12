from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from .models import Payment
from .serializers import PaymentSerializer


class PaymentListView(generics.ListAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = Payment.objects.all().order_by("-created_at")
        if user.role == "ADMIN":
            return qs
        if user.role == "CUSTOMER":
            return qs.filter(customer_id=int(user.id))
        return qs.none()


class PaymentByOrderView(generics.RetrieveAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        payment = get_object_or_404(Payment, order_id=self.kwargs["order_id"])
        user = self.request.user
        if user.role != "ADMIN" and payment.customer_id != int(user.id):
            raise PermissionDenied("Bu ödeme kaydına erişim yetkiniz yok.")
        return payment