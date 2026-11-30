from decimal import Decimal

from rest_framework import serializers

from branches.models import Branch
from medicines.models import Batch
from .models import Invoice, InvoiceItem


class InvoiceItemInputSerializer(serializers.Serializer):
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.all())
    quantity = serializers.IntegerField(min_value=1)


class InvoiceCreateSerializer(serializers.Serializer):
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.filter(is_active=True), required=False
    )
    customer_name = serializers.CharField(
        max_length=150, required=False, allow_blank=True, default=""
    )
    discount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0"), default=Decimal("0")
    )
    idempotency_key = serializers.CharField(max_length=64)
    items = InvoiceItemInputSerializer(many=True, allow_empty=False)


class InvoiceItemSerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(source="batch.medicine.name", read_only=True)
    batch_number = serializers.CharField(source="batch.batch_number", read_only=True)

    class Meta:
        model = InvoiceItem
        fields = ["id", "batch", "medicine_name", "batch_number",
                  "quantity", "unit_price", "line_total"]


class InvoiceSerializer(serializers.ModelSerializer):
    items = InvoiceItemSerializer(many=True, read_only=True)

    class Meta:
        model = Invoice
        fields = ["id", "invoice_number", "branch", "created_by", "customer_name",
                  "subtotal", "discount", "total", "created_at", "items"]
