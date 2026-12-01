#!/usr/bin/env bash
# Show a run: execution status, pending approval callback ids, and the audit trail.
source "$(dirname "$0")/lib.sh"
RUN_ID="${1:?run id}"
ARN="$("${AWS[@]}" lambda list-durable-executions-by-function --function-name "$FUNCTION_NAME" \
  --durable-execution-name "$RUN_ID" --query 'DurableExecutions[0].DurableExecutionArn' --output text)"
"${AWS[@]}" lambda get-durable-execution --durable-execution-arn "$ARN" \
  --query '{status:Status,started:StartTimestamp,ended:EndTimestamp}' --output table
"${AWS[@]}" dynamodb query --table-name "$RUN_LOG_TABLE" --consistent-read \
  --key-condition-expression "run_id = :r AND seq < :m" \
  --expression-attribute-values "{\":r\":{\"S\":\"$RUN_ID\"},\":m\":{\"S\":\"marker#\"}}" \
  --query 'Items[].[step.S,outcome.S,attempt.N,subject.S,detail.S]' --output table
