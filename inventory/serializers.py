from django.utils import timezone
from rest_framework import serializers

from branches.models import Branch
from medicines.models import Medicine
from .models import Inventory, StockMovement


class InventorySerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(source="batch.medicine.name", read_only=True)
    batch_number = serializers.CharField(source="batch.batch_number", read_only=True)
    expiry_date = serializers.DateField(source="batch.expiry_date", read_only=True)

    class Meta:
        model = Inventory
        fields = [
            "id", "branch", "batch", "medicine_name", "batch_number",
            "expiry_date", "quantity", "updated_at",
        ]


class StockMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockMovement
        fields = [
            "id", "inventory", "movement_type", "quantity_change",
            "quantity_after", "note", "created_by", "created_at",
        ]


class StockInSerializer(serializers.Serializer):
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.filter(is_active=True), required=False
    )
    medicine = serializers.PrimaryKeyRelatedField(
        queryset=Medicine.objects.filter(is_active=True)
    )
    batch_number = serializers.CharField(max_length=50)
    expiry_date = serializers.DateField()
    quantity = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate_expiry_date(self, value):
        if value <= timezone.localdate():
            raise serializers.ValidationError("Expiry date must be in the future.")
        return value


class StockAdjustSerializer(serializers.Serializer):
    change = serializers.IntegerField()
    note = serializers.CharField(max_length=255)   # reason is mandatory

    def validate_change(self, value):
        if value == 0:
            raise serializers.ValidationError("Change cannot be zero.")
        return value