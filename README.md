# Pharmacy Backend

A REST API for a multi-branch pharmacy: users and roles, a shared medicine catalog,
per-branch inventory with a full stock-movement audit trail, and billing that deducts
stock safely under concurrent sales.

**Stack:** Python 3.13 · Django 6.1 · Django REST Framework · SimpleJWT · PostgreSQL 16 · drf-spectacular (Swagger)

---

## Quick start

### 1. Database (Docker)

```bash
cp .env.example .env          # then edit values if you like
docker compose up -d          # Postgres on the port set by DB_PORT in .env
```

> If something else already uses port 5432 on your machine, set `DB_PORT=5434` (or any free port)
> in `.env` and run `docker compose up -d` again.

### 2. Python environment

```bash
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Migrate, create the first Super Admin, run

```bash
python manage.py migrate
python manage.py createsuperuser   # gets role SUPER_ADMIN automatically
python manage.py runserver
```

- Home page (links to the docs and admin): http://127.0.0.1:8000/
- Swagger UI: http://127.0.0.1:8000/api/docs/
- OpenAPI schema: http://127.0.0.1:8000/api/schema/

### Environment variables (`.env`)

| Variable | Example | Notes |
|---|---|---|
| `SECRET_KEY` | long random string | Generate: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DEBUG` | `True` | |
| `DB_NAME` | `pharmacy_db` | |
| `DB_USER` | `pharmacy_admin` | |
| `DB_PASSWORD` | `...` | Quote it if it contains `#` |
| `DB_HOST` | `localhost` | |
| `DB_PORT` | `5432` | |

---

## Running the tests

```bash
python manage.py test
```

45 tests run against a throwaway `test_pharmacy_db`:

| Area | Where | Covers |
|---|---|---|
| Authentication & authorization | `accounts/tests.py` | JWT login, wrong password, 401 without token, who may write catalog/users/branches |
| Branch-level data access | `accounts/`, `inventory/`, `billing/tests.py` | other branches' branches, users, inventory and invoices are invisible (404 / empty) or forbidden (403) |
| Medicine & inventory | `accounts/`, `inventory/tests.py` | create / soft-delete medicine, negative price, stock-in, batch expiry rules, adjustments, negative stock blocked, branch-scoped quantity |
| Billing & stock deduction | `billing/tests.py` | totals, multiple medicines, duplicate lines merged, price snapshot, idempotent retry |
| Transaction failures & edge cases | `billing/tests.py` | a later line failing rolls back earlier lines, oversell, expired batch, inactive medicine, discount above subtotal, invalid input |
| Concurrency | `billing.tests.ConcurrentSaleTests` | two real threads racing for the last units; double-submit with the same key |

---

## Roles

| Action | Super Admin | Branch Admin | Staff |
|---|---|---|---|
| Manage branches | ✅ | read own | read own |
| Manage users | all branches | staff in own branch only | ❌ |
| Write categories / medicines | ✅ | ❌ (read) | ❌ (read) |
| Stock-in / adjust stock | any branch (must pass `branch`) | own branch | ❌ |
| View inventory, movements, invoices | all branches | own branch | own branch |
| Create invoices | any branch (must pass `branch`) | own branch | own branch |

Every non-Super-Admin user must belong to a branch (enforced by a database constraint).
Cross-branch rows are filtered out of querysets, so another branch's records return **404**,
and explicitly targeting another branch returns **403**.

---

## Design decisions

- **Shared catalog.** Categories and medicines are global. Everyone can read them; only the Super Admin writes.
- **Batches are created during stock-in.** Receiving stock with a new batch number creates the batch.
  Re-using a batch number with a different expiry date is rejected.
- **Computed stock.** A medicine's `quantity` and `nearest_expiry` are aggregated from inventory and scoped to
  the caller's branch (Super Admin sees the total across all branches).
