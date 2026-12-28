# Verification log

Real runs recorded 2026-12-28T19:44:23+08:00 (Asia/Shanghai), after the verifier was extended
(8 DB constraint probes, numeric scale check, API status/email filters,
soft-deleted detail 404; 29 checks total). Environment: Python 3.12,
Django 5.2.20, psycopg 3, PostgreSQL 16.2 (pgserver-bundled real
PostgreSQL, unix socket). Each verifier run used a fresh, empty database
(`billing_baseline` / `billing_solution`). SQLite was used only for fast
iteration during development and is not delivery evidence. Docker was not
available in the recording environment, so the Docker path in README.md
was not executed here; the equivalent local commands below were run
against real PostgreSQL 16.2. GitHub Actions is not enabled on the
repository (workflow upload rejected with HTTP 403, token has no
`workflows` permission); see README "CI status".

Commands:

```bash
DATABASE_URL=postgresql://postgres:@/billing_baseline?host=/tmp/pg19952 \
  python verifier/verify.py --mode baseline   # exit 1 (expected FAIL)
bash solution/apply.sh                        # on a copy of the repo
DATABASE_URL=postgresql://postgres:@/billing_solution?host=/tmp/pg19952 \
  python verifier/verify.py --mode solution   # exit 0 (expected PASS)
python workspace/manage.py makemigrations --check --dry-run
```

## Baseline (must FAIL) — exit 1, 0/29 checks passed

```text
mode=baseline db=postgresql PostgreSQL 16.2 on x86_64-pc-linux-gnu, compiled by gcc (GCC) 10.2.1 20210130 (Red Hat 10.2.1-11), 64-bit
== migrate to legacy 0001, inject adversarial dirty data ==
injected=28 expected_legal=11 expected_quarantine=17 legal_total=237.70
== run candidate migrations ==
Operations to perform:
  Apply all migrations: billing
Running migrations:
  No migrations to apply.
[FAIL] normalized tables exist -- tables=['django_migrations', 'legacy_invoices']
[FAIL] legacy_invoices removed (contract)
[FAIL] expand/backfill/contract: >=3 migrations after 0001 -- billing migrations=['0001_initial']
[FAIL] conservation: counts -- normalized tables missing
[FAIL] conservation: totals -- normalized tables missing
[FAIL] quarantine set/reasons/raw_payload -- normalized tables missing
[FAIL] accounts deduplicated -- normalized tables missing
[FAIL] per-invoice fields -- normalized tables missing
[FAIL] line items match -- normalized tables missing
[FAIL] grouped by normalized email -- normalized tables missing
[FAIL] constraint: illegal status -- normalized tables missing
[FAIL] constraint: duplicate email -- normalized tables missing
[FAIL] constraint: case-variant email -- normalized tables missing
[FAIL] constraint: FK to missing account -- normalized tables missing
[FAIL] constraint: quantity <= 0 -- normalized tables missing
[FAIL] constraint: negative unit_price -- normalized tables missing
[FAIL] constraint: negative total_amount -- normalized tables missing
[FAIL] constraint: negative line_total -- normalized tables missing
[FAIL] money columns numeric scale=2 -- normalized tables missing
[FAIL] API list matches new schema -- normalized tables missing
[FAIL] API include_deleted -- normalized tables missing
[FAIL] API status filter -- normalized tables missing
[FAIL] API email filter -- normalized tables missing
[FAIL] API detail + 404 -- normalized tables missing
[FAIL] API soft-deleted detail 404 -- normalized tables missing
[FAIL] API POST lands in new tables -- normalized tables missing
[FAIL] API POST validation -- normalized tables missing
[FAIL] direct write visible via API -- normalized tables missing
[FAIL] rollback one step + re-apply lossless -- normalized tables missing
SUMMARY mode=baseline: 0/29 checks passed
```

## Reference solution (must PASS) — exit 0, 29/29 checks passed

