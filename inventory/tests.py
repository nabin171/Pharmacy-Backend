from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from branches.models import Branch
from medicines.models import Category, Medicine
from .models import Inventory, StockMovement


class InventoryAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ktm = Branch.objects.create(name="Kathmandu")
        cls.balkot = Branch.objects.create(name="Balkot")
        cls.admin = User.objects.create_superuser("root", password="x")
        cls.ktm_admin = User.objects.create_user(
            "ktm_admin", password="x", role=User.Role.BRANCH_ADMIN, branch=cls.ktm
        )
        cls.balkot_admin = User.objects.create_user(
            "balkot_admin", password="x", role=User.Role.BRANCH_ADMIN, branch=cls.balkot
        )
        cls.staff = User.objects.create_user(
            "staff", password="x", role=User.Role.STAFF, branch=cls.ktm
        )
        cls.medicine = Medicine.objects.create(
            name="Paracetamol 500mg",
            category=Category.objects.create(name="Painkillers"),
            price=Decimal("5.50"),
        )
        cls.expiry = (timezone.localdate() + timedelta(days=365)).isoformat()

    def stock_in(self, user, quantity=100, batch="B-101", expiry=None, **extra):
        self.client.force_authenticate(user)
        return self.client.post("/api/inventory/stock-in/", {
            "medicine": self.medicine.pk, "batch_number": batch,
            "expiry_date": expiry or self.expiry, "quantity": quantity, **extra,
        }, format="json")

    def test_stock_in_creates_batch_inventory_and_movement(self):
        r = self.stock_in(self.admin, branch=self.ktm.pk)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["quantity"], 100)
        movement = StockMovement.objects.get()
        self.assertEqual((movement.movement_type, movement.quantity_change,
                          movement.quantity_after), ("IN", 100, 100))

    def test_second_stock_in_same_batch_adds_to_existing_row(self):
        self.stock_in(self.ktm_admin, quantity=10)
        r = self.stock_in(self.ktm_admin, quantity=5)
        self.assertEqual(r.data["quantity"], 15)
        self.assertEqual(Inventory.objects.count(), 1)

    def test_stock_in_with_conflicting_expiry_is_rejected(self):
        self.stock_in(self.ktm_admin)
        other = (timezone.localdate() + timedelta(days=30)).isoformat()
        r = self.stock_in(self.ktm_admin, expiry=other)
        self.assertEqual(r.status_code, 400)

    def test_stock_in_past_expiry_is_rejected(self):
        r = self.stock_in(self.ktm_admin, expiry="2020-01-01")
        self.assertEqual(r.status_code, 400)

    def test_super_admin_must_name_branch(self):
        self.assertEqual(self.stock_in(self.admin).status_code, 400)

    def test_branch_admin_cannot_stock_other_branch(self):
        r = self.stock_in(self.balkot_admin, branch=self.ktm.pk)
        self.assertEqual(r.status_code, 403)

    def test_staff_cannot_stock_in(self):
        self.assertEqual(self.stock_in(self.staff).status_code, 403)

    def test_adjust_below_zero_is_rejected_and_stock_unchanged(self):
        inv_id = self.stock_in(self.ktm_admin).data["id"]
        r = self.client.post(f"/api/inventory/{inv_id}/adjust/",
                             {"change": -500, "note": "test"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Inventory.objects.get(pk=inv_id).quantity, 100)

    def test_adjust_records_movement(self):
        inv_id = self.stock_in(self.ktm_admin).data["id"]
        r = self.client.post(f"/api/inventory/{inv_id}/adjust/",
                             {"change": -3, "note": "broken strips"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["quantity"], 97)
        self.assertTrue(StockMovement.objects.filter(
            movement_type="ADJUST", quantity_change=-3, note="broken strips").exists())

    def test_other_branch_inventory_is_invisible(self):
        inv_id = self.stock_in(self.ktm_admin).data["id"]
        self.client.force_authenticate(self.balkot_admin)
        self.assertEqual(self.client.get("/api/inventory/").data, [])
        r = self.client.post(f"/api/inventory/{inv_id}/adjust/",
                             {"change": -1, "note": "x"}, format="json")
        self.assertEqual(r.status_code, 404)

    def test_medicine_quantity_is_scoped_to_branch(self):
        self.stock_in(self.ktm_admin, quantity=40)
        self.client.force_authenticate(self.balkot_admin)
        self.assertEqual(self.client.get("/api/medicines/").data[0]["quantity"], 0)
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get("/api/medicines/").data[0]["quantity"], 40)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get("/api/medicines/").data[0]["quantity"], 40)
