from django.db import models
from django.db.models import Q


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Medicine(models.Model):
    name = models.CharField(max_length=150, unique=True)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="medicines"
    )
    price = models.DecimalField(max_digits=10, decimal_places=2)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)  # "delete" = soft delete
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gte=0), name="medicine_price_non_negative"
            ),
        ]

    def __str__(self):
        return self.name


class Batch(models.Model):
    medicine = models.ForeignKey(
        Medicine, on_delete=models.PROTECT, related_name="batches"
    )
    batch_number = models.CharField(max_length=50)
    expiry_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["medicine", "batch_number"], name="unique_batch_per_medicine"
            ),
        ]
        ordering = ["expiry_date"]  # earliest expiry first (FEFO)

    def __str__(self):
        return f"{self.medicine.name} / {self.batch_number}"