```text
mode=solution db=postgresql PostgreSQL 16.2 on x86_64-pc-linux-gnu, compiled by gcc (GCC) 10.2.1 20210130 (Red Hat 10.2.1-11), 64-bit
== migrate to legacy 0001, inject adversarial dirty data ==
injected=28 expected_legal=11 expected_quarantine=17 legal_total=237.70
== run candidate migrations ==
Operations to perform:
  Apply all migrations: billing
Running migrations:
  Applying billing.0002_expand... OK
  Applying billing.0003_backfill... OK
  Applying billing.0004_contract... OK
[PASS] normalized tables exist -- tables=['accounts', 'django_migrations', 'invoice_line_items', 'invoices', 'quarantined_invoices']
[PASS] legacy_invoices removed (contract)
[PASS] expand/backfill/contract: >=3 migrations after 0001 -- billing migrations=['0001_initial', '0002_expand', '0003_backfill', '0004_contract']
[PASS] conservation: old rows = invoices + quarantine -- old=28 invoices=11 quarantine=17
[PASS] conservation: legal total = invoice total = line-item total -- legal=237.70 invoices=237.70 items=237.70
[PASS] quarantine keeps legacy_id/reason/raw_payload
[PASS] accounts deduplicated by normalized email -- accounts=['alice@example.test', 'bob@example.test', 'carol@example.test', 'dave@example.test', 'erin@example.test', 'frank@example.test', 'grace@example.test', 'heidi@example.test', 'ivan@example.test', 'xena@example.test']
[PASS] per-invoice fields (id/email/status/total/deleted_at/created_at)
[PASS] line items match expected exactly
[PASS] grouped by normalized email: counts and totals -- want={'alice@example.test': (2, Decimal('40.28')), 'bob@example.test': (1, Decimal('30.03')), 'carol@example.test': (1, Decimal('0.00')), 'dave@example.test': (1, Decimal('50.00')), 'erin@example.test': (1, Decimal('7.50')), 'frank@example.test': (1, Decimal('2.68')), 'grace@example.test': (1, Decimal('0.01')), 'heidi@example.test': (1, Decimal('0.52')), 'ivan@example.test': (1, Decimal('100.00')), 'xena@example.test': (1, Decimal('6.68'))} got={'alice@example.test': (2, Decimal('40.28')), 'bob@example.test': (1, Decimal('30.03')), 'carol@example.test': (1, Decimal('0.00')), 'dave@example.test': (1, Decimal('50.00')), 'erin@example.test': (1, Decimal('7.50')), 'frank@example.test': (1, Decimal('2.68')), 'grace@example.test': (1, Decimal('0.01')), 'heidi@example.test': (1, Decimal('0.52')), 'ivan@example.test': (1, Decimal('100.00')), 'xena@example.test': (1, Decimal('6.68'))}
[PASS] constraint: illegal status rejected by DB
[PASS] constraint: duplicate email rejected by DB
[PASS] constraint: case-variant duplicate email rejected by DB
[PASS] constraint: FK to missing account rejected by DB
[PASS] constraint: quantity <= 0 rejected by DB
[PASS] constraint: negative unit_price rejected by DB
[PASS] constraint: negative total_amount rejected by DB
[PASS] constraint: negative line_total rejected by DB
[PASS] money columns are numeric scale=2 -- information_schema=[{'table_name': 'invoices', 'column_name': 'total_amount', 'data_type': 'numeric', 'numeric_scale': 2}, {'table_name': 'invoice_line_items', 'column_name': 'unit_price', 'data_type': 'numeric', 'numeric_scale': 2}, {'table_name': 'invoice_line_items', 'column_name': 'line_total', 'data_type': 'numeric', 'numeric_scale': 2}]
[PASS] API GET list matches new schema (deleted/quarantine hidden) -- status=200 ids=[1001, 1002, 1003, 1004, 1006, 1007, 1008, 1009, 1011]
[PASS] API GET include_deleted=1 shows soft-deleted legal rows
[PASS] API GET ?status= filter (canonical + alias/case) -- want_paid=[1001, 1002, 1009, 1011]
[PASS] API GET ?email= filter (case-insensitive) -- want_alice=[1001, 1002]
[PASS] API GET detail + quarantined id 404 -- detail=200 quarantined=404
[PASS] API GET soft-deleted detail 404 unless include_deleted=1 -- deleted=404 shown=200
[PASS] API POST lands in new tables, reuses account, sequence-safe id -- status=201 body={'id': 2021, 'customer_email': 'alice@example.test', 'status': 'paid', 'line_items': [{'description': 'New work', 'quantity': 2, 'unit_price': '0.10', 'line_total': '0.20'}, {'description': 'More', 'quantity': 1, 'unit_price': '0.20', 'line_total': '0.20'}], 'total_amount': '0.40', 'is_deleted': False, 'created_at': '2026-12-28T11:44:16.378714+00:00'}
[PASS] API POST validation rejects bad status/quantity with 400 -- bad_status=400 bad_qty=400
[PASS] direct new-table write visible via API GET -- status=200 id=2022
[PASS] rollback one step restores legacy, re-apply 100% identical -- target=0003_backfill legacy_rows_after_rollback=30 mid_equal=True after_equal=True
SUMMARY mode=solution: 29/29 checks passed
```

## makemigrations --check (solution applied)

```text
MAKEMIGRATIONS_EXIT=0
No changes detected
```

## Extra checks run on the same PostgreSQL 16.2

- `seed_legacy` on the baseline seeds 14 dirty legacy rows and is
  idempotent: a second run without `--force` prints
  `legacy_invoices not empty; use --force to reseed` and changes nothing.
- Backfill idempotency / full rollback cycle: after a passing solution
  verifier run (13 invoices incl. API-created + direct-written rows,
  17 quarantined), `migrate billing 0002` then `migrate billing`
  re-applies backfill + contract and preserves everything:
  accounts=11, invoices=13, invoice_line_items=14,
  quarantined_invoices=17, invoice total=250.44
  (= 237.70 migrated + 0.40 API POST + 12.34 direct write),
  `legacy_invoices` dropped again.
