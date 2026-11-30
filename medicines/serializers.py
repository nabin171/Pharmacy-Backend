from rest_framework import serializers
from .models import Batch, Category, Medicine


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]


class MedicineSerializer(serializers.ModelSerializer):
    quantity = serializers.IntegerField(read_only=True)
    nearest_expiry = serializers.DateField(read_only=True)

    class Meta:
        model = Medicine
        fields = [
            "id", "name", "category", "price", "description",
            "is_active", "quantity", "nearest_expiry",
        ]
        read_only_fields = ["id"]

    def validate_price(self, value):
        if value < 0:
            raise serializers.ValidationError("Price cannot be negative.")
        return value


class BatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Batch
        fields = ["id", "medicine", "batch_number", "expiry_date"]