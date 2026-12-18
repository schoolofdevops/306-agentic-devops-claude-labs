#!/bin/sh
# Stands in for the audit's session broker (at work: an SSO login or an assumed role). It hands the AWS CLI the
# session that `audit.sh login` wrote, with its expiry time. When the session has expired, the CLI refuses to use it.
cat "$(dirname "$0")/session.json"
