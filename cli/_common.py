"""Shared CLI helpers: gateway selection and the red/green dispatch ledger."""
from __future__ import annotations

import logging
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("NINE_LIVES_DATA_DIR", str(ROOT / "data"))

RED, GREEN, YELLOW, DIM, BOLD, RESET = "\033[31m", "\033[32m", "\033[33m", "\033[2m", "\033[1m", "\033[0m"


def load_env_file() -> None:
    """Load infra/config.env (KEY=VALUE) without overriding the real environment."""
    path = ROOT / "infra" / "config.env"
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.strip().strip('"')
                if v.startswith("${") and ":-" in v:          # ${VAR:-default}
                    v = os.environ.get(k.strip(), v[2:-1].split(":-", 1)[1])
                os.environ.setdefault(k.strip(), v)


def gateway(target: str):
    if target == "aws":
        load_env_file()
        e = os.environ
        e.setdefault("NINE_LIVES_FUNCTION", e.get("FUNCTION_NAME", "nine-lives-dispatch"))
        e.setdefault("NINE_LIVES_INCIDENTS_TABLE", e.get("INCIDENTS_TABLE", "nine-lives-incidents"))
        e.setdefault("NINE_LIVES_LEDGER_TABLE", e.get("LEDGER_TABLE", "nine-lives-dispatch-ledger"))
        e.setdefault("NINE_LIVES_RUN_LOG_TABLE", e.get("RUN_LOG_TABLE", "nine-lives-run-log"))
        e.setdefault("NINE_LIVES_MODEL_ID", e.get("MODEL_ID", "us.anthropic.claude-haiku-4-5-20251001-v1:0"))
        e.setdefault("AWS_REGION", e.get("REGION", "us-east-1"))
        from nine_lives.gateway.aws import AwsGateway
        return AwsGateway()
    logging.disable(logging.CRITICAL)
    from nine_lives.gateway.local import LocalGateway
    return LocalGateway()


def _majority(values):
    return Counter(values).most_common(1)[0][0] if values else None


def render_ledger(title: str, gw, run_id: str) -> str:
    labels = gw.container.labels
    incidents = {i.incident_id: i for i in gw.incidents(run_id)}
    truth = {iid: _majority([labels.get(m) for m in inc.message_ids]) for iid, inc in incidents.items()}
    rows = gw.ledger(run_id)
    per_household = Counter(truth.get(r.incident_id) for r in rows)
    seen: Counter = Counter()
    lines = [f"{BOLD}{title}{RESET}",
             f"  {'household':<10}{'incident':<11}{'unit':<9}{'attempt':>7}  location"]
    for r in rows:
        h = truth.get(r.incident_id) or "?"
        seen[h] += 1
        color = RED if per_household[h] > 1 else GREEN
        tag = "  DUPLICATE: second unit to the same household" if seen[h] > 1 else ""
        where = incidents[r.incident_id].location_text if r.incident_id in incidents else ""
        lines.append(f"{color}  {h:<10}{r.incident_id:<11}{r.unit_id:<9}{r.attempt:>7}  {where}{tag}{RESET}")
    report = gw.report(run_id)
    for h in report.missed_incidents:
        lines.append(f"{RED}  {h:<10}{'-':<11}{'-':<9}{'-':>7}  MISSED: no unit was ever sent{RESET}")
    return "\n".join(lines)
