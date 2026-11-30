import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from inventory.models import Inventory, StockMovement
from inventory.services import StockError, apply_change
from .models import Invoice, InvoiceItem

TWO_PLACES = Decimal("0.01")


class BillingError(Exception):
    pass


def _money(value):
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@transaction.atomic
def create_invoice(*, user, branch, items, idempotency_key,
                   discount=Decimal("0"), customer_name=""):
    """
    items: list of {"batch": <Batch>, "quantity": int}
    Returns (invoice, created). created=False means it was a retry.
    Any exception rolls back the invoice, stock changes and movements together.
    """
    # 1. Retry of an already-completed sale? Return it, deduct nothing.
    existing = Invoice.objects.filter(
        created_by=user, idempotency_key=idempotency_key
    ).first()
    if existing:
        return existing, False

    # 2. Claim the key. If two identical requests race, the unique constraint
    #    makes the second wait for the first, then fail; we return the first's invoice.
    try:
        with transaction.atomic():  # savepoint, so the outer transaction survives IntegrityError
            invoice = Invoice.objects.create(
                invoice_number=f"INV-{uuid.uuid4().hex[:10].upper()}",
                branch=branch,
                created_by=user,
                customer_name=customer_name,
                idempotency_key=idempotency_key,
            )
    except IntegrityError:
        return Invoice.objects.get(created_by=user, idempotency_key=idempotency_key), False

    # 3. Merge repeated batches: the same batch twice becomes one line.
    wanted = {}
    for line in items:
        wanted[line["batch"].pk] = wanted.get(line["batch"].pk, 0) + line["quantity"]

    # 4. Lock every stock row we need, in a fixed order (prevents deadlocks).
    #    of=("self",) locks only Inventory rows, not the joined batch/medicine rows.
    locked = {
        inv.batch_id: inv
        for inv in Inventory.objects.select_for_update(of=("self",))
        .select_related("batch__medicine")
        .filter(branch=branch, batch_id__in=wanted.keys())
        .order_by("batch_id")
    }

    today = timezone.localdate()
    subtotal = Decimal("0.00")

    for batch_id in sorted(wanted):
        qty = wanted[batch_id]
        inv = locked.get(batch_id)
        if inv is None:
            raise BillingError(f"Batch {batch_id} is not stocked in this branch.")

        batch = inv.batch
        medicine = batch.medicine
        if not medicine.is_active:
            raise BillingError(f"{medicine.name} is no longer sold.")
        if batch.expiry_date < today:
            raise BillingError(f"{medicine.name} batch {batch.batch_number} is expired.")
        if inv.quantity < qty:
            raise StockError(
                f"Insufficient stock for {medicine.name} (batch {batch.batch_number}): "
                f"requested {qty}, available {inv.quantity}."
            )

        unit_price = medicine.price
        line_total = _money(unit_price * qty)

        apply_change(
            inventory=inv, change=-qty,
            movement_type=StockMovement.MovementType.OUT,
            note=f"Sale {invoice.invoice_number}", user=user,
        )
        InvoiceItem.objects.create(
            invoice=invoice, batch=batch, quantity=qty,
            unit_price=unit_price, line_total=line_total,
        )
        subtotal += line_total

    discount = _money(discount)
    if discount > subtotal:
        raise BillingError("Discount cannot exceed the subtotal.")

    invoice.subtotal = subtotal
    invoice.discount = discount
    invoice.total = subtotal - discount
    invoice.save(update_fields=["subtotal", "discount", "total"])
    return invoice, True
