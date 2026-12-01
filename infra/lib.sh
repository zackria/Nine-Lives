#!/usr/bin/env bash
# Shared helpers for the AWS CLI scripts. Sourced, not executed.
set -euo pipefail

INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$INFRA_DIR/.." && pwd)"
BUILD_DIR="$ROOT_DIR/build"
# shellcheck disable=SC1091
set -a; source "$INFRA_DIR/config.env"; set +a
export AWS_PAGER=""
AWS=(aws --region "$REGION" --no-cli-pager)

log()  { printf '\033[1m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m    %s\033[0m\n' "$*"; }
die()  { printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

account_id() { "${AWS[@]}" sts get-caller-identity --query Account --output text; }

# Strip the cross-region prefix (us./global.) to get the foundation model id.
base_model_id() { local model_id="$1"; echo "$model_id" | sed -E 's/^(us|eu|apac|global)\.//'; }
