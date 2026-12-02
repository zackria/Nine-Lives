#!/usr/bin/env bash
# Delete EVERYTHING Nine Lives created: public UI (ECS/ALB/ECR/SGs), kill switch (budget/alarm/SNS/Lambda),
# then the core stack (teardown.sh). Idempotent; missing resources are skipped. Asks for confirmation unless --yes.
source "$(dirname "$0")/lib.sh"
if [[ "${1:-}" != "--yes" ]]; then
  read -r -p "Delete ALL Nine Lives resources (UI, kill switch, core stack) in $REGION? [y/N] " a
  [[ "$a" == "y" ]] || exit 1
fi
ACCOUNT_ID="$(account_id)"
C=nine-lives-ui; KS=nine-lives-kill-switch
try() { "$@" >/dev/null 2>&1 && ok "ok: ${*:3:4}" || true; }

log "Kill switch"
"${AWS[@]}" budgets delete-budget --account-id "$ACCOUNT_ID" --budget-name $KS >/dev/null 2>&1 || true
try "${AWS[@]}" cloudwatch delete-alarms --alarm-names $KS-bedrock-daily
try "${AWS[@]}" sns delete-topic --topic-arn "arn:aws:sns:$REGION:$ACCOUNT_ID:nine-lives-spend-alerts"
try "${AWS[@]}" lambda delete-function --function-name $KS
for p in kill; do try "${AWS[@]}" iam delete-role-policy --role-name $KS-role --policy-name $p; done
try "${AWS[@]}" iam detach-role-policy --role-name $KS-role --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
try "${AWS[@]}" iam delete-role --role-name $KS-role
try "${AWS[@]}" logs delete-log-group --log-group-name /aws/lambda/$KS

log "Public UI"
try "${AWS[@]}" ecs update-service --cluster $C --service $C --desired-count 0
try "${AWS[@]}" ecs delete-service --cluster $C --service $C --force
"${AWS[@]}" ecs wait services-inactive --cluster $C --services $C 2>/dev/null || true
try "${AWS[@]}" ecs delete-cluster --cluster $C
for td in $("${AWS[@]}" ecs list-task-definitions --family-prefix $C --query 'taskDefinitionArns[]' --output text 2>/dev/null); do
  try "${AWS[@]}" ecs deregister-task-definition --task-definition "$td"
done
ALB_ARN="$("${AWS[@]}" elbv2 describe-load-balancers --names $C --query 'LoadBalancers[0].LoadBalancerArn' --output text 2>/dev/null || true)"
if [[ -n "$ALB_ARN" && "$ALB_ARN" != None ]]; then
  try "${AWS[@]}" elbv2 delete-load-balancer --load-balancer-arn "$ALB_ARN"
  "${AWS[@]}" elbv2 wait load-balancers-deleted --load-balancer-arns "$ALB_ARN" 2>/dev/null || true
fi
TG_ARN="$("${AWS[@]}" elbv2 describe-target-groups --names $C --query 'TargetGroups[0].TargetGroupArn' --output text 2>/dev/null || true)"
[[ -n "$TG_ARN" && "$TG_ARN" != None ]] && try "${AWS[@]}" elbv2 delete-target-group --target-group-arn "$TG_ARN"
sleep 20  # let ENIs release before deleting security groups
for sg in nine-lives-ui-task nine-lives-ui-alb; do
  id="$("${AWS[@]}" ec2 describe-security-groups --filters Name=group-name,Values=$sg --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || true)"
  [[ -n "$id" && "$id" != None ]] && try "${AWS[@]}" ec2 delete-security-group --group-id "$id"
done
try "${AWS[@]}" ecr delete-repository --repository-name nine-lives-ui --force
try "${AWS[@]}" logs delete-log-group --log-group-name /ecs/nine-lives-ui
try "${AWS[@]}" iam delete-role-policy --role-name nine-lives-ui-task-role --policy-name nine-lives-ui
try "${AWS[@]}" iam detach-role-policy --role-name nine-lives-ui-exec-role --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
for r in nine-lives-ui-task-role nine-lives-ui-exec-role; do
  try "${AWS[@]}" iam delete-role-policy --role-name $r --policy-name nine-lives-kill-switch-deny
  try "${AWS[@]}" iam delete-role --role-name $r
done
rm -f "$BUILD_DIR/frontend_url.txt"

log "Core stack"
# Remove the kill-switch deny policy / concurrency cap first so the role and function can be deleted cleanly.
try "${AWS[@]}" iam delete-role-policy --role-name "$ROLE_NAME" --policy-name nine-lives-kill-switch-deny
try "${AWS[@]}" lambda delete-function-concurrency --function-name "$FUNCTION_NAME"
"$INFRA_DIR/teardown.sh" --yes
ok "Teardown complete. Run infra/status.sh to confirm nothing remains."
