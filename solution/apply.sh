#!/usr/bin/env bash
# Apply the reference solution on top of a workspace checkout.
# Usage: bash solution/apply.sh [repo-root]   (default: current directory)
set -euo pipefail
ROOT="${1:-.}"
cp "$ROOT/solution/billing/models.py" "$ROOT/workspace/billing/models.py"
cp "$ROOT/solution/billing/views.py" "$ROOT/workspace/billing/views.py"
cp "$ROOT/solution/billing/migrations/0002_expand.py" \
   "$ROOT/solution/billing/migrations/0003_backfill.py" \
   "$ROOT/solution/billing/migrations/0004_contract.py" \
   "$ROOT/workspace/billing/migrations/"
cp "$ROOT/solution/billing/management/commands/seed_legacy.py" \
   "$ROOT/workspace/billing/management/commands/seed_legacy.py"
echo "solution applied: normalized models/views + 0002_expand/0003_backfill/0004_contract"
echo "next: set DATABASE_URL, then run: python workspace/manage.py migrate"
