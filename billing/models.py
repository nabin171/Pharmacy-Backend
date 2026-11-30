from django.conf import settings
from django.db import models
from django.db.models import Q


class Invoice(models.Model):
    invoice_number = models.CharField(max_length=30, unique=True)
    branch = models.ForeignKey(
        "branches.Branch", on_delete=models.PROTECT, related_name="invoices"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    customer_name = models.CharField(max_length=150, blank=True)
    idempotency_key = models.CharField(max_length=64)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # Same user + same key = same invoice, enforced by the database
            models.UniqueConstraint(
                fields=["created_by", "idempotency_key"],
                name="unique_idempotency_key_per_user",
            ),
            models.CheckConstraint(condition=Q(subtotal__gte=0), name="invoice_subtotal_non_negative"),
            models.CheckConstraint(condition=Q(discount__gte=0), name="invoice_discount_non_negative"),
            models.CheckConstraint(condition=Q(total__gte=0), name="invoice_total_non_negative"),
        ]

    def __str__(self):
        return self.invoice_number


class InvoiceItem(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    batch = models.ForeignKey(
        "medicines.Batch", on_delete=models.PROTECT, related_name="invoice_items"
    )
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)  # price snapshot at sale time
    line_total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="invoiceitem_quantity_positive"),
            models.UniqueConstraint(fields=["invoice", "batch"], name="unique_batch_per_invoice"),
        ]

    def __str__(self):
        return f"{self.invoice} | {self.batch} x {self.quantity}"
