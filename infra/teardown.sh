#!/usr/bin/env bash
# Delete everything deploy.sh created. Asks for confirmation unless --yes.
source "$(dirname "$0")/lib.sh"
if [[ "${1:-}" != "--yes" ]]; then
  read -r -p "Delete $FUNCTION_NAME, $ROLE_NAME, $INCIDENTS_TABLE, $LEDGER_TABLE, $RUN_LOG_TABLE in $REGION? [y/N] " a
  [[ "$a" == "y" ]] || exit 1
fi
"${AWS[@]}" lambda delete-function --function-name "$FUNCTION_NAME" 2>/dev/null && ok "function deleted" || true
"${AWS[@]}" iam delete-role-policy --role-name "$ROLE_NAME" --policy-name nine-lives-least-privilege 2>/dev/null || true
"${AWS[@]}" iam delete-role --role-name "$ROLE_NAME" 2>/dev/null && ok "role deleted" || true
for t in "$INCIDENTS_TABLE" "$LEDGER_TABLE" "$RUN_LOG_TABLE"; do
  "${AWS[@]}" dynamodb delete-table --table-name "$t" >/dev/null 2>&1 && ok "table $t deleted" || true
done
"${AWS[@]}" logs delete-log-group --log-group-name "/aws/lambda/$FUNCTION_NAME" 2>/dev/null || true
