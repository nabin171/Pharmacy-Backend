from django.db import transaction

from medicines.models import Batch
from .models import Inventory, StockMovement


class StockError(Exception):
    pass


def apply_change(*, inventory, change, movement_type, note, user):
    """
    Change a stock count and write the movement record.
    `inventory` MUST already be locked with select_for_update()
    inside a transaction.atomic() block.
    """
    new_quantity = inventory.quantity + change
    if new_quantity < 0:
        raise StockError(
            f"Insufficient stock: have {inventory.quantity}, change {change}."
        )
    inventory.quantity = new_quantity
    inventory.save(update_fields=["quantity", "updated_at"])
    StockMovement.objects.create(
        inventory=inventory,
        movement_type=movement_type,
        quantity_change=change,
        quantity_after=new_quantity,
        note=note,
        created_by=user,
    )
    return inventory


@transaction.atomic
def stock_in(*, user, branch, medicine, batch_number, expiry_date, quantity, note=""):
    batch, _ = Batch.objects.get_or_create(
        medicine=medicine,
        batch_number=batch_number,
        defaults={"expiry_date": expiry_date},
    )
    if batch.expiry_date != expiry_date:
        raise StockError(
            f"Batch {batch_number} already exists with expiry {batch.expiry_date}."
        )
    inv, _ = Inventory.objects.get_or_create(branch=branch, batch=batch)
    inv = Inventory.objects.select_for_update().get(pk=inv.pk)  # lock the row
    return apply_change(
        inventory=inv, change=quantity,
        movement_type=StockMovement.MovementType.IN, note=note, user=user,
    )


@transaction.atomic
def adjust_stock(*, user, inventory_id, change, note):
    inv = Inventory.objects.select_for_update().get(pk=inventory_id)
    return apply_change(
        inventory=inv, change=change,
        movement_type=StockMovement.MovementType.ADJUST, note=note, user=user,
    )