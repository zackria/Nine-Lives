#!/usr/bin/env bash
# Write build/endpoints.md: every AWS service Nine Lives uses, with its API endpoint, resource ARNs
# and console links. Read-only: changes no AWS resources. The file is git-ignored (ARNs contain the
# account id); share the console links, not the ARNs.
source "$(dirname "$0")/lib.sh"
mkdir -p "$BUILD_DIR"

q() { "${AWS[@]}" "$@" --output text 2>/dev/null || echo "n/a"; }
export FUNCTION_ARN ALIAS_ARN ALIAS_VERSION ROLE_ARN INCIDENTS_ARN LEDGER_ARN RUN_LOG_ARN PROFILE_ARN BACKUP_PROFILE_ARN \
       LOG_GROUP LOG_GROUP_STATE ACCOUNT_ID
FUNCTION_ARN="$(q lambda get-function-configuration --function-name "$FUNCTION_NAME" --query FunctionArn)"
ALIAS_ARN="$(q lambda get-alias --function-name "$FUNCTION_NAME" --name "$ALIAS" --query AliasArn)"
ALIAS_VERSION="$(q lambda get-alias --function-name "$FUNCTION_NAME" --name "$ALIAS" --query FunctionVersion)"
ROLE_ARN="$(q iam get-role --role-name "$ROLE_NAME" --query Role.Arn)"
INCIDENTS_ARN="$(q dynamodb describe-table --table-name "$INCIDENTS_TABLE" --query Table.TableArn)"
LEDGER_ARN="$(q dynamodb describe-table --table-name "$LEDGER_TABLE" --query Table.TableArn)"
RUN_LOG_ARN="$(q dynamodb describe-table --table-name "$RUN_LOG_TABLE" --query Table.TableArn)"
PROFILE_ARN="$(q bedrock get-inference-profile --inference-profile-identifier "$MODEL_ID" --query inferenceProfileArn)"
BACKUP_PROFILE_ARN="$(q bedrock get-inference-profile --inference-profile-identifier "$BACKUP_MODEL_ID" --query inferenceProfileArn)"
LOG_GROUP="/aws/lambda/$FUNCTION_NAME"
LOG_GROUP_STATE="$(q logs describe-log-groups --log-group-name-prefix "$LOG_GROUP" --query 'length(logGroups)')"
ACCOUNT_ID="$(account_id)"
# Report the model mode the deployed alias actually runs, not the local config default.
AGENT_MODEL="$(q lambda get-function-configuration --function-name "$FUNCTION_NAME" --qualifier "$ALIAS" \
  --query Environment.Variables.NINE_LIVES_MODEL)"
export REGION FUNCTION_NAME ALIAS ROLE_NAME INCIDENTS_TABLE LEDGER_TABLE RUN_LOG_TABLE MODEL_ID BACKUP_MODEL_ID AGENT_MODEL

python3 - "$BUILD_DIR/endpoints.md" <<'PY'
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

e = os.environ
r = e["REGION"]
con = f"https://{r}.console.aws.amazon.com"
enc = lambda s: quote(s, safe="")
log_group_console = e["LOG_GROUP"].replace("/", "$252F")


def link(url: str) -> str:
    return f"[{url}]({url})"


def code(value: str) -> str:
    return f"`{value}`"


services = [
    ("AWS Lambda (durable functions)", f"https://lambda.{r}.amazonaws.com", "Runs the triage agent and dispatch workflow; checkpoints, replay, approval callbacks"),
    ("Amazon DynamoDB", f"https://dynamodb.{r}.amazonaws.com", "incidents, dispatch-ledger and run-log tables"),
    ("Amazon Bedrock Runtime", f"https://bedrock-runtime.{r}.amazonaws.com", "Model calls (Converse / ConverseStream)"),
    ("Amazon Bedrock (control plane)", f"https://bedrock.{r}.amazonaws.com", "Model access and inference profiles"),
    ("Amazon CloudWatch Logs", f"https://logs.{r}.amazonaws.com", "Function logs"),
    ("AWS IAM", "https://iam.amazonaws.com", "Execution role and least-privilege policy (global)"),
    ("AWS STS", f"https://sts.{r}.amazonaws.com", "Resolves the account at deploy time"),
]

