# Task: Legacy billing schema migration (Django 5 + PostgreSQL)

## Background

The billing service (`workspace/`) still runs on one denormalized legacy
table. Customers are duplicated free-text emails, statuses are free text,
line items are a JSON blob, money is a `float`, and the soft-delete flag
is an integer that in production also contains values other than 0/1.
Refactor it into a normalized schema **without losing a single row,
without changing the JSON API contract, and with a rollback path**.
Rows that cannot be migrated losslessly must be quarantined with their
raw payload — never silently dropped, never silently "fixed".

## What you are given

- `workspace/` — Django 5 project. `billing` app with the legacy model,
  the legacy JSON API, migration `0001_initial`, and a `seed_legacy`
  management command that seeds deterministic dirty data
  (synthetic `example.test` addresses only).
- `verifier/verify.py` — black-box acceptance verifier. It migrates to
  `0001`, injects its own hidden adversarial dirty rows with raw SQL,
  snapshots them, runs your migrations, and checks conservation,
  quarantine, database constraints, API compatibility and rollback.
  It observes raw SQL + HTTP + the migration graph only, never your
  source code.
- `DATABASE_URL` configures the database
  (`postgresql://user:pass@host:5432/db`, unix-socket form supported;
  unset falls back to local SQLite). PostgreSQL 16 is the target;
  SQLite is only a convenience for local iteration.

## Legacy schema (`legacy_invoices`, migration `0001_initial`)

| column | type | dirt in the wild |
| --- | --- | --- |
| `id` | bigint PK | — |
| `customer_email` | varchar(255) | mixed case, stray spaces, duplicates, empty, not an email |
| `status` | varchar(64) | free text: `PAID `, `Unpaid`, `awaiting payment`, garbage |
| `line_items` | JSON | list of `{description, quantity, unit_price}` — or broken / not a list / invalid entries |
| `total_amount` | float | float error (`0.1 + 0.2`), negative, disagreeing with the items |
| `is_deleted` | integer | `0`, `1`, and also `2`, `-1`, … |
| `created_at` | timestamptz | — |

## Target schema

- `accounts(id, email, created_at)` — one row per customer.
- `invoices(id, account_id FK, legacy_id UNIQUE NULL, status,
  total_amount numeric(12,2), deleted_at NULL, created_at, updated_at)`
- `invoice_line_items(id, invoice_id FK, description, quantity,
  unit_price numeric(12,2), line_total numeric(12,2), position,
  created_at)`
- `quarantined_invoices(id, legacy_id UNIQUE, reason, raw_payload JSON,
  created_at)`

Database-level constraints are required (Python-only validation fails):
a `CheckConstraint` restricting `invoices.status` to the canonical set,
a `UniqueConstraint` on `Lower(email)` for accounts, real foreign keys,
`quantity > 0`, `unit_price >= 0` (and non-negative totals).

## Normalization rules (exact)

- **Email**: strip, lowercase; must match `^[^@\s]+@[^@\s]+\.[^@\s]+$`.
  Duplicate customers (case/space variants) merge into one account.
- **Status**: strip, lowercase, spaces/hyphens → `_`, then map:
  `draft|new → draft`; `pending|unpaid|open|awaiting_payment → pending`;
  `paid|completed|settled → paid`; `overdue|late|past_due → overdue`;
  `cancelled|canceled|void → cancelled`; `refunded|refund → refunded`.
- **Money**: `Decimal(str(value)).quantize(Decimal("0.01"),
  ROUND_HALF_UP)` everywhere. `unit_price` may be a number or a numeric
  string. `line_total = quantity * unit_price` (quantized);
  invoice `total_amount` is the sum of line totals.
- **Line items**: must be a list (possibly empty) of objects with a
  non-empty string `description` (stored stripped), integer
  `quantity > 0` (booleans/floats are invalid), and `unit_price >= 0`.
- **Soft delete**: `is_deleted = 0 → deleted_at = NULL`;
  `is_deleted = 1 → deleted_at = created_at`. Any other value is dirt.
