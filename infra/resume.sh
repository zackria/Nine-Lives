#!/usr/bin/env bash
# Undo the kill switch: remove deny policies and the concurrency cap, then redeploy the public UI (new ALB URL).
source "$(dirname "$0")/lib.sh"
for r in nine-lives-ui-task-role "$ROLE_NAME"; do
  "${AWS[@]}" iam delete-role-policy --role-name "$r" --policy-name nine-lives-kill-switch-deny 2>/dev/null || true
done
"${AWS[@]}" lambda delete-function-concurrency --function-name "$FUNCTION_NAME" 2>/dev/null || true
sleep 10
"$INFRA_DIR/deploy_frontend.sh"
