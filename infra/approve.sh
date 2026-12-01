#!/usr/bin/env bash
# Complete the approval callback: infra/approve.sh <callback_id> [approve|deny]
source "$(dirname "$0")/lib.sh"
CALLBACK_ID="${1:?callback id (shown by run_demo.py, the UI, or infra/status.sh)}"
DECISION="${2:-approve}"
APPROVED=$([[ "$DECISION" == "approve" ]] && echo true || echo false)
"${AWS[@]}" lambda send-durable-execution-callback-success --callback-id "$CALLBACK_ID" \
  --cli-binary-format raw-in-base64-out --result "{\"approved\":$APPROVED,\"approver\":\"cli\"}"
ok "callback sent: approved=$APPROVED"
