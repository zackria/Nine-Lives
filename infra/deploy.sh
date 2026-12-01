#!/usr/bin/env bash
# Idempotent deploy with the AWS CLI only: 2 DynamoDB tables -> IAM role -> durable Lambda -> alias.
# Durable execution can only be enabled when a function is created (NFR-7); this script handles that.
source "$(dirname "$0")/lib.sh"

ACCOUNT_ID="$(account_id)"; export ACCOUNT_ID
export MODEL_BASE_ID; MODEL_BASE_ID="$(base_model_id "$MODEL_ID")"
export BACKUP_MODEL_BASE_ID; BACKUP_MODEL_BASE_ID="$(base_model_id "$BACKUP_MODEL_ID")"
export FUNCTION_NAME INCIDENTS_TABLE LEDGER_TABLE RUN_LOG_TABLE REGION MODEL_ID BACKUP_MODEL_ID
mkdir -p "$BUILD_DIR"

# ---------------------------------------------------------------- 1. DynamoDB (on-demand)
ensure_table() {
  local name="$1" attrs="$2" keys="$3"
  if "${AWS[@]}" dynamodb describe-table --table-name "$name" >/dev/null 2>&1; then
    ok "table $name exists"
  else
    log "Creating table $name"
    "${AWS[@]}" dynamodb create-table --table-name "$name" --billing-mode PAY_PER_REQUEST \
      --attribute-definitions $attrs --key-schema $keys \
      --tags Key=project,Value=nine-lives >/dev/null
    "${AWS[@]}" dynamodb wait table-exists --table-name "$name"
    ok "table $name created"
  fi
}
ensure_table "$INCIDENTS_TABLE" "AttributeName=incident_key,AttributeType=S" "AttributeName=incident_key,KeyType=HASH"
ensure_table "$LEDGER_TABLE" "AttributeName=dispatch_key,AttributeType=S" "AttributeName=dispatch_key,KeyType=HASH"
ensure_table "$RUN_LOG_TABLE" "AttributeName=run_id,AttributeType=S AttributeName=seq,AttributeType=S" \
  "AttributeName=run_id,KeyType=HASH AttributeName=seq,KeyType=RANGE"

# ---------------------------------------------------------------- 2. IAM role (least privilege)
python3 -c 'import os,string,sys; print(string.Template(open(sys.argv[1]).read()).substitute(os.environ))' \
  "$INFRA_DIR/policies/least_privilege.json" > "$BUILD_DIR/policy.json"
if ROLE_ARN="$("${AWS[@]}" iam get-role --role-name "$ROLE_NAME" --query Role.Arn --output text 2>/dev/null)"; then
  ok "role $ROLE_NAME exists"
  NEW_ROLE=0
else
  log "Creating role $ROLE_NAME"
  ROLE_ARN="$("${AWS[@]}" iam create-role --role-name "$ROLE_NAME" \
    --assume-role-policy-document "file://$INFRA_DIR/policies/trust.json" \
    --tags Key=project,Value=nine-lives --query Role.Arn --output text)"
  NEW_ROLE=1
fi
"${AWS[@]}" iam put-role-policy --role-name "$ROLE_NAME" --policy-name nine-lives-least-privilege \
  --policy-document "file://$BUILD_DIR/policy.json"
ok "inline policy applied"
if [[ "$NEW_ROLE" == 1 ]]; then log "Waiting for IAM propagation"; sleep 12; fi

# ---------------------------------------------------------------- 3. Package
"$INFRA_DIR/package.sh"

# ---------------------------------------------------------------- 4. Durable Lambda function
ENV_VARS="Variables={NINE_LIVES_BACKEND=dynamodb,NINE_LIVES_MODEL=$AGENT_MODEL,NINE_LIVES_MODEL_ID=$MODEL_ID,NINE_LIVES_INCIDENTS_TABLE=$INCIDENTS_TABLE,NINE_LIVES_LEDGER_TABLE=$LEDGER_TABLE,NINE_LIVES_RUN_LOG_TABLE=$RUN_LOG_TABLE}"
if "${AWS[@]}" lambda get-function --function-name "$FUNCTION_NAME" >/dev/null 2>&1; then
  DURABLE="$("${AWS[@]}" lambda get-function-configuration --function-name "$FUNCTION_NAME" --query DurableConfig --output text)"
  [[ "$DURABLE" == "None" ]] && die "$FUNCTION_NAME exists without durable execution; run infra/teardown.sh first"
  log "Updating function code"
  "${AWS[@]}" lambda update-function-code --function-name "$FUNCTION_NAME" \
    --zip-file "fileb://$BUILD_DIR/function.zip" >/dev/null
  "${AWS[@]}" lambda wait function-updated-v2 --function-name "$FUNCTION_NAME"
  "${AWS[@]}" lambda update-function-configuration --function-name "$FUNCTION_NAME" \
    --memory-size "$MEMORY_MB" --timeout "$TIMEOUT_S" --environment "$ENV_VARS" >/dev/null
  "${AWS[@]}" lambda wait function-updated-v2 --function-name "$FUNCTION_NAME"
else
  log "Creating durable function $FUNCTION_NAME"
  "${AWS[@]}" lambda create-function --function-name "$FUNCTION_NAME" \
    --runtime python3.13 --architectures arm64 --handler nine_lives.handlers.lambda_handler.handler \
    --role "$ROLE_ARN" --zip-file "fileb://$BUILD_DIR/function.zip" \
    --memory-size "$MEMORY_MB" --timeout "$TIMEOUT_S" --environment "$ENV_VARS" \
    --durable-config "ExecutionTimeout=$EXECUTION_TIMEOUT_S,RetentionPeriodInDays=$RETENTION_DAYS" \
    --tags project=nine-lives >/dev/null
  "${AWS[@]}" lambda wait function-active-v2 --function-name "$FUNCTION_NAME"
fi
ok "function ready"

# ---------------------------------------------------------------- 5. Version + alias (qualified invokes)
VERSION="$("${AWS[@]}" lambda publish-version --function-name "$FUNCTION_NAME" --query Version --output text)"
if "${AWS[@]}" lambda get-alias --function-name "$FUNCTION_NAME" --name "$ALIAS" >/dev/null 2>&1; then
  "${AWS[@]}" lambda update-alias --function-name "$FUNCTION_NAME" --name "$ALIAS" --function-version "$VERSION" >/dev/null
else
  "${AWS[@]}" lambda create-alias --function-name "$FUNCTION_NAME" --name "$ALIAS" --function-version "$VERSION" >/dev/null
fi
ok "alias $ALIAS -> version $VERSION"
"$INFRA_DIR/endpoints.sh"
log "Deployed. Next: python cli/run_demo.py --target aws"