- **Soft deletes.** Medicines and branches are deactivated (`is_active=false`), never deleted, because invoices and
  stock history reference them. Users are deactivated the same way (no DELETE endpoint).
- **Audit trail.** Every stock change (stock-in, adjustment, sale) writes a `StockMovement` with the signed change,
  the resulting quantity, a note and the user. Adjustments require a reason.
- **Price snapshot.** `InvoiceItem.unit_price` copies the price at sale time, so later price changes never rewrite old invoices.
- **One service layer for stock.** All stock changes go through `inventory.services.apply_change`, which billing reuses.
- **Database-level guarantees.** Check constraints forbid negative stock, negative prices/totals and zero-quantity
  movements; unique constraints enforce one inventory row per (branch, batch) and one invoice per (user, idempotency key).

---

## Billing: how a sale stays consistent

`billing.services.create_invoice` runs inside a single `transaction.atomic()`:

1. **Idempotency.** If an invoice already exists for this user + `idempotency_key`, return it and deduct nothing.
   Otherwise claim the key by inserting the invoice; if two identical requests race, the unique constraint makes the
   second wait and then return the first one's invoice.
2. **Lock stock rows in a fixed order.** `select_for_update()` on the needed `Inventory` rows, ordered by `batch_id`,
   so two sales never deadlock waiting on each other.
3. **Validate.** Batch stocked in this branch, medicine active, batch not expired, enough quantity.
4. **Deduct and record.** Decrease stock and write an `OUT` movement for each line; create the invoice items.
5. **Totals.** `subtotal`, `discount` (cannot exceed subtotal), `total`, using `Decimal` rounded half-up.

Any error at any step rolls back everything, including the invoice row, so a failed sale leaves no trace.

| Response | Meaning |
|---|---|
| `201 Created` | New invoice |
| `200 OK` | Retry with the same `idempotency_key`; the original invoice is returned |
| `400 Bad Request` | Invalid input, expired/unstocked batch, discount above subtotal |
| `403 Forbidden` | Targeting another branch |
| `409 Conflict` | Insufficient stock |

**Proof:** `billing.tests.ConcurrentSaleTests` starts two real threads at the same instant:
- two cashiers each buying 4 of the last 5 units → exactly one succeeds, stock ends at 1;
- a double-submit with the same key → one invoice, stock deducted once.

---

## API overview

All endpoints except login/refresh require `Authorization: Bearer <access token>`. Full details in Swagger.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/login/` | Get access + refresh tokens |
| POST | `/api/auth/refresh/` | Refresh the access token |
| GET | `/api/auth/me/` | Current user |
| GET/POST/PATCH | `/api/users/` | Users (no DELETE; deactivate instead) |
| CRUD | `/api/branches/` | Branches (DELETE = deactivate) |
| CRUD | `/api/categories/` | Categories |
| CRUD | `/api/medicines/` | Medicines with computed `quantity`, `nearest_expiry` |
| GET | `/api/batches/` | Batches (earliest expiry first) |
| GET | `/api/inventory/` | Stock per branch and batch |
| POST | `/api/inventory/stock-in/` | Receive stock (creates batch if new) |
| POST | `/api/inventory/{id}/adjust/` | Adjust stock with a mandatory reason |
| GET | `/api/stock-movements/` | Stock audit trail |
| GET/POST | `/api/invoices/` | List / create invoices |

### Example: a sale

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"..."}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access'])")

curl -X POST http://127.0.0.1:8000/api/invoices/ \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"branch":1,"idempotency_key":"3f1c...","customer_name":"Ram","discount":"2.00",
       "items":[{"batch":1,"quantity":3}]}'
```

---

## Project layout

```
accounts/    User model with roles, permissions, branch-scoping mixin
branches/    Branch
medicines/   Category, Medicine, Batch
inventory/   Inventory, StockMovement, stock services (stock_in, adjust_stock, apply_change)
billing/     Invoice, InvoiceItem, create_invoice service
config/      settings, root URLs, Swagger
```
