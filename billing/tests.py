import uuid
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from branches.models import Branch
from inventory.models import Inventory, StockMovement
from inventory.services import stock_in
from medicines.models import Category, Medicine
from .models import Invoice


class InvoiceAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch = Branch.objects.create(name="Kathmandu")
        cls.other_branch = Branch.objects.create(name="Balkot")
        cls.admin = User.objects.create_superuser("root", password="x")
        cls.staff = User.objects.create_user(
            "staff", password="x", role=User.Role.STAFF, branch=cls.branch
        )
        category = Category.objects.create(name="Painkillers")
        cls.medicine = Medicine.objects.create(
            name="Paracetamol 500mg", category=category, price=Decimal("5.50")
        )
        cls.inventory = stock_in(
            user=cls.admin, branch=cls.branch, medicine=cls.medicine,
            batch_number="B-101", expiry_date=timezone.localdate() + timedelta(days=365),
            quantity=100,
        )
        cls.batch = cls.inventory.batch

    def post_invoice(self, user, key=None, qty=3, discount="2.00", **extra):
        self.client.force_authenticate(user)
        payload = {
            "idempotency_key": key or str(uuid.uuid4()),
            "customer_name": "Ram",
            "discount": discount,
            "items": [{"batch": self.batch.pk, "quantity": qty}],
            **extra,
        }
        return self.client.post("/api/invoices/", payload, format="json")

    def stock(self):
        self.inventory.refresh_from_db()
        return self.inventory.quantity

    def test_create_invoice_deducts_stock_and_computes_totals(self):
        r = self.post_invoice(self.admin, branch=self.branch.pk)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["subtotal"], "16.50")
        self.assertEqual(r.data["discount"], "2.00")
        self.assertEqual(r.data["total"], "14.50")
        self.assertEqual(self.stock(), 97)
        self.assertTrue(
            StockMovement.objects.filter(
                inventory=self.inventory, movement_type="OUT", quantity_change=-3
            ).exists()
        )

    def test_retry_with_same_key_returns_same_invoice_without_deducting(self):
        key = str(uuid.uuid4())
        first = self.post_invoice(self.admin, key=key, branch=self.branch.pk)
        second = self.post_invoice(self.admin, key=key, branch=self.branch.pk)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["invoice_number"], second.data["invoice_number"])
        self.assertEqual(self.stock(), 97)
        self.assertEqual(Invoice.objects.count(), 1)

    def test_oversell_returns_409_and_leaves_no_trace(self):
        r = self.post_invoice(self.admin, qty=9999, discount="0", branch=self.branch.pk)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.stock(), 100)
        self.assertEqual(Invoice.objects.count(), 0)
        self.assertFalse(StockMovement.objects.filter(movement_type="OUT").exists())

    def test_discount_above_subtotal_rolls_back(self):
        r = self.post_invoice(self.admin, discount="100.00", branch=self.branch.pk)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.stock(), 100)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_staff_uses_own_branch_and_cannot_bill_other_branch(self):
        ok = self.post_invoice(self.staff)
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertEqual(ok.data["branch"], self.branch.pk)

        denied = self.post_invoice(self.staff, branch=self.other_branch.pk)
        self.assertEqual(denied.status_code, 403)

    def test_batch_not_stocked_in_branch_is_rejected(self):
        r = self.post_invoice(self.admin, branch=self.other_branch.pk)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Inventory.objects.get(pk=self.inventory.pk).quantity, 100)
