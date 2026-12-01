#!/usr/bin/env bash
# Spend kill switch: AWS Budget ($LIMIT_USD/month) + real-time Bedrock token alarm -> SNS -> Lambda that
# stops the public UI and blocks Lambda/Bedrock. Billing data lags hours, so the token alarm is the fast path.
source "$(dirname "$0")/lib.sh"
LIMIT_USD="${LIMIT_USD:-10}"; BEDROCK_DAILY_USD="${BEDROCK_DAILY_USD:-3}"
ACCOUNT_ID="$(account_id)"
NAME=nine-lives-kill-switch; TOPIC=nine-lives-spend-alerts
UI_TASK_ROLE=nine-lives-ui-task-role

log "SNS topic"
TOPIC_ARN="$("${AWS[@]}" sns create-topic --name $TOPIC --query TopicArn --output text)"
"${AWS[@]}" sns set-topic-attributes --topic-arn "$TOPIC_ARN" --attribute-name Policy --attribute-value "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Sid\":\"budgets\",\"Effect\":\"Allow\",\"Principal\":{\"Service\":\"budgets.amazonaws.com\"},\"Action\":\"SNS:Publish\",\"Resource\":\"$TOPIC_ARN\",\"Condition\":{\"StringEquals\":{\"aws:SourceAccount\":\"$ACCOUNT_ID\"}}},
  {\"Sid\":\"cloudwatch\",\"Effect\":\"Allow\",\"Principal\":{\"Service\":\"cloudwatch.amazonaws.com\"},\"Action\":\"SNS:Publish\",\"Resource\":\"$TOPIC_ARN\",\"Condition\":{\"StringEquals\":{\"aws:SourceAccount\":\"$ACCOUNT_ID\"}}}]}"

log "Kill-switch role"
if ! "${AWS[@]}" iam get-role --role-name $NAME-role >/dev/null 2>&1; then
  "${AWS[@]}" iam create-role --role-name $NAME-role --tags Key=project,Value=nine-lives \
    --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  NEW=1
fi
"${AWS[@]}" iam attach-role-policy --role-name $NAME-role --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
"${AWS[@]}" iam put-role-policy --role-name $NAME-role --policy-name kill --policy-document "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Effect\":\"Allow\",\"Action\":\"ecs:UpdateService\",\"Resource\":\"arn:aws:ecs:$REGION:$ACCOUNT_ID:service/nine-lives-ui/nine-lives-ui\"},
  {\"Effect\":\"Allow\",\"Action\":\"iam:PutRolePolicy\",\"Resource\":[\"arn:aws:iam::$ACCOUNT_ID:role/$UI_TASK_ROLE\",\"arn:aws:iam::$ACCOUNT_ID:role/$ROLE_NAME\"]},
  {\"Effect\":\"Allow\",\"Action\":\"lambda:PutFunctionConcurrency\",\"Resource\":\"arn:aws:lambda:$REGION:$ACCOUNT_ID:function:$FUNCTION_NAME\"},
  {\"Effect\":\"Allow\",\"Action\":[\"elasticloadbalancing:DescribeLoadBalancers\",\"elasticloadbalancing:DeleteLoadBalancer\"],\"Resource\":\"*\"}]}"
[[ "${NEW:-0}" == 1 ]] && { log "IAM propagation"; sleep 12; }

log "Kill-switch Lambda"
( cd "$INFRA_DIR" && cp killswitch_lambda.py "$BUILD_DIR/lambda_function.py" && cd "$BUILD_DIR" && rm -f killswitch.zip && zip -q killswitch.zip lambda_function.py )
ENVV="Variables={CLUSTER=nine-lives-ui,SERVICE=nine-lives-ui,ALB_NAME=nine-lives-ui,FUNCTION_NAME=$FUNCTION_NAME,UI_TASK_ROLE=$UI_TASK_ROLE,DISPATCH_ROLE=$ROLE_NAME}"
if "${AWS[@]}" lambda get-function --function-name $NAME >/dev/null 2>&1; then
  "${AWS[@]}" lambda update-function-code --function-name $NAME --zip-file "fileb://$BUILD_DIR/killswitch.zip" >/dev/null
  "${AWS[@]}" lambda wait function-updated-v2 --function-name $NAME
  "${AWS[@]}" lambda update-function-configuration --function-name $NAME --environment "$ENVV" >/dev/null
else
  "${AWS[@]}" lambda create-function --function-name $NAME --runtime python3.13 --architectures arm64 \
    --handler lambda_function.handler --role "arn:aws:iam::$ACCOUNT_ID:role/$NAME-role" --timeout 60 \
    --zip-file "fileb://$BUILD_DIR/killswitch.zip" --environment "$ENVV" --tags project=nine-lives >/dev/null
  "${AWS[@]}" lambda wait function-active-v2 --function-name $NAME
fi
"${AWS[@]}" lambda add-permission --function-name $NAME --statement-id sns --action lambda:InvokeFunction \
  --principal sns.amazonaws.com --source-arn "$TOPIC_ARN" >/dev/null 2>&1 || true
"${AWS[@]}" sns subscribe --topic-arn "$TOPIC_ARN" --protocol lambda \
  --notification-endpoint "arn:aws:lambda:$REGION:$ACCOUNT_ID:function:$NAME" >/dev/null

log "AWS Budget \$$LIMIT_USD/month (notify at 80% actual, 100% actual, 100% forecast)"
"${AWS[@]}" budgets delete-budget --account-id "$ACCOUNT_ID" --budget-name $NAME >/dev/null 2>&1 || true
SUB="[{\"SubscriptionType\":\"SNS\",\"Address\":\"$TOPIC_ARN\"}]"
note() { echo "{\"Notification\":{\"NotificationType\":\"$1\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":$2,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":$SUB}"; }
"${AWS[@]}" budgets create-budget --account-id "$ACCOUNT_ID" \
  --budget "{\"BudgetName\":\"$NAME\",\"BudgetLimit\":{\"Amount\":\"$LIMIT_USD\",\"Unit\":\"USD\"},\"TimeUnit\":\"MONTHLY\",\"BudgetType\":\"COST\"}" \
  --notifications-with-subscribers "[$(note ACTUAL 80),$(note ACTUAL 100),$(note FORECASTED 100)]"

log "Bedrock token-spend alarm (\$$BEDROCK_DAILY_USD/day, real time)"
H=us.anthropic.claude-haiku-4-5-20251001-v1:0; S=us.anthropic.claude-sonnet-4-6
m() { echo "{\"Id\":\"$1\",\"MetricStat\":{\"Metric\":{\"Namespace\":\"AWS/Bedrock\",\"MetricName\":\"$2\",\"Dimensions\":[{\"Name\":\"ModelId\",\"Value\":\"$3\"}]},\"Period\":86400,\"Stat\":\"Sum\"},\"ReturnData\":false}"; }
"${AWS[@]}" cloudwatch put-metric-alarm --alarm-name $NAME-bedrock-daily --treat-missing-data notBreaching \
  --comparison-operator GreaterThanThreshold --threshold "$BEDROCK_DAILY_USD" --evaluation-periods 1 --datapoints-to-alarm 1 \
  --alarm-actions "$TOPIC_ARN" --metrics "[
  $(m hi InputTokenCount $H),$(m ho OutputTokenCount $H),$(m si InputTokenCount $S),$(m so OutputTokenCount $S),
  {\"Id\":\"usd\",\"Expression\":\"(FILL(hi,0)*1+FILL(ho,0)*5+FILL(si,0)*3+FILL(so,0)*15)/1000000\",\"Label\":\"Bedrock USD per day\",\"Period\":86400,\"ReturnData\":true}]"
ok "Kill switch armed: \$$LIMIT_USD/month budget + \$$BEDROCK_DAILY_USD/day Bedrock alarm -> $NAME"
