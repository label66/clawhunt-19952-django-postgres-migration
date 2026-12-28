#!/usr/bin/env python3
"""Black-box acceptance verifier for the legacy billing migration.

Runs against a FRESH database (DATABASE_URL). It migrates to the legacy
0001 schema, injects adversarial dirty rows with raw SQL, snapshots them,
runs the candidate's migrations, then checks conservation, quarantine,
database-level constraints, API compatibility and one-step rollback.
It never imports candidate models/views: only raw SQL, the migration
graph, and HTTP requests issued in-process via django.test.Client are
observed (no live server is started).

Usage:
  DATABASE_URL=postgresql://... python verifier/verify.py --mode solution
  DATABASE_URL=postgresql://... python verifier/verify.py --mode baseline
Exit 0 = every check passed, 1 = at least one failed, 2 = bad setup.
"""
import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

CENT = Decimal("0.01")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALIASES = {
    "draft": "draft", "new": "draft",
    "pending": "pending", "unpaid": "pending", "open": "pending",
    "awaiting_payment": "pending", "awaitingpayment": "pending",
    "paid": "paid", "completed": "paid", "settled": "paid",
    "overdue": "overdue", "late": "overdue", "past_due": "overdue",
    "cancelled": "cancelled", "canceled": "cancelled", "void": "cancelled",
    "refunded": "refunded", "refund": "refunded",
}

# (id, email, status, line_items, total_amount, is_deleted)
INJECTED = [
    (1001, "Alice@Example.Test", "PAID ",
     [{"description": "Hosting", "quantity": 1, "unit_price": 0.1},
      {"description": "Support", "quantity": 1, "unit_price": 0.2}], 0.1 + 0.2, 0),
    (1002, " alice@example.test ", "paid",
     [{"description": "Hosting", "quantity": 2, "unit_price": 19.99}], 39.98, 0),
    (1003, "bob@example.test", "Unpaid",
     [{"description": "Seats", "quantity": 3, "unit_price": 10.005}], 30.03, 0),
    (1004, "carol@example.test", "awaiting payment", [], 0.0, 0),
    (1005, "dave@example.test", "void",
     [{"description": "Setup", "quantity": 1, "unit_price": 50.0}], 50.0, 1),
    (1006, "erin@example.test", "past-due",
     [{"description": "Addon", "quantity": 1, "unit_price": 7.5}], 7.5, 0),
    (1007, "frank@example.test", "refund",
     [{"description": "Credit", "quantity": 1, "unit_price": 2.675}], 2.68, 0),
    (1008, "grace@example.test", "new",
     [{"description": "Trial", "quantity": 1, "unit_price": 0.005}], 0.01, 0),
    (1009, "heidi@example.test", "settled",
     [{"description": "Usage", "quantity": 4, "unit_price": 0.125}], 0.52, 0),
    (1010, "ivan@example.test", "late",
     [{"description": "Hosting", "quantity": 1, "unit_price": 100.0}], 100.0, 1),
    (1011, "xena@example.test", "paid",
     [{"description": "  String price  ", "quantity": 2, "unit_price": "3.335"}], 6.68, 0),
    # --- must be quarantined with these exact reasons ---
    (2001, "", "paid", [{"description": "Orphan", "quantity": 1, "unit_price": 9.99}], 9.99, 0),
    (2002, "not-an-email", "paid", [{"description": "X", "quantity": 1, "unit_price": 3.0}], 3.0, 0),
    (2003, "   ", "paid", [{"description": "X", "quantity": 1, "unit_price": 3.0}], 3.0, 0),
    (2004, "judy@example.test", "unknown_xyz",
     [{"description": "X", "quantity": 1, "unit_price": 1.0}], 1.0, 0),
    (2005, "kyle@example.test", "",
     [{"description": "X", "quantity": 1, "unit_price": 1.0}], 1.0, 0),
    (2006, "lena@example.test", "paid",
     [{"description": "X", "quantity": 1, "unit_price": 10.0}], 10.0, 2),
    (2007, "mike@example.test", "paid",
     [{"description": "X", "quantity": 1, "unit_price": 10.0}], 10.0, -1),
    (2008, "nina@example.test", "paid", "{broken json", 12.0, 0),
    (2009, "omar@example.test", "paid", None, 12.0, 0),
    (2010, "paul@example.test", "paid",
     [{"description": "X", "quantity": 0, "unit_price": 1.0}], 0.0, 0),
    (2011, "quinn@example.test", "paid",
     [{"description": "X", "quantity": 1.5, "unit_price": 1.0}], 1.5, 0),
    (2012, "ruth@example.test", "paid",
     [{"description": "X", "quantity": 1, "unit_price": -5.0}], -5.0, 0),
    (2013, "sam@example.test", "paid",
     [{"description": "X", "quantity": 1, "unit_price": 10.0}], 999.0, 0),
    (2014, "tina@example.test", "paid",
     [{"description": "X", "quantity": 1, "unit_price": 10.0}], -10.0, 0),
    (2015, "uma@example.test", "paid", [], 5.0, 0),
    (2016, "victor@example.test", "paid", [{"quantity": 1, "unit_price": 1.0}], 1.0, 0),
    (2017, "wendy@example.test", "paid",
     [{"description": "X", "quantity": True, "unit_price": 1.0}], 1.0, 0),
]
CREATED = "2026-01-01T10:00:00+00:00"

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))
    return bool(ok)


