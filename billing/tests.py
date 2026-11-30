import threading
import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from branches.models import Branch
from inventory.models import Inventory, StockMovement
from inventory.services import StockError, stock_in
from medicines.models import Category, Medicine
from .models import Invoice, InvoiceItem
from .services import create_invoice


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

    # --- multiple medicines, rollback and edge cases -------------------------

    def _second_medicine(self, quantity=10, expiry_days=365):
        medicine = Medicine.objects.create(
            name="Cetirizine 10mg", category=self.medicine.category, price=Decimal("2.25")
        )
        return stock_in(
            user=self.admin, branch=self.branch, medicine=medicine,
            batch_number="C-201",
            expiry_date=timezone.localdate() + timedelta(days=expiry_days),
            quantity=quantity,
        )

    def post_lines(self, lines, discount="0"):
        self.client.force_authenticate(self.admin)
        return self.client.post("/api/invoices/", {
            "branch": self.branch.pk, "idempotency_key": str(uuid.uuid4()),
            "discount": discount,
            "items": [{"batch": b.pk, "quantity": q} for b, q in lines],
        }, format="json")

    def test_invoice_with_multiple_medicines(self):
        second = self._second_medicine()
        r = self.post_lines([(self.batch, 2), (second.batch, 4)], discount="1.00")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(len(r.data["items"]), 2)
        self.assertEqual(r.data["subtotal"], "20.00")  # 2*5.50 + 4*2.25
        self.assertEqual(r.data["total"], "19.00")
        self.assertEqual(self.stock(), 98)
        second.refresh_from_db()
        self.assertEqual(second.quantity, 6)

    def test_same_batch_on_two_lines_is_merged(self):
        r = self.post_lines([(self.batch, 2), (self.batch, 3)])
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(len(r.data["items"]), 1)
        self.assertEqual(r.data["items"][0]["quantity"], 5)
        self.assertEqual(self.stock(), 95)

    def test_failure_on_later_line_rolls_back_earlier_lines(self):
        """Line 1 is valid and gets deducted first; line 2 oversells. Nothing may remain."""
        second = self._second_medicine(quantity=1)
        r = self.post_lines([(self.batch, 5), (second.batch, 50)])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.stock(), 100)
        second.refresh_from_db()
        self.assertEqual(second.quantity, 1)
        self.assertEqual(Invoice.objects.count(), 0)
        self.assertEqual(InvoiceItem.objects.count(), 0)
        self.assertFalse(StockMovement.objects.filter(movement_type="OUT").exists())

    def test_expired_batch_cannot_be_sold(self):
        expired = self._second_medicine(expiry_days=-1)
        r = self.post_lines([(expired.batch, 1)])
        self.assertEqual(r.status_code, 400)
        self.assertIn("expired", str(r.data["detail"]))

    def test_inactive_medicine_cannot_be_sold(self):
        Medicine.objects.filter(pk=self.medicine.pk).update(is_active=False)
        r = self.post_lines([(self.batch, 1)])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.stock(), 100)

    def test_invalid_input_returns_400(self):
        self.client.force_authenticate(self.admin)
        cases = [
            {"branch": self.branch.pk, "idempotency_key": "k1", "items": []},
            {"branch": self.branch.pk, "idempotency_key": "k2",
             "items": [{"batch": self.batch.pk, "quantity": 0}]},
            {"branch": self.branch.pk, "idempotency_key": "k3", "discount": "-1",
             "items": [{"batch": self.batch.pk, "quantity": 1}]},
            {"branch": self.branch.pk, "items": [{"batch": self.batch.pk, "quantity": 1}]},
            {"branch": self.branch.pk, "idempotency_key": "k4",
             "items": [{"batch": 99999, "quantity": 1}]},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                r = self.client.post("/api/invoices/", payload, format="json")
                self.assertEqual(r.status_code, 400)
        self.assertEqual(self.stock(), 100)

    def test_price_change_does_not_alter_past_invoice(self):
        r = self.post_invoice(self.admin, branch=self.branch.pk, discount="0")
        Medicine.objects.filter(pk=self.medicine.pk).update(price=Decimal("99.00"))
        item = InvoiceItem.objects.get(invoice_id=r.data["id"])
        self.assertEqual(item.unit_price, Decimal("5.50"))

    def test_invoices_are_scoped_to_branch(self):
        self.post_invoice(self.admin, branch=self.branch.pk)
        other_staff = User.objects.create_user(
            "other", password="x", role=User.Role.STAFF, branch=self.other_branch
        )
        self.client.force_authenticate(other_staff)
        self.assertEqual(self.client.get("/api/invoices/").data, [])
        self.client.force_authenticate(self.staff)
        self.assertEqual(len(self.client.get("/api/invoices/").data), 1)

    def test_unauthenticated_cannot_bill(self):
        r = self.client.post("/api/invoices/", {}, format="json")
        self.assertEqual(r.status_code, 401)


class ConcurrentSaleTests(TransactionTestCase):
    """
    Real threads, real database connections. Proves select_for_update stops two
    cashiers from both selling the same last units.
    """

    def setUp(self):
        self.branch = Branch.objects.create(name="Kathmandu")
        self.admin = User.objects.create_superuser("root", password="x")
        category = Category.objects.create(name="Painkillers")
        medicine = Medicine.objects.create(
            name="Paracetamol 500mg", category=category, price=Decimal("5.50")
        )
        self.inventory = stock_in(
            user=self.admin, branch=self.branch, medicine=medicine,
            batch_number="B-101", expiry_date=timezone.localdate() + timedelta(days=365),
            quantity=5,
        )

    def _run_in_threads(self, jobs):
        barrier = threading.Barrier(len(jobs))
        results = [None] * len(jobs)

        def worker(i, job):
            try:
                barrier.wait()  # start every sale at the same moment
                results[i] = job()
            except Exception as e:  # noqa: BLE001 - we want to inspect any failure
                results[i] = e
            finally:
                connection.close()  # each thread has its own DB connection

        threads = [threading.Thread(target=worker, args=(i, j)) for i, j in enumerate(jobs)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return results

    def _sell(self, qty, key=None):
        return lambda: create_invoice(
            user=self.admin, branch=self.branch,
            items=[{"batch": self.inventory.batch, "quantity": qty}],
            idempotency_key=key or str(uuid.uuid4()),
        )

    def test_two_cashiers_selling_last_units_only_one_wins(self):
        results = self._run_in_threads([self._sell(4), self._sell(4)])

        successes = [r for r in results if isinstance(r, tuple)]
        failures = [r for r in results if isinstance(r, StockError)]
        self.assertEqual(len(successes), 1, results)
        self.assertEqual(len(failures), 1, results)

        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity, 1)
        self.assertEqual(Invoice.objects.count(), 1)

    def test_double_submit_with_same_key_deducts_once(self):
        key = str(uuid.uuid4())
        results = self._run_in_threads([self._sell(2, key), self._sell(2, key)])

        self.assertTrue(all(isinstance(r, tuple) for r in results), results)
        self.assertEqual(results[0][0].pk, results[1][0].pk)
        self.assertEqual(sorted(r[1] for r in results), [False, True])

        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity, 3)
        self.assertEqual(Invoice.objects.count(), 1)