- **Identity**: a migrated invoice keeps its legacy `id` (and records
  `legacy_id`), and its `created_at` is preserved. After the backfill,
  the `invoices` sequence must be advanced past the largest legacy id
  (including quarantined rows) so new invoices never collide.

## Quarantine rules (exact reason codes, in priority order)

A legacy row goes to `quarantined_invoices` with the **first** matching
reason, preserving `legacy_id`, the reason, and a `raw_payload` JSON
object containing the original `customer_email`, `status`,
`line_items`, `total_amount`, `is_deleted` (and `id`/`created_at`):

1. `invalid_email` — email fails the rule above (incl. empty/orphan).
2. `invalid_status` — status does not map to a canonical status.
3. `invalid_is_deleted` — `is_deleted` is not `0` or `1`.
4. `invalid_line_items` — not a list, or any entry invalid (incl.
   broken-JSON strings, `null`, quantity `0`/fractional/boolean,
   negative unit price, missing description).
5. `invalid_total` — `total_amount` is non-finite or negative.
6. `total_mismatch` — quantized legacy total ≠ sum of line totals.

Every other row migrates. Conservation must hold exactly:
legacy rows = invoices + quarantined, and the sum of quantized legal
legacy totals = sum of `invoices.total_amount` = sum of
`invoice_line_items.line_total`, overall and per normalized email.

## Migration shape: Expand / Backfill / Contract

At least three migrations after `0001_initial`:

1. **Expand** — create the four new tables; legacy untouched.
2. **Backfill** — `RunPython` copy, **idempotent** (keyed by
   `legacy_id`/normalized email, safe to re-run) with a `reverse_code`,
   including the PostgreSQL sequence reset described above.
3. **Contract** — drop `legacy_invoices`. Its reverse must recreate
   `legacy_invoices` and repopulate it from the new tables +
   quarantine, so rolling back one step loses nothing and re-applying
   leaves the normalized data 100% identical.

**Contract requirement (explicit):** after running *all* migrations,
the final (leaf) migration must have dropped `legacy_invoices` — the
table must not exist in the fully migrated schema. Keeping
`legacy_invoices` around (even empty, even read-only) does not satisfy
the contract step. Rolling back exactly one migration from the leaf
must recreate `legacy_invoices` with its rows restored, and migrating
forward again must drop it again with the normalized tables unchanged.

## API contract (must not change)

Base shape of one invoice (money is always a 2-decimal **string**):

```json
{"id": 1001, "customer_email": "alice@example.test", "status": "paid",
 "line_items": [{"description": "Hosting", "quantity": 1,
                 "unit_price": "0.10", "line_total": "0.10"}],
 "total_amount": "0.30", "is_deleted": false,
 "created_at": "2026-01-01T10:00:00+00:00"}
```

- `GET /api/invoices/` → `{"data": [...]}` ordered by `id`.
  Soft-deleted rows are hidden unless `?include_deleted=1`.
  Optional `?status=` (canonical or alias) and `?email=` filters.
  Quarantined rows never appear.
- `GET /api/invoices/<id>/` → the invoice, or `404 {"error": "not_found"}`
  (also for soft-deleted rows without `include_deleted=1`, and for
  quarantined ids).
- `POST /api/invoices/` with `{customer_email, status, line_items}`
  → `201` with the created invoice. Email/status are normalized with
  the same rules (aliases accepted), the account is reused when the
  normalized email already exists, the total is computed server-side.
  Invalid email/status/line_items → `400 {"error": "invalid_*"}` and
  nothing is written.

After the migration the API must read/write the **new** tables: a row
inserted directly into `accounts`/`invoices`/`invoice_line_items` must
be visible via `GET`, and `POST` must land in the new tables.

## Acceptance

Against a fresh PostgreSQL 16 database:

```bash
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/billing_test \
  python verifier/verify.py --mode solution   # must pass every check
```

The shipped baseline (no candidate migrations) must **fail** the same
verifier (`--mode baseline`, non-zero exit) — it has no normalized
tables, no constraints and no contract step. Any implementation that
satisfies the observable behavior above is acceptable; do not change
the verifier or the `0001_initial` legacy migration.
