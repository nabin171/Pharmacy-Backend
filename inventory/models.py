from django.conf import settings
from django.db import models
from django.db.models import Q


class Inventory(models.Model):
    branch = models.ForeignKey(
        "branches.Branch", on_delete=models.PROTECT, related_name="inventory"
    )
    batch = models.ForeignKey(
        "medicines.Batch", on_delete=models.PROTECT, related_name="inventory"
    )
    quantity = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "inventory"
        constraints = [
            # The database itself refuses negative stock
            models.CheckConstraint(
                condition=Q(quantity__gte=0), name="inventory_quantity_non_negative"
            ),
            # One row per (branch, batch)
            models.UniqueConstraint(
                fields=["branch", "batch"], name="unique_inventory_per_branch_batch"
            ),
        ]

    def __str__(self):
        return f"{self.branch} | {self.batch} | {self.quantity}"


class StockMovement(models.Model):
    class MovementType(models.TextChoices):
        IN = "IN", "Stock in"
        OUT = "OUT", "Sale"
        ADJUST = "ADJUST", "Adjustment"

    inventory = models.ForeignKey(
        Inventory, on_delete=models.PROTECT, related_name="movements"
    )
    movement_type = models.CharField(max_length=10, choices=MovementType.choices)
    quantity_change = models.IntegerField()   # signed: +50 or -2
    quantity_after = models.IntegerField()    # snapshot after the change
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(quantity_change=0), name="movement_change_not_zero"
            ),
            models.CheckConstraint(
                condition=Q(quantity_after__gte=0), name="movement_after_non_negative"
            ),
        ]