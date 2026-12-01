#!/usr/bin/env bash
# Deploy the Streamlit control room publicly: ECR image -> IAM roles -> ECS Fargate behind a public ALB (HTTP).
# (App Runner is closed to new accounts, hence Fargate + ALB.)
source "$(dirname "$0")/lib.sh"
ACCOUNT_ID="$(account_id)"
REPO=nine-lives-ui; SERVICE=nine-lives-ui; TASK_ROLE=nine-lives-ui-task-role; EXEC_ROLE=nine-lives-ui-exec-role; CLUSTER=nine-lives-ui; LOG=/ecs/nine-lives-ui
IMAGE="$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com/$REPO:latest"

log "ECR repository"
"${AWS[@]}" ecr describe-repositories --repository-names $REPO >/dev/null 2>&1 || \
  "${AWS[@]}" ecr create-repository --repository-name $REPO >/dev/null
log "Build and push image"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com" >/dev/null
docker build --platform linux/amd64 -f "$INFRA_DIR/Dockerfile.ui" -t "$IMAGE" "$ROOT_DIR"
docker push "$IMAGE" >/dev/null

mkrole() { # name
  local name="$1"
  "${AWS[@]}" iam get-role --role-name "$name" >/dev/null 2>&1 || {
    "${AWS[@]}" iam create-role --role-name "$name" --tags Key=project,Value=nine-lives \
      --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
    NEWROLE=1; }
}
NEWROLE=0
mkrole $EXEC_ROLE; mkrole $TASK_ROLE
"${AWS[@]}" iam attach-role-policy --role-name $EXEC_ROLE --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
T="arn:aws:dynamodb:$REGION:$ACCOUNT_ID:table"
"${AWS[@]}" iam put-role-policy --role-name $TASK_ROLE --policy-name nine-lives-ui --policy-document "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Effect\":\"Allow\",\"Action\":[\"lambda:InvokeFunction\",\"lambda:ListDurableExecutionsByFunction\",\"lambda:GetDurableExecution\",\"lambda:GetDurableExecutionHistory\",\"lambda:SendDurableExecutionCallbackSuccess\",\"lambda:SendDurableExecutionCallbackFailure\"],\"Resource\":[\"arn:aws:lambda:$REGION:$ACCOUNT_ID:function:$FUNCTION_NAME\",\"arn:aws:lambda:$REGION:$ACCOUNT_ID:function:$FUNCTION_NAME:*\"]},
  {\"Effect\":\"Allow\",\"Action\":[\"dynamodb:GetItem\",\"dynamodb:Scan\",\"dynamodb:Query\"],\"Resource\":[\"$T/$INCIDENTS_TABLE\",\"$T/$LEDGER_TABLE\",\"$T/$RUN_LOG_TABLE\"]}]}"
[[ "$NEWROLE" == 1 ]] && { log "IAM propagation"; sleep 15; }

log "Network (default VPC)"
VPC="$("${AWS[@]}" ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)"
SUBNETS="$("${AWS[@]}" ec2 describe-subnets --filters Name=vpc-id,Values=$VPC Name=default-for-az,Values=true --query 'Subnets[].SubnetId' --output text)"
SUBNET_LIST="${SUBNETS// /,}"; SUBNET_LIST="${SUBNET_LIST//$'\t'/,}"
sg() { # name desc
  local name="$1" desc="$2" id
  id="$("${AWS[@]}" ec2 describe-security-groups --filters Name=group-name,Values="$name" Name=vpc-id,Values=$VPC --query 'SecurityGroups[0].GroupId' --output text)"
  [[ "$id" == None ]] && id="$("${AWS[@]}" ec2 create-security-group --group-name "$name" --description "$desc" --vpc-id $VPC --query GroupId --output text)"
  echo "$id"; }
ALB_SG="$(sg nine-lives-ui-alb 'Nine Lives UI ALB')"; TASK_SG="$(sg nine-lives-ui-task 'Nine Lives UI task')"
"${AWS[@]}" ec2 authorize-security-group-ingress --group-id $ALB_SG --protocol tcp --port 80 --cidr 0.0.0.0/0 >/dev/null 2>&1 || true
"${AWS[@]}" ec2 authorize-security-group-ingress --group-id $TASK_SG --protocol tcp --port 8501 --source-group $ALB_SG >/dev/null 2>&1 || true

# Optional TLS: export CERT_ARN=<ACM certificate arn> to serve HTTPS on 443 and redirect 80 -> 443.
# Without a certificate (needs a domain you own) the ALB serves plain HTTP; the app handles no secrets.
SCHEME=https; [[ -z "${CERT_ARN:-}" ]] && SCHEME=http
log "Load balancer"
ALB_ARN="$("${AWS[@]}" elbv2 describe-load-balancers --names $SERVICE --query 'LoadBalancers[0].LoadBalancerArn' --output text 2>/dev/null || true)"
if [[ -z "$ALB_ARN" || "$ALB_ARN" == None ]]; then
  ALB_ARN="$("${AWS[@]}" elbv2 create-load-balancer --name $SERVICE --subnets ${SUBNET_LIST//,/ } --security-groups $ALB_SG \
    --scheme internet-facing --type application --query 'LoadBalancers[0].LoadBalancerArn' --output text)"
  "${AWS[@]}" elbv2 modify-load-balancer-attributes --load-balancer-arn "$ALB_ARN" --attributes Key=idle_timeout.timeout_seconds,Value=300 >/dev/null
fi
TG_ARN="$("${AWS[@]}" elbv2 describe-target-groups --names $SERVICE --query 'TargetGroups[0].TargetGroupArn' --output text 2>/dev/null || true)"
if [[ -z "$TG_ARN" || "$TG_ARN" == None ]]; then
  # NOSONAR: plain HTTP only on the ALB-to-task hop inside the VPC; the task security group admits only the ALB.
  TG_ARN="$("${AWS[@]}" elbv2 create-target-group --name $SERVICE --protocol HTTP --port 8501 --vpc-id $VPC --target-type ip \
    --health-check-path /_stcore/health --query 'TargetGroups[0].TargetGroupArn' --output text)"
fi

if [[ "$("${AWS[@]}" elbv2 describe-listeners --load-balancer-arn "$ALB_ARN" --query 'length(Listeners)' --output text)" == 0 ]]; then
  if [[ -n "${CERT_ARN:-}" ]]; then
  "${AWS[@]}" elbv2 create-listener --load-balancer-arn "$ALB_ARN" --protocol HTTPS --port 443 --certificates CertificateArn="$CERT_ARN" \
    --default-actions Type=forward,TargetGroupArn="$TG_ARN" >/dev/null
  # NOSONAR: port 80 only redirects to HTTPS (a certificate was supplied).
  "${AWS[@]}" elbv2 create-listener --load-balancer-arn "$ALB_ARN" --protocol HTTP --port 80 \
    --default-actions 'Type=redirect,RedirectConfig={Protocol=HTTPS,Port=443,StatusCode=HTTP_301}' >/dev/null
  "${AWS[@]}" ec2 authorize-security-group-ingress --group-id "$ALB_SG" --protocol tcp --port 443 --cidr 0.0.0.0/0 >/dev/null 2>&1 || true
else
  # NOSONAR: documented fallback when no ACM certificate/domain exists; the app handles no secrets (see CERT_ARN note above).
  "${AWS[@]}" elbv2 create-listener --load-balancer-arn "$ALB_ARN" --protocol HTTP --port 80 \
    --default-actions Type=forward,TargetGroupArn="$TG_ARN" >/dev/null
  fi
fi

log "ECS cluster, task definition, service"
"${AWS[@]}" logs create-log-group --log-group-name $LOG >/dev/null 2>&1 || true
"${AWS[@]}" ecs create-cluster --cluster-name $CLUSTER >/dev/null
TD="$(cat <<JSON
{"family":"$SERVICE","networkMode":"awsvpc","requiresCompatibilities":["FARGATE"],"cpu":"1024","memory":"2048",
 "executionRoleArn":"arn:aws:iam::$ACCOUNT_ID:role/$EXEC_ROLE","taskRoleArn":"arn:aws:iam::$ACCOUNT_ID:role/$TASK_ROLE",
 "containerDefinitions":[{"name":"ui","image":"$IMAGE","essential":true,"portMappings":[{"containerPort":8501}],
  "logConfiguration":{"logDriver":"awslogs","options":{"awslogs-group":"$LOG","awslogs-region":"$REGION","awslogs-stream-prefix":"ui"}}}]}
JSON
)"
TD_ARN="$("${AWS[@]}" ecs register-task-definition --cli-input-json "$TD" --query taskDefinition.taskDefinitionArn --output text)"
if [[ "$("${AWS[@]}" ecs describe-services --cluster $CLUSTER --services $SERVICE --query 'services[?status==`ACTIVE`]|length(@)' --output text)" == 0 ]]; then
  "${AWS[@]}" ecs create-service --cluster $CLUSTER --service-name $SERVICE --task-definition "$TD_ARN" --desired-count 1 \
    --launch-type FARGATE --health-check-grace-period-seconds 90 \
    --network-configuration "awsvpcConfiguration={subnets=[$SUBNET_LIST],securityGroups=[$TASK_SG],assignPublicIp=ENABLED}" \
    --load-balancers "targetGroupArn=$TG_ARN,containerName=ui,containerPort=8501" >/dev/null
else
  "${AWS[@]}" ecs update-service --cluster $CLUSTER --service $SERVICE --task-definition "$TD_ARN" --desired-count 1 --force-new-deployment >/dev/null
fi
log "Waiting for service to stabilise"
"${AWS[@]}" ecs wait services-stable --cluster $CLUSTER --services $SERVICE
DNS="$("${AWS[@]}" elbv2 describe-load-balancers --load-balancer-arns "$ALB_ARN" --query 'LoadBalancers[0].DNSName' --output text)"
echo "$SCHEME://$DNS" > "$BUILD_DIR/frontend_url.txt"  # NOSONAR: scheme is https when CERT_ARN is set; http only in the documented no-certificate fallback
ok "Public URL: $SCHEME://$DNS"  # NOSONAR: same as above
