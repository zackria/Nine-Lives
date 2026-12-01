#!/usr/bin/env bash
# Start one durable execution: infra/invoke.sh <run_id> [protected|naive] [seed] [chaos true|false]
source "$(dirname "$0")/lib.sh"
RUN_ID="${1:?run id}"; MODE="${2:-protected}"; SEED="${3:-9}"; CHAOS="${4:-true}"
"${AWS[@]}" lambda invoke --function-name "$FUNCTION_NAME" --qualifier "$ALIAS" \
  --invocation-type Event --durable-execution-name "$RUN_ID" \
  --cli-binary-format raw-in-base64-out \
  --payload "{\"run_id\":\"$RUN_ID\",\"mode\":\"$MODE\",\"seed\":$SEED,\"chaos\":$CHAOS}" \
  "$BUILD_DIR/invoke-out.json" --query '{status:StatusCode,execution:DurableExecutionArn}'
