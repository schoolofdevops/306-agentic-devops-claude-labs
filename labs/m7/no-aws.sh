#!/usr/bin/env bash
# Run one command with none of your AWS identity: every AWS_ variable removed, the AWS config and credentials files
# replaced by /dev/null, the instance-metadata lookup off, and Floci's test keys in their place.
#   labs/m7/no-aws.sh aws --endpoint-url http://localhost:4566 ec2 describe-vpcs
#   labs/m7/no-aws.sh terraform plan ...
#   labs/m7/no-aws.sh claude --plugin-dir "$LABS/skills"
# This is the boundary of the Floci path: a command started this way holds no credential that a real account
# accepts. A call that misses Floci's endpoint (a service the override does not list, a second provider block) goes
# to AWS with the key "test" and is refused. It is not a network boundary, and it does not hide files: a process
# can still read ~/.aws by path. For that, use a machine or user that has no AWS credentials at all.
set -euo pipefail
[[ $# -gt 0 ]] || { echo "usage: $0 <command> [args...]" >&2; exit 2; }
for v in $(env | sed -n 's/^\(AWS_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1 \
  AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true
exec "$@"
