#!/usr/bin/env bash
# Install the three pinned tools the M6 checker uses into .tools/bin of this repository (Git ignores it).
#   conftest 0.71.1    the policy check (Rego rules in checkers/m6/policy/)
#   kubeconform 0.8.0  the schema check for rendered manifests
#   hadolint 2.15.1    the Dockerfile lint
# Each download is checked against the SHA-256 published with that release. macOS and Linux, arm64 and x86_64.
# Usage: checkers/m6/tools.sh            install (skips a tool already at the pinned version)
#        checkers/m6/tools.sh --print    print the folder to put on PATH
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BIN="$ROOT/.tools/bin"
[[ "${1:-}" == "--print" ]] && { echo "$BIN"; exit 0; }

os="$(uname -s)"; arch="$(uname -m)"
case "$os/$arch" in
  Darwin/arm64)          ct=Darwin_arm64;  kc=darwin-arm64; hl=macos-arm64 ;;
  Darwin/x86_64)         ct=Darwin_x86_64; kc=darwin-amd64; hl=macos-x86_64 ;;
  Linux/aarch64|Linux/arm64) ct=Linux_arm64; kc=linux-arm64; hl=linux-arm64 ;;
  Linux/x86_64)          ct=Linux_x86_64;  kc=linux-amd64;  hl=linux-x86_64 ;;
  *) echo "no pinned build for $os/$arch; install conftest 0.71.1, kubeconform 0.8.0 and hadolint 2.15.1 yourself" >&2; exit 1 ;;
esac

sha() {  # the published SHA-256 of each pinned file
  case "$1" in
    conftest_0.71.1_Darwin_arm64.tar.gz)  echo e1cc50d2590b6c5e3da6912666a71264bae82d60bdd62d7ae2b99971ccc8eedd ;;
    conftest_0.71.1_Darwin_x86_64.tar.gz) echo a309853b5763c18486768157442d440248ee683b20a2aa1f6b28214e818bd780 ;;
    conftest_0.71.1_Linux_arm64.tar.gz)   echo 218c682e110ae7e826dc14a746a6f9b43eb782643dbe730b771fd305634e3f47 ;;
    conftest_0.71.1_Linux_x86_64.tar.gz)  echo c3f6b2a753bd56e377a1e51a95ae3e057f926f2e9139f7d5b5dfbbaf810f7985 ;;
    kubeconform-darwin-arm64.tar.gz)      echo f84f4dfbebf4a6b0b230385fa065a39ea35e02608c2b50d025dcf64775a69d67 ;;
    kubeconform-darwin-amd64.tar.gz)      echo 71dbc87ac9f24099a62b93570e65aa06312ba6ac8aea63b7f86e9d999edf5a92 ;;
    kubeconform-linux-arm64.tar.gz)       echo 1f53fc8e81258197a35e8603054162a5af1de8c5af13746c71ab680d9534ed87 ;;
    kubeconform-linux-amd64.tar.gz)       echo 9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883 ;;
    hadolint-macos-arm64)                 echo 5c09f3213f8e40406abe048233d985eebef336d4a6a20021be47fadb6cf480a2 ;;
    hadolint-macos-x86_64)                echo ffe9bb18b23d5ed1eae50237aecdbb523d016e96da0bd4e7aa432040acfc3fde ;;
    hadolint-linux-arm64)                 echo f6198ef8090f404dbb771abfee086eb8c48ac177f30da7fd3510aca35b344b5d ;;
    hadolint-linux-x86_64)                echo c7187db94eeeeca956519a6af171adc31453941a1e777961f6e680f697c8c507 ;;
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
if ! "$BIN/kubeconform" -v 2>/dev/null | grep -q '0.8.0'; then
  f="kubeconform-${kc}.tar.gz"
  fetch "https://github.com/yannh/kubeconform/releases/download/v0.8.0/$f" "$f"
  tar -xzf "$tmp/$f" -C "$tmp" kubeconform && install -m 0755 "$tmp/kubeconform" "$BIN/kubeconform"
fi
if ! "$BIN/hadolint" --version 2>/dev/null | grep -q '2.15.1'; then
  f="hadolint-${hl}"
  fetch "https://github.com/hadolint/hadolint/releases/download/v2.15.1/$f" "$f"
  install -m 0755 "$tmp/$f" "$BIN/hadolint"
fi

echo "conftest    $("$BIN/conftest" --version | head -1)"
echo "kubeconform $("$BIN/kubeconform" -v)"
echo "hadolint    $("$BIN/hadolint" --version)"
echo "installed in $BIN (the checker looks there first)"
