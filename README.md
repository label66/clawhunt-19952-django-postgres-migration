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
- `docs/github-actions-verify.yml` — reference copy of a CI workflow
  (see "CI status" below; not currently enabled on GitHub).

## Run it

### Docker (web + PostgreSQL 16, one-command acceptance)

The image contains `workspace/`, `solution/` and `verifier/`.
`seed_legacy` is idempotent: it refuses to seed a non-empty
`legacy_invoices` unless `--force` is given, so container restarts are
safe.

```bash
docker compose up --build -d
# baseline API on http://localhost:8000/api/invoices/
# PostgreSQL is also exposed on localhost:5432 (postgres/postgres)

# Acceptance inside the containers (each verifier run needs a FRESH db):
docker compose exec db createdb -U postgres billing_test
docker compose exec db createdb -U postgres billing_test2
docker compose exec -e DATABASE_URL=postgresql://postgres:postgres@db:5432/billing_test \
  web python /app/verifier/verify.py --mode baseline   # expect FAIL, exit 1
docker compose exec web bash /app/solution/apply.sh /app
docker compose exec -e DATABASE_URL=postgresql://postgres:postgres@db:5432/billing_test2 \
  web python /app/verifier/verify.py --mode solution   # expect PASS, exit 0
docker compose down -v
```

Note: applying the solution inside the running `web` container changes
its workspace; `docker compose down -v` + `up --build` restores the
pristine baseline.

### Local Python + your own PostgreSQL 16

```bash
pip install -r workspace/requirements.txt
createdb billing_test && createdb billing_test2

# Baseline must FAIL the verifier (fresh database):
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/billing_test \
  python verifier/verify.py --mode baseline   # expect FAIL, exit 1

# Reference solution must PASS (another fresh database):
bash solution/apply.sh
python workspace/manage.py makemigrations --check --dry-run
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/billing_test2 \
  python verifier/verify.py --mode solution   # expect PASS, exit 0
```

Baseline demo without the verifier:

```bash
python workspace/manage.py migrate billing 0001
python workspace/manage.py seed_legacy        # idempotent; --force reseeds
python workspace/manage.py runserver
```

## CI status

GitHub Actions is **not currently enabled** on this repository: the
workflow could not be uploaded with the available token (no `workflows`
permission, HTTP 403), so there is no `.github/workflows/` directory and
no CI runs to point at. A ready-to-use workflow is kept at
[`docs/github-actions-verify.yml`](docs/github-actions-verify.yml) — copy
it to `.github/workflows/verify.yml` to enable it; it runs both verifier
modes against a PostgreSQL 16 service (baseline must fail, solution must
pass). Until then, the recorded evidence is
[`docs/verification-log.md`](docs/verification-log.md) plus the local /
Docker reproduction commands above.
