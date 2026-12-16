#!/usr/bin/env bash
# Copy the evidence captured at alert time into the empty workspace.
set -euo pipefail
cp -R "$(cd "$(dirname "$0")" && pwd)/evidence" ./evidence