# ---- independent re-implementation of the instruction.md rules ----
def money(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        amount = Decimal(str(value).strip())
        return amount.quantize(CENT, rounding=ROUND_HALF_UP) if amount.is_finite() else None
    except (InvalidOperation, ValueError, AttributeError):
        return None


def classify(row):
    email = row["customer_email"].strip().lower() \
        if isinstance(row["customer_email"], str) else ""
    if not EMAIL_RE.match(email):
        return "invalid_email", None
    status = ALIASES.get(re.sub(r"[\s\-]+", "_", (row["status"] or "").strip().lower())) \
        if isinstance(row["status"], str) else None
    if status is None:
        return "invalid_status", None
    if isinstance(row["is_deleted"], bool) or row["is_deleted"] not in (0, 1):
        return "invalid_is_deleted", None
    raw_items = row["line_items"]
    if not isinstance(raw_items, list):
        return "invalid_line_items", None
    items, items_total = [], Decimal("0.00")
    for entry in raw_items:
        if not isinstance(entry, dict):
            return "invalid_line_items", None
        desc, qty = entry.get("description"), entry.get("quantity")
        unit = money(entry.get("unit_price"))
        if not isinstance(desc, str) or not desc.strip():
            return "invalid_line_items", None
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            return "invalid_line_items", None
        if unit is None or unit < 0:
            return "invalid_line_items", None
        line_total = (unit * qty).quantize(CENT, rounding=ROUND_HALF_UP)
        items.append({"description": desc.strip(), "quantity": qty,
                      "unit_price": unit, "line_total": line_total})
        items_total += line_total
    total = money(row["total_amount"])
    if total is None or total < 0:
        return "invalid_total", None
    if total != items_total:
        return "total_mismatch", None
    return None, {"email": email, "status": status, "items": items, "total": total}


def as_dt(value):
    if value is None:
        return None
    if not isinstance(value, datetime):
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def as_money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["baseline", "solution"], default="solution")
    parser.add_argument("--workspace", default=None,
                        help="Django project dir (default: <repo>/workspace)")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parent.parent
    workspace = Path(args.workspace).resolve() if args.workspace else repo / "workspace"
    sys.path.insert(0, str(workspace))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from django.core.management import call_command
    from django.db import IntegrityError, connection, transaction
    from django.db.migrations.executor import MigrationExecutor
    from django.test import Client

    def tables():
        return set(connection.introspection.table_names())

    def fetch(sql, params=()):
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            cols = [c[0] for c in cursor.description]
            return [dict(zip(cols, row)) for row in cursor.fetchall()]

    def scalar(sql, params=()):
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchone()[0]

    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute("SELECT version()")
        else:
            cursor.execute("SELECT sqlite_version()")
        print(f"mode={args.mode} db={connection.vendor} {cursor.fetchone()[0]}")

    if "legacy_invoices" in tables() and scalar("SELECT COUNT(*) FROM legacy_invoices"):
        print("ERROR: database is not fresh (legacy_invoices has rows); "
              "point DATABASE_URL at an empty database")
        return 2

    print("== migrate to legacy 0001, inject adversarial dirty data ==")
    call_command("migrate", "billing", "0001", verbosity=0, interactive=False)
    with connection.cursor() as cursor:
        for row_id, email, status, items, total, deleted in INJECTED:
            cursor.execute(
                "INSERT INTO legacy_invoices (id, customer_email, status,"
                " line_items, total_amount, is_deleted, created_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [row_id, email, status, json.dumps(items), total, deleted, CREATED])
    snapshot = fetch("SELECT * FROM legacy_invoices ORDER BY id")
    for row in snapshot:
        if isinstance(row["line_items"], str):
            row["line_items"] = json.loads(row["line_items"])
    expected_legal, expected_quarantine = {}, {}
    for row in snapshot:
        reason, parsed = classify(row)
        if reason is None:
            expected_legal[row["id"]] = (row, parsed)
        else:
            expected_quarantine[row["id"]] = (row, reason)
    legal_total = sum(p["total"] for _, p in expected_legal.values())
    print(f"injected={len(snapshot)} expected_legal={len(expected_legal)} "
          f"expected_quarantine={len(expected_quarantine)} legal_total={legal_total}")

    print("== run candidate migrations ==")
    call_command("migrate", verbosity=1, interactive=False)

    new_tables = {"accounts", "invoices", "invoice_line_items", "quarantined_invoices"}
    have_new = new_tables <= tables()
    check("normalized tables exist", have_new, f"tables={sorted(tables())}")
    check("legacy_invoices removed (contract)", "legacy_invoices" not in tables())
    executor = MigrationExecutor(connection)
    leaf = [n for n in executor.loader.graph.leaf_nodes() if n[0] == "billing"]
    plan = executor.loader.graph.forwards_plan(leaf[0]) if leaf else []
    check("expand/backfill/contract: >=3 migrations after 0001",
          len(plan) >= 4, f"billing migrations={[n[1] for n in plan]}")
    if not have_new:
        for name in ("conservation: counts", "conservation: totals",
                     "quarantine set/reasons/raw_payload", "accounts deduplicated",
                     "per-invoice fields", "line items match",
                     "grouped by normalized email", "constraint: illegal status",
                     "constraint: duplicate email", "constraint: case-variant email",
                     "constraint: FK to missing account", "constraint: quantity <= 0",
                     "constraint: negative unit_price",
                     "constraint: negative total_amount",
                     "constraint: negative line_total",
                     "money columns numeric scale=2",
                     "API list matches new schema",
                     "API include_deleted", "API status filter",
                     "API email filter", "API detail + 404",
                     "API soft-deleted detail 404",
                     "API POST lands in new tables",
                     "API POST validation", "direct write visible via API",
                     "rollback one step + re-apply lossless"):
            check(name, False, "normalized tables missing")
        return summary(args.mode)

    invoices = fetch("SELECT i.*, a.email AS account_email FROM invoices i"
                     " JOIN accounts a ON a.id = i.account_id ORDER BY i.id")
    by_legacy = {r["legacy_id"]: r for r in invoices if r["legacy_id"] is not None}
    quarantine = fetch("SELECT * FROM quarantined_invoices ORDER BY legacy_id")
    q_by_legacy = {r["legacy_id"]: r for r in quarantine}
    accounts = fetch("SELECT * FROM accounts ORDER BY id")
    line_items = fetch("SELECT * FROM invoice_line_items"
                       " ORDER BY invoice_id, position, id")

    check("conservation: old rows = invoices + quarantine",
          len(snapshot) == len(invoices) + len(quarantine)
          and set(by_legacy) == set(expected_legal)
          and set(q_by_legacy) == set(expected_quarantine),
          f"old={len(snapshot)} invoices={len(invoices)} quarantine={len(quarantine)}")
    inv_total = sum(as_money(r["total_amount"]) for r in invoices)
    items_total = sum(as_money(r["line_total"]) for r in line_items)
    check("conservation: legal total = invoice total = line-item total",
          legal_total == inv_total == items_total,
          f"legal={legal_total} invoices={inv_total} items={items_total}")

    q_ok, q_detail = True, ""
    for legacy_id, (row, reason) in expected_quarantine.items():
        got = q_by_legacy.get(legacy_id)
        if got is None or got["reason"] != reason:
            q_ok, q_detail = False, f"legacy {legacy_id}: want {reason}, got {got}"
            break
        raw = got["raw_payload"]
        if isinstance(raw, str):
            raw = json.loads(raw)
        if not (raw.get("customer_email") == row["customer_email"]
                and raw.get("status") == row["status"]
                and raw.get("is_deleted") == row["is_deleted"]
                and json.dumps(raw.get("line_items"), sort_keys=True, default=str)
                == json.dumps(row["line_items"], sort_keys=True, default=str)
                and str(raw.get("total_amount")) in (str(row["total_amount"]),
                                                     repr(row["total_amount"]))):
            q_ok, q_detail = False, f"legacy {legacy_id}: raw_payload mismatch {raw}"
            break
    check("quarantine keeps legacy_id/reason/raw_payload", q_ok, q_detail)

    want_emails = {p["email"] for _, p in expected_legal.values()}
    got_emails = [a["email"] for a in accounts]
    check("accounts deduplicated by normalized email",
          set(got_emails) == want_emails and len(got_emails) == len(set(got_emails))
          and all(e == e.strip().lower() for e in got_emails),
          f"accounts={sorted(got_emails)}")

    fields_ok, detail = True, ""
    for legacy_id, (row, parsed) in expected_legal.items():
        got = by_legacy.get(legacy_id)
        if got is None:
            fields_ok, detail = False, f"legacy {legacy_id} missing"
            break
        if not (got["id"] == legacy_id
                and got["account_email"] == parsed["email"]
                and got["status"] == parsed["status"]
                and as_money(got["total_amount"]) == parsed["total"]
                and (got["deleted_at"] is not None) == (row["is_deleted"] == 1)
                and as_dt(got["created_at"]) == as_dt(row["created_at"])):
            fields_ok, detail = False, f"legacy {legacy_id}: {got} vs {parsed}"
            break
    check("per-invoice fields (id/email/status/total/deleted_at/created_at)",
          fields_ok, detail)

    items_ok, detail = True, ""
    for legacy_id, (_, parsed) in expected_legal.items():
        got = [i for i in line_items if i["invoice_id"] == legacy_id]
        want = parsed["items"]
        if len(got) != len(want) or any(
                g["description"] != w["description"] or g["quantity"] != w["quantity"]
                or as_money(g["unit_price"]) != w["unit_price"]
                or as_money(g["line_total"]) != w["line_total"]
                for g, w in zip(got, want)):
            items_ok, detail = False, f"legacy {legacy_id}: {got} vs {want}"
            break
    check("line items match expected exactly", items_ok, detail)

    want_groups = {}
    for _, parsed in expected_legal.values():
        count, total = want_groups.get(parsed["email"], (0, Decimal("0.00")))
        want_groups[parsed["email"]] = (count + 1, total + parsed["total"])
    got_groups = {}
    for r in invoices:
        count, total = got_groups.get(r["account_email"], (0, Decimal("0.00")))
        got_groups[r["account_email"]] = (count + 1, total + as_money(r["total_amount"]))
    check("grouped by normalized email: counts and totals",
          want_groups == got_groups, f"want={want_groups} got={got_groups}")

    # ---- database-level constraints must reject raw SQL writes ----
    def insert_row(table, values):
        with connection.cursor() as cursor:
            description = connection.introspection.get_table_description(cursor, table)
        filler = {"created_at": datetime.now(timezone.utc),
                  "updated_at": datetime.now(timezone.utc),
                  "email": "probe-unique@example.test", "status": "paid",
                  "description": "probe", "quantity": 1, "position": 0,
                  "unit_price": Decimal("1.00"), "line_total": Decimal("1.00"),
                  "total_amount": Decimal("1.00"), "reason": "probe",
                  "raw_payload": "{}", "legacy_id": 999000001}
        row = dict(values)
        for field in description:
            if field.name == "id" or field.name in row:
                continue
            if not field.null_ok and field.default is None:
                row[field.name] = filler.get(field.name, "probe")
        cols = ", ".join(row)
        marks = ", ".join(["%s"] * len(row))
        with connection.cursor() as cursor:
            cursor.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})",
                           list(row.values()))

    def must_reject(name, table, values):
        try:
            with transaction.atomic():
                insert_row(table, values)
        except IntegrityError:
            check(name, True)
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            check(name, False, f"wrong error: {type(exc).__name__}: {exc}")
        else:
            check(name, False, "raw insert unexpectedly succeeded")

    alice = next(a for a in accounts if a["email"] == "alice@example.test")
    some_invoice = invoices[0]["id"]
    must_reject("constraint: illegal status rejected by DB", "invoices",
                {"account_id": alice["id"], "status": "unknown_xyz",
                 "total_amount": Decimal("1.00"), "legacy_id": 999000002})
    must_reject("constraint: duplicate email rejected by DB", "accounts",
                {"email": "alice@example.test"})
    must_reject("constraint: case-variant duplicate email rejected by DB", "accounts",
                {"email": "ALICE@EXAMPLE.TEST"})
    must_reject("constraint: FK to missing account rejected by DB", "invoices",
                {"account_id": 999999999, "status": "paid",
                 "total_amount": Decimal("1.00"), "legacy_id": 999000003})
    must_reject("constraint: quantity <= 0 rejected by DB", "invoice_line_items",
                {"invoice_id": some_invoice, "description": "bad", "quantity": 0,
                 "unit_price": Decimal("1.00"), "line_total": Decimal("0.00")})
    must_reject("constraint: negative unit_price rejected by DB", "invoice_line_items",
                {"invoice_id": some_invoice, "description": "bad", "quantity": 1,
                 "unit_price": Decimal("-1.00"), "line_total": Decimal("-1.00")})
    must_reject("constraint: negative total_amount rejected by DB", "invoices",
                {"account_id": alice["id"], "status": "paid",
                 "total_amount": Decimal("-1.00"), "legacy_id": 999000004})
    must_reject("constraint: negative line_total rejected by DB",
                "invoice_line_items",
                {"invoice_id": some_invoice, "description": "bad", "quantity": 1,
                 "unit_price": Decimal("1.00"), "line_total": Decimal("-1.00")})

    # Money columns must be numeric with scale 2 (not float/double).
    money_cols = {("invoices", "total_amount"),
                  ("invoice_line_items", "unit_price"),
                  ("invoice_line_items", "line_total")}
    if connection.vendor == "postgresql":
        rows = fetch(
            "SELECT table_name, column_name, data_type, numeric_scale"
            " FROM information_schema.columns"
            " WHERE table_schema = current_schema()"
            " AND (table_name, column_name) IN"
            " (('invoices','total_amount'),"
            "  ('invoice_line_items','unit_price'),"
            "  ('invoice_line_items','line_total'))")
        scale_ok = {(r["table_name"], r["column_name"]) for r in rows} == money_cols \
            and all(r["data_type"] == "numeric" and r["numeric_scale"] == 2
                    for r in rows)
        scale_detail = f"information_schema={rows}"
    else:  # SQLite convenience fallback: declared type must be decimal(12,2)-like
        scale_ok, scale_detail = True, ""
        for table, col in sorted(money_cols):
            decl = {r["name"]: (r["type"] or "").lower()
                    for r in fetch(f"PRAGMA table_info({table})")}
            if "decimal" not in decl.get(col, "") and "numeric" not in decl.get(col, ""):
                scale_ok, scale_detail = False, f"{table}.{col} type={decl.get(col)}"
    check("money columns are numeric scale=2", scale_ok, scale_detail)

    # ---- API compatibility ----
    client = Client()
    resp = client.get("/api/invoices/")
    api_rows = resp.json().get("data", []) if resp.status_code == 200 else []
    want_visible = {lid for lid, (row, _) in expected_legal.items()
                    if row["is_deleted"] == 0}
    api_ok = resp.status_code == 200 and {r["id"] for r in api_rows} == want_visible
    if api_ok:
        for r in api_rows:
            _, parsed = expected_legal[r["id"]]
            if not (r["customer_email"] == parsed["email"]
                    and r["status"] == parsed["status"]
                    and r["total_amount"] == str(parsed["total"])
                    and r["is_deleted"] is False
                    and [i["description"] for i in r["line_items"]]
                    == [i["description"] for i in parsed["items"]]
                    and all(i["unit_price"] == str(w["unit_price"])
                            for i, w in zip(r["line_items"], parsed["items"]))):
                api_ok = False
                break
    check("API GET list matches new schema (deleted/quarantine hidden)", api_ok,
          f"status={resp.status_code} ids={[r.get('id') for r in api_rows]}")
    resp_all = client.get("/api/invoices/?include_deleted=1")
    check("API GET include_deleted=1 shows soft-deleted legal rows",
          resp_all.status_code == 200
          and {r["id"] for r in resp_all.json().get("data", [])} == set(expected_legal))
    want_paid = {lid for lid, (row, parsed) in expected_legal.items()
                 if row["is_deleted"] == 0 and parsed["status"] == "paid"}
    resp_status = client.get("/api/invoices/?status=paid")
    resp_alias = client.get("/api/invoices/?status=PAID")
    check("API GET ?status= filter (canonical + alias/case)",
          resp_status.status_code == 200
          and {r["id"] for r in resp_status.json().get("data", [])} == want_paid
          and resp_alias.status_code == 200
          and {r["id"] for r in resp_alias.json().get("data", [])} == want_paid,
          f"want_paid={sorted(want_paid)}")
    want_alice = {lid for lid, (row, parsed) in expected_legal.items()
                  if row["is_deleted"] == 0
                  and parsed["email"] == "alice@example.test"}
    resp_email = client.get("/api/invoices/?email=Alice@Example.Test")
    check("API GET ?email= filter (case-insensitive)",
          resp_email.status_code == 200
          and {r["id"] for r in resp_email.json().get("data", [])} == want_alice,
          f"want_alice={sorted(want_alice)}")
    one = client.get("/api/invoices/1001/")
    missing = client.get("/api/invoices/2001/")  # quarantined: must 404
    check("API GET detail + quarantined id 404",
          one.status_code == 200 and one.json().get("total_amount") == "0.30"
          and one.json().get("customer_email") == "alice@example.test"
          and missing.status_code == 404,
          f"detail={one.status_code} quarantined={missing.status_code}")
    deleted = client.get("/api/invoices/1005/")  # soft-deleted legal row
    deleted_shown = client.get("/api/invoices/1005/?include_deleted=1")
    check("API GET soft-deleted detail 404 unless include_deleted=1",
          deleted.status_code == 404 and deleted_shown.status_code == 200
          and deleted_shown.json().get("is_deleted") is True,
          f"deleted={deleted.status_code} shown={deleted_shown.status_code}")

    before_max = max(r["id"] for r in snapshot)
    resp = client.post("/api/invoices/", data=json.dumps({
        "customer_email": " Alice@EXAMPLE.test ", "status": "PAID ",
        "line_items": [{"description": "New work", "quantity": 2,
                        "unit_price": 0.1},
                       {"description": "More", "quantity": 1, "unit_price": 0.2}],
    }), content_type="application/json")
    posted = resp.json() if resp.status_code in (200, 201) else {}
    db_posted = fetch("SELECT i.*, a.email AS account_email FROM invoices i"
                      " JOIN accounts a ON a.id = i.account_id WHERE i.id = %s",
                      [posted.get("id", -1)])
    check("API POST lands in new tables, reuses account, sequence-safe id",
          resp.status_code == 201 and posted.get("total_amount") == "0.40"
          and posted.get("customer_email") == "alice@example.test"
          and isinstance(posted.get("id"), int) and posted["id"] > before_max
          and len(db_posted) == 1
          and scalar("SELECT COUNT(*) FROM accounts"
                     " WHERE lower(email) = 'alice@example.test'") == 1
          and scalar("SELECT COUNT(*) FROM invoice_line_items"
                     " WHERE invoice_id = %s", [posted["id"]]) == 2,
          f"status={resp.status_code} body={posted}")
    bad_status = client.post("/api/invoices/", data=json.dumps({
        "customer_email": "new@example.test", "status": "unknown_xyz",
        "line_items": []}), content_type="application/json")
    bad_qty = client.post("/api/invoices/", data=json.dumps({
        "customer_email": "new@example.test", "status": "paid",
        "line_items": [{"description": "X", "quantity": 0, "unit_price": 1}]}),
        content_type="application/json")
    check("API POST validation rejects bad status/quantity with 400",
          bad_status.status_code == 400 and bad_qty.status_code == 400
          and scalar("SELECT COUNT(*) FROM accounts"
                     " WHERE email = 'new@example.test'") == 0,
          f"bad_status={bad_status.status_code} bad_qty={bad_qty.status_code}")

    # Direct write to new tables must be visible through the API.
    with transaction.atomic():
        insert_row("accounts", {"email": "direct@example.test"})
        direct_account = scalar("SELECT id FROM accounts"
                                " WHERE email = 'direct@example.test'")
        insert_row("invoices", {"account_id": direct_account, "status": "pending",
                                "total_amount": Decimal("12.34"),
                                "legacy_id": None})
        direct_invoice = scalar("SELECT MAX(id) FROM invoices"
                                " WHERE account_id = %s", [direct_account])
        insert_row("invoice_line_items",
                   {"invoice_id": direct_invoice, "description": "Direct",
                    "quantity": 1, "unit_price": Decimal("12.34"),
                    "line_total": Decimal("12.34")})
    resp = client.get(f"/api/invoices/{direct_invoice}/")
    check("direct new-table write visible via API GET",
          resp.status_code == 200
          and resp.json().get("customer_email") == "direct@example.test"
          and resp.json().get("total_amount") == "12.34"
          and direct_invoice > before_max,
          f"status={resp.status_code} id={direct_invoice}")

    # ---- rollback one step, then re-apply: nothing may change ----
    def dump_new_tables():
        dump = {}
        for table in sorted(new_tables):
            rows = fetch(f"SELECT * FROM {table} ORDER BY id")
            dump[table] = [tuple(sorted(
                (k, json.dumps(v, sort_keys=True, default=str))
                for k, v in row.items())) for row in rows]
        return dump

    before = dump_new_tables()
    rollback_ok, detail = False, ""
    try:
        target = plan[-2]
        MigrationExecutor(connection).migrate([target])
        legacy_back = "legacy_invoices" in tables()
        legacy_count = scalar("SELECT COUNT(*) FROM legacy_invoices") \
            if legacy_back else -1
        mid = dump_new_tables()
        MigrationExecutor(connection).migrate([plan[-1]])
        after = dump_new_tables()
        rollback_ok = (legacy_back and legacy_count >= len(snapshot)
                       and mid == before and after == before
                       and "legacy_invoices" not in tables())
        detail = (f"target={target[1]} legacy_rows_after_rollback={legacy_count} "
                  f"mid_equal={mid == before} after_equal={after == before}")
    except Exception as exc:  # noqa: BLE001
        detail = f"{type(exc).__name__}: {exc}"
    check("rollback one step restores legacy, re-apply 100% identical",
          rollback_ok, detail)
    return summary(args.mode)


def summary(mode):
    passed = sum(1 for _, ok in RESULTS if ok)
    print(f"SUMMARY mode={mode}: {passed}/{len(RESULTS)} checks passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
