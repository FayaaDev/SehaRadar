#!/bin/sh
# Project-only deterministic report tick. Deployment/enablement needs separate approval.
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
HERMES_AGENT_ROOT="${HERMES_AGENT_ROOT:-/home/fayaalink/.hermes/hermes-agent}"
PYTHONPATH="$ROOT/integrations/seha_operations:$HERMES_AGENT_ROOT"
export PYTHONPATH
exec "$HERMES_AGENT_ROOT/.venv/bin/python" -m seha_ops.reports --send-scheduled