resources = [
    ("Lambda", "Durable function", code(e["FUNCTION_ARN"]),
     link(f"{con}/lambda/home?region={r}#/functions/{enc(e['FUNCTION_NAME'])}?tab=configuration")),
    ("Lambda", f"Alias `{e['ALIAS']}` -> version {e['ALIAS_VERSION']} (invoke target)", code(e["ALIAS_ARN"]),
     link(f"{con}/lambda/home?region={r}#/functions/{enc(e['FUNCTION_NAME'])}/aliases/{enc(e['ALIAS'])}?tab=configuration")),
    ("DynamoDB", f"Table `{e['INCIDENTS_TABLE']}`", code(e["INCIDENTS_ARN"]),
     link(f"{con}/dynamodbv2/home?region={r}#item-explorer?table={enc(e['INCIDENTS_TABLE'])}")),
    ("DynamoDB", f"Table `{e['LEDGER_TABLE']}`", code(e["LEDGER_ARN"]),
     link(f"{con}/dynamodbv2/home?region={r}#item-explorer?table={enc(e['LEDGER_TABLE'])}")),
    ("DynamoDB", f"Table `{e['RUN_LOG_TABLE']}`", code(e["RUN_LOG_ARN"]),
     link(f"{con}/dynamodbv2/home?region={r}#item-explorer?table={enc(e['RUN_LOG_TABLE'])}")),
    ("Bedrock", f"Primary model `{e['MODEL_ID']}`", code(e["PROFILE_ARN"]),
     link(f"{con}/bedrock/home?region={r}#/inference-profiles")),
    ("Bedrock", f"Backup model `{e['BACKUP_MODEL_ID']}`", code(e["BACKUP_PROFILE_ARN"]),
     link(f"{con}/bedrock/home?region={r}#/modelaccess")),
    ("CloudWatch Logs", f"Log group `{e['LOG_GROUP']}`"
     + ("" if e["LOG_GROUP_STATE"] not in ("0", "n/a") else " (created on first invocation)"),
     code(f"arn:aws:logs:{r}:{e['ACCOUNT_ID']}:log-group:{e['LOG_GROUP']}"),
     link(f"{con}/cloudwatch/home?region={r}#logsV2:log-groups/log-group/{log_group_console}")),
    ("IAM", f"Execution role `{e['ROLE_NAME']}`", code(e["ROLE_ARN"]),
     link(f"https://console.aws.amazon.com/iam/home#/roles/details/{enc(e['ROLE_NAME'])}?section=permissions")),
]

lines = [
    "# Nine Lives - deployment endpoints", "",
    f"Updated {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC} · region `{r}` · agent model mode `{e['AGENT_MODEL']}`", "",
    "> This file contains your AWS account id. It is git-ignored; do not commit or screenshot it.",
    "> No public HTTP API is provisioned: every AWS endpoint requires signed (SigV4) requests,",
    "> and console links require AWS sign-in.", "",
    "## Service API endpoints", "",
    "| Service | Endpoint | Used for |", "|---|---|---|",
    *[f"| {s} | {code(u)} | {why} |" for s, u, why in services], "",
    "## Deployed resources", "",
    "| Service | Resource | ARN | Console |", "|---|---|---|---|",
    *[f"| {s} | {name} | {arn} | {url} |" for s, name, arn, url in resources], "",
    "## Operator access", "",
    "| Access point | How |", "|---|---|",
    f"| Streamlit UI | {link('http://localhost:8501')} after `.venv/bin/streamlit run ui/app.py` |",
    "| Start a run | `.venv/bin/python cli/run_demo.py --target aws` or `infra/invoke.sh <run_id>` |",
    "| Approve dispatches | Streamlit Approve button or `infra/approve.sh <callback_id> approve` |",
    "| Run status and audit trail | `infra/status.sh <run_id>` |",
    "| Suspension evidence | `.venv/bin/python cli/evidence.py <run_id>` |",
]
content = "\n".join(lines) + "\n"
path = Path(sys.argv[1])
tmp = path.with_suffix(".md.tmp")
tmp.write_text(content)
tmp.replace(path)
print(f"Endpoints written to {path} ({len(services)} services, {len(resources)} resources).")
PY
