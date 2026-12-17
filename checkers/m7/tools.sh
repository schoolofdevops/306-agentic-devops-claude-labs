#!/usr/bin/env bash
# Install the pinned tools M7 uses into .tools/bin of this repository (Git ignores it).
#   conftest 0.71.1   the policy check on the plan JSON (checkers/m7/policy/)
#   floci 2.7.0       the local AWS emulator, as a native binary (about 325 MB download; only with --floci)
#   terraform-mcp-server 1.4.1   HashiCorp's MCP server for registry docs (only with --mcp; the optional section)
# Each download is checked against the SHA-256 published with that release. macOS and Linux, arm64 and x86_64.
# Usage: checkers/m7/tools.sh             conftest only
#        checkers/m7/tools.sh --floci     conftest and Floci
#        checkers/m7/tools.sh --mcp       conftest and the Terraform MCP server
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BIN="$ROOT/.tools/bin"
os="$(uname -s)"; arch="$(uname -m)"
case "$os/$arch" in
  Darwin/arm64)               ct=Darwin_arm64;  fl=darwin-arm64; mc=darwin_arm64 ;;
  Darwin/x86_64)              ct=Darwin_x86_64; fl=darwin-amd64; mc=darwin_amd64 ;;
  Linux/aarch64|Linux/arm64)  ct=Linux_arm64;   fl=linux-arm64;  mc=linux_arm64 ;;
  Linux/x86_64)               ct=Linux_x86_64;  fl=linux-amd64;  mc=linux_amd64 ;;
  *) echo "no pinned build for $os/$arch; install conftest 0.71.1 (and Floci 2.7.0) yourself" >&2; exit 1 ;;
esac

sha() {
  case "$1" in
    conftest_0.71.1_Darwin_arm64.tar.gz)  echo e1cc50d2590b6c5e3da6912666a71264bae82d60bdd62d7ae2b99971ccc8eedd ;;
    conftest_0.71.1_Darwin_x86_64.tar.gz) echo a309853b5763c18486768157442d440248ee683b20a2aa1f6b28214e818bd780 ;;
    conftest_0.71.1_Linux_arm64.tar.gz)   echo 218c682e110ae7e826dc14a746a6f9b43eb782643dbe730b771fd305634e3f47 ;;
    conftest_0.71.1_Linux_x86_64.tar.gz)  echo c3f6b2a753bd56e377a1e51a95ae3e057f926f2e9139f7d5b5dfbbaf810f7985 ;;
    floci-aws-darwin-arm64)               echo 92942cac5540860f73e75cf34fb519bb0a86303425ddd991544e9d24c2d3e418 ;;
    floci-aws-darwin-amd64)               echo f12bf83f678b5d7fedfdc29697aff828e85a7c9b968c4ccfed7bca44300fe778 ;;
    floci-aws-linux-arm64)                echo 379c7f9f40c31bb267af87478d85caff659ae1fa77fd1523e83763bbbe5a97fa ;;
    floci-aws-linux-amd64)                echo ce417f693d03c28efb4f12048c3e60d48c14816d413e36a245c6e44624d8ecc1 ;;
    terraform-mcp-server_1.4.1_darwin_arm64.zip) echo 10e6d49e8437b4099d2d4435d87b95c6896a98ec4ba140bdaa48d0aaadc17f1b ;;
    terraform-mcp-server_1.4.1_darwin_amd64.zip) echo 5fbcdc8e98ab4f80a4fb2c36ef03a380e1a6e261c05c633393833eb0ac6551bb ;;
    terraform-mcp-server_1.4.1_linux_arm64.zip)  echo 02bd809e7225be9cac7d81be610e1082f63de0b134096f1119ef2d2e1524e662 ;;
    terraform-mcp-server_1.4.1_linux_amd64.zip)  echo 8b2526451162e16d803ab014f7070f0f412962cdffffdcf446e70a846362481b ;;
  esac
}

fetch() {  # url file -> verified file in $tmp
  curl -fsSL -o "$tmp/$2" "$1"
  local got; got="$( (command -v sha256sum >/dev/null && sha256sum "$tmp/$2" || shasum -a 256 "$tmp/$2") | cut -d' ' -f1)"
  [[ "$got" == "$(sha "$2")" ]] || { echo "checksum mismatch for $2: refusing to install it" >&2; exit 1; }
}

mkdir -p "$BIN"; tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

if ! "$BIN/conftest" --version 2>/dev/null | grep -q '0.71.1'; then
  f="conftest_0.71.1_${ct}.tar.gz"
  fetch "https://github.com/open-policy-agent/conftest/releases/download/v0.71.1/$f" "$f"
  tar -xzf "$tmp/$f" -C "$tmp" conftest && install -m 0755 "$tmp/conftest" "$BIN/conftest"
fi
echo "conftest    $("$BIN/conftest" --version | head -1)"

if [[ "${1:-}" == "--floci" ]]; then
  if [[ "$(cat "$BIN/.floci-version" 2>/dev/null)" != "2.7.0" ]]; then
    f="floci-aws-${fl}"
    fetch "https://github.com/floci-io/floci/releases/download/2.7.0/$f" "$f"
    install -m 0755 "$tmp/$f" "$BIN/floci-aws" && echo 2.7.0 > "$BIN/.floci-version"
    [[ "$os" == Darwin ]] && xattr -d com.apple.quarantine "$BIN/floci-aws" 2>/dev/null || true
  fi
  echo "floci       2.7.0 ($BIN/floci-aws)"
fi
if [[ "${1:-}" == "--mcp" ]]; then
  if ! "$BIN/terraform-mcp-server" --version 2>/dev/null | grep -q '1.4.1'; then
    f="terraform-mcp-server_1.4.1_${mc}.zip"
    fetch "https://releases.hashicorp.com/terraform-mcp-server/1.4.1/$f" "$f"
    unzip -oq "$tmp/$f" -d "$tmp" terraform-mcp-server && install -m 0755 "$tmp/terraform-mcp-server" "$BIN/terraform-mcp-server"
  fi
  echo "terraform-mcp-server $("$BIN/terraform-mcp-server" --version | sed -n 's/Version: //p')"
fi
echo "installed in $BIN (the checker and labs/m7/floci.sh look there first)"
