#!/usr/bin/env bash
# The M15 audit workspace: Northstar's sandbox account in Floci, two audits and their wrappers.
#   labs/m15/audit.sh init [DIR]    copy the workspace to DIR (default ~/m15-audits) with the two pack skills in
#                                   DIR/.claude/skills; changes nothing else
#   labs/m15/audit.sh plant [DIR]   as the account owner (profile northstar-admin): terraform apply of account/ to
#                                   Floci, one rule added by hand afterwards (drift), 14 days of sample CPU, a sample
#                                   billing export, the list of planted findings and a record of the account for the
#                                   checker; then starts the audit's session (login)
#   labs/m15/audit.sh login [DIR]   give the audit profile (northstar-audit) a session valid for 12 hours
#   labs/m15/audit.sh expire [DIR]  end that session, as an SSO session ends overnight
#   labs/m15/audit.sh status [DIR]  Floci, the session, the planted account
# Floci must be running (labs/m7/floci.sh start). Nothing here reads ~/.aws or your AWS_ variables: the workspace's
# aws/config and aws/credentials hold Floci's test keys, which no real account accepts.
set -euo pipefail
LABS="$(cd "$(dirname "$0")/../.." && pwd)"
cmd="${1:-}"; WS="${2:-$HOME/m15-audits}"; WS="${WS%/}"

session() {  # $1 = expiry time (ISO 8601, UTC)
  printf '{"Version": 1, "AccessKeyId": "test", "SecretAccessKey": "test", "SessionToken": "m15-session", "Expiration": "%s"}\n' "$1" > "$WS/aws/session.json"
}
floci_up() { curl -fs http://localhost:4566/_floci/health >/dev/null 2>&1; }
admin() { env $(env | sed -n 's/^\(AWS_[A-Za-z0-9_]*\)=.*/-u \1/p') AWS_CONFIG_FILE="$WS/aws/config" \
  AWS_SHARED_CREDENTIALS_FILE="$WS/aws/credentials" AWS_PROFILE=northstar-admin AWS_EC2_METADATA_DISABLED=true AWS_PAGER= "$@"; }

case "$cmd" in
  init)
    [[ -e "$WS" ]] && { echo "$WS exists: keep it and pass another folder (audit.sh init ~/m15-audits-2), or remove it if you no longer need it" >&2; exit 1; }
    mkdir -p "$WS/.claude/skills" && cp -R "$LABS/labs/m15/workspace/." "$WS/"
    rm -f "$WS/audit.env.template"
    cp -R "$LABS/skills/security-audit" "$LABS/skills/finops-audit" "$WS/.claude/skills/"
    find "$WS" -name __pycache__ -prune -exec rm -rf {} +
    sed "s|@WS@|$WS|g" "$LABS/labs/m15/workspace/audit.env.template" > "$WS/audit.env"
    cat > "$WS/aws/config" <<CFG
# The audits' identity: a session that ends (aws/session.sh hands it to the AWS CLI, like an SSO login).
[profile northstar-audit]
region = us-east-1
endpoint_url = http://localhost:4566
credential_process = $WS/aws/session.sh

# You, the account owner, for audit.sh plant. Floci's test keys (in aws/credentials).
[profile northstar-admin]
region = us-east-1
endpoint_url = http://localhost:4566
CFG
    printf '[northstar-admin]\naws_access_key_id = test\naws_secret_access_key = test\n' > "$WS/aws/credentials"
    session "2000-01-01T00:00:00Z"
    echo "workspace ready: $WS"
    (cd "$WS" && find . -maxdepth 1 -type f -name '*.sh' | sort | sed 's|^\./|  |')
    echo "  .claude/skills/security-audit, .claude/skills/finops-audit"
    ;;
  plant)
    floci_up || { echo "Floci is not running: run labs/m7/floci.sh start first" >&2; exit 1; }
    [[ -f "$WS/audit.env" ]] || { echo "no workspace at $WS: run audit.sh init first" >&2; exit 1; }
    if [[ ! -f "$WS/.m15/planted.json" ]]; then
      admin python3 "$LABS/labs/m15/plant.py" precheck "$WS" || exit 1
    fi
    cd "$WS/account"
    echo "keep_until = \"$(python3 "$LABS/labs/m15/plant.py" keep-until)\"" > terraform.tfvars
    admin terraform init -input=false -no-color > /dev/null
    admin terraform apply -auto-approve -input=false -no-color > "$WS/.plant.log" 2>&1 || { tail -20 "$WS/.plant.log" >&2; exit 1; }
    admin terraform apply -refresh-only -auto-approve -input=false -no-color >> "$WS/.plant.log" 2>&1
    grep -E '^Apply complete' "$WS/.plant.log" | head -1
    app=$(admin terraform output -json ids | python3 -c 'import json,sys; print(json.load(sys.stdin)["sg_app"])')
    admin aws ec2 authorize-security-group-ingress --group-id "$app" --protocol tcp --port 3389 --cidr 203.0.113.0/24 > /dev/null
    echo "drift: port 3389 from 203.0.113.0/24 added to northstar-app by hand, outside Terraform"
    python3 "$LABS/labs/m15/plant.py" "$WS"
    session "$(python3 -c 'from datetime import datetime,timedelta,timezone as t; print((datetime.now(t.utc)+timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M:%SZ"))')"
    echo "the audit's session is valid for 12 hours"
    ;;
  login)
    session "$(python3 -c 'from datetime import datetime,timedelta,timezone as t; print((datetime.now(t.utc)+timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M:%SZ"))')"
    echo "the audit's session is valid until $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["Expiration"])' "$WS/aws/session.json")"
    ;;
  expire)
    session "$(date -u +%Y-%m-%dT00:00:00Z)"
    echo "the audit's session ended at $(date -u +%Y-%m-%dT00:00:00Z)"
    ;;
  status)
    floci_up && echo "Floci: running" || echo "Floci: not running"
    echo "session expires: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["Expiration"])' "$WS/aws/session.json")"
    [[ -f "$WS/.m15/planted.json" ]] && echo "account: planted" || echo "account: not planted"
    ;;
  *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
