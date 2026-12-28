# Legacy Billing Migration (Django 5 + PostgreSQL)

Refactor a denormalized legacy billing table (`legacy_invoices`: free-text
emails/statuses, JSON line items, float money, integer soft-delete) into a
normalized schema — `accounts`, `invoices`, `invoice_line_items`,
`quarantined_invoices` — via Expand / Backfill / Contract migrations,
without losing a row, changing the JSON API, or giving up rollback.
Unmigratable rows are quarantined with reason + raw payload, never dropped.

See [`instruction.md`](instruction.md) for the full task specification
(normalization rules, quarantine reason codes, API contract).

## Layout

- `workspace/` — Django project with the legacy schema, legacy API,
  `0001_initial`, and a dirty-data `seed_legacy` command.
- `solution/` — reference solution; `bash solution/apply.sh` overlays the
  normalized models/views and migrations `0002_expand`, `0003_backfill`,
  `0004_contract` onto `workspace/`.
- `verifier/verify.py` — black-box verifier (raw SQL + HTTP + migration
  graph). Injects hidden adversarial dirty data, then checks conservation,
  quarantine, DB constraints, API compatibility and one-step rollback.
- `docs/verification-log.md` — recorded real PostgreSQL 16 runs:
  baseline FAIL, reference solution PASS.

## Run it

```bash
pip install -r workspace/requirements.txt

# Baseline demo (SQLite fallback, or set DATABASE_URL to PostgreSQL):
python workspace/manage.py migrate billing 0001
python workspace/manage.py seed_legacy
python workspace/manage.py runserver

# Verify the baseline fails and the reference solution passes
# (each run needs a FRESH database):
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/billing_test \
  python verifier/verify.py --mode baseline   # expect FAIL, exit 1
bash solution/apply.sh
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/billing_test2 \
  python verifier/verify.py --mode solution   # expect PASS, exit 0
```

Or with Docker (web + PostgreSQL 16 with healthcheck):

```bash
docker compose up --build   # baseline API on http://localhost:8000/api/invoices/
```

CI (`.github/workflows/verify.yml`) runs both verifier modes against a
PostgreSQL 16 service: the baseline job asserts the verifier fails, the
solution job asserts it passes.
