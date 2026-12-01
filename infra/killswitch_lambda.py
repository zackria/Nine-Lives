"""Spend kill switch: stops the public UI and blocks every paid code path. Reversible with infra/resume.sh."""
import json
import os

import boto3

REGION = os.environ["AWS_REGION"]
CLUSTER = os.environ["CLUSTER"]
SERVICE = os.environ["SERVICE"]
ALB_NAME = os.environ["ALB_NAME"]
FUNCTION_NAME = os.environ["FUNCTION_NAME"]
DENY_NAME = "nine-lives-kill-switch-deny"
DENY_ALL = json.dumps({"Version": "2012-10-17",
                       "Statement": [{"Effect": "Deny", "Action": "*", "Resource": "*"}]})


def handler(event, _context):
    dry = bool(event.get("dry_run")) if isinstance(event, dict) else False
    steps = []

    def act(label, fn):
        steps.append(label)
        if not dry:
            try:
                fn()
            except Exception as exc:  # keep going: every remaining step still matters
                steps.append(f"  ! {label} failed: {exc}")

    ecs, iam, lam, elb = (boto3.client(n, region_name=REGION) for n in ("ecs", "iam", "lambda", "elbv2"))
    act("ECS service desired count -> 0 (stops Fargate billing)",
        lambda: ecs.update_service(cluster=CLUSTER, service=SERVICE, desiredCount=0))
    for role in (os.environ["UI_TASK_ROLE"], os.environ["DISPATCH_ROLE"]):
        act(f"IAM deny-all on {role}",
            lambda r=role: iam.put_role_policy(RoleName=r, PolicyName=DENY_NAME, PolicyDocument=DENY_ALL))
    act(f"Lambda {FUNCTION_NAME} reserved concurrency -> 0 (blocks all invocations)",
        lambda: lam.put_function_concurrency(FunctionName=FUNCTION_NAME, ReservedConcurrentExecutions=0))

    def drop_alb():
        arn = elb.describe_load_balancers(Names=[ALB_NAME])["LoadBalancers"][0]["LoadBalancerArn"]
        elb.delete_load_balancer(LoadBalancerArn=arn)
    act("Delete the public load balancer (stops hourly ALB billing, URL goes offline)", drop_alb)
    print(json.dumps({"dry_run": dry, "trigger": str(event)[:500], "steps": steps}))
    return {"dry_run": dry, "steps": steps}
