from rest_framework.test import APITestCase

from branches.models import Branch
from medicines.models import Category
from .models import User


class RoleAndPermissionTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ktm = Branch.objects.create(name="Kathmandu")
        cls.balkot = Branch.objects.create(name="Balkot")
        cls.admin = User.objects.create_superuser("root", password="x")
        cls.ktm_admin = User.objects.create_user(
            "ktm_admin", password="x", role=User.Role.BRANCH_ADMIN, branch=cls.ktm
        )
        cls.staff = User.objects.create_user(
            "staff", password="x", role=User.Role.STAFF, branch=cls.ktm
        )
        cls.category = Category.objects.create(name="Painkillers")

    def as_user(self, user):
        self.client.force_authenticate(user)
        return self.client

    def test_unauthenticated_requests_are_rejected(self):
        self.assertEqual(self.client.get("/api/medicines/").status_code, 401)

    def test_login_returns_jwt(self):
        User.objects.create_user("cashier", password="S3cure-pass!", branch=self.ktm)
        r = self.client.post("/api/auth/login/",
                             {"username": "cashier", "password": "S3cure-pass!"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("access", r.data)

    def test_only_super_admin_writes_catalog(self):
        payload = {"name": "Ibuprofen", "category": self.category.pk, "price": "3.00"}
        self.assertEqual(self.as_user(self.ktm_admin).post(
            "/api/medicines/", payload).status_code, 403)
        self.assertEqual(self.as_user(self.staff).post(
            "/api/medicines/", payload).status_code, 403)
        self.assertEqual(self.as_user(self.admin).post(
            "/api/medicines/", payload).status_code, 201)
        self.assertEqual(self.as_user(self.staff).get("/api/medicines/").status_code, 200)

    def test_negative_price_rejected(self):
        r = self.as_user(self.admin).post(
            "/api/medicines/", {"name": "X", "category": self.category.pk, "price": "-1"})
        self.assertEqual(r.status_code, 400)

    def test_medicine_delete_is_soft(self):
        r = self.as_user(self.admin).post(
            "/api/medicines/", {"name": "X", "category": self.category.pk, "price": "1"})
        self.client.delete(f"/api/medicines/{r.data['id']}/")
        self.assertEqual(self.client.get("/api/medicines/").data, [])
        from medicines.models import Medicine
        self.assertFalse(Medicine.objects.get(pk=r.data["id"]).is_active)

    def test_staff_cannot_manage_users(self):
        self.assertEqual(self.as_user(self.staff).get("/api/users/").status_code, 403)

    def test_branch_admin_creates_staff_in_own_branch_only(self):
        r = self.as_user(self.ktm_admin).post("/api/users/", {
            "username": "newstaff", "password": "S3cure-pass!",
            "role": "STAFF", "branch": self.balkot.pk,
        })
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["branch"], self.ktm.pk)  # forced to own branch

    def test_branch_admin_cannot_create_admins(self):
        r = self.as_user(self.ktm_admin).post("/api/users/", {
            "username": "boss", "password": "S3cure-pass!", "role": "SUPER_ADMIN",
        })
        self.assertEqual(r.status_code, 400)

    def test_non_super_admin_requires_branch(self):
        r = self.as_user(self.admin).post("/api/users/", {
            "username": "orphan", "password": "S3cure-pass!", "role": "STAFF",
        })
        self.assertEqual(r.status_code, 400)

    def test_branch_admin_sees_only_own_branch(self):
        ids = [b["id"] for b in self.as_user(self.ktm_admin).get("/api/branches/").data]
        self.assertEqual(ids, [self.ktm.pk])

    def test_me_endpoint(self):
        r = self.as_user(self.staff).get("/api/auth/me/")
        self.assertEqual((r.data["username"], r.data["role"]), ("staff", "STAFF"))

    # --- Section B: branch management -----------------------------------------

    def test_super_admin_creates_and_deactivates_branch(self):
        r = self.as_user(self.admin).post("/api/branches/", {"name": "Lalitpur"})
        self.assertEqual(r.status_code, 201, r.data)
        self.client.delete(f"/api/branches/{r.data['id']}/")
        self.assertFalse(Branch.objects.get(pk=r.data["id"]).is_active)

    def test_branch_admin_and_staff_cannot_create_branches(self):
        for user in (self.ktm_admin, self.staff):
            with self.subTest(user=user.username):
                r = self.as_user(user).post("/api/branches/", {"name": "Rogue"})
                self.assertEqual(r.status_code, 403)

    def test_branch_admin_cannot_open_other_branch(self):
        r = self.as_user(self.ktm_admin).get(f"/api/branches/{self.balkot.pk}/")
        self.assertEqual(r.status_code, 404)

    def test_super_admin_assigns_user_to_branch(self):
        r = self.as_user(self.admin).post("/api/users/", {
            "username": "balkot_staff", "password": "S3cure-pass!",
            "role": "STAFF", "branch": self.balkot.pk,
        })
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(User.objects.get(username="balkot_staff").branch, self.balkot)

    def test_branch_admin_cannot_see_other_branch_users(self):
        User.objects.create_user("b_staff", password="x", branch=self.balkot)
        names = {u["username"] for u in self.as_user(self.ktm_admin).get("/api/users/").data}
        self.assertNotIn("b_staff", names)
        self.assertIn("staff", names)

    def test_wrong_password_rejected(self):
        r = self.client.post("/api/auth/login/", {"username": "staff", "password": "nope"})
        self.assertEqual(r.status_code, 401)
