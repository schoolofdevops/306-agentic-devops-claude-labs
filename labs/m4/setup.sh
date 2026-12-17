#!/usr/bin/env bash
# labs/m4/setup.sh - start state, reset and skip-forward for Module 4 (the on-call-triage skill).
#
#   labs/m4/setup.sh            check the tools, validate the skills pack, list the evidence
#   labs/m4/setup.sh --reset    put skills/on-call-triage, skills/evals and skills/.claude-plugin back to
#                               the start state; eval cases you added are removed
#   labs/m4/setup.sh --answer   skip-forward: take the reference skill and eval cases from solution/m4,
#                               and plugin.json as on main
#
# Both first copy what they replace to labs/m4/saved/<time>/ (git-ignored). Your eval results in
# skills/evals/results/ are kept, but they belong to the skill you had: run the full suite again before
# the outcome checker (it fails on results older than the skill). It starts no container and no Claude run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

ref() { # the remote branch if it has Module 4 already, else the local one
  if git cat-file -e "origin/$1:skills/on-call-triage/SKILL.md" 2>/dev/null; then echo "origin/$1"; else echo "$1"; fi
}

save() { # copy what --reset and --answer replace, so no work is lost
  local to="labs/m4/saved/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$to/skills/evals"
  cp -R skills/on-call-triage skills/.claude-plugin "$to/skills/" 2>/dev/null || true
  for d in skills/evals/*/; do
    case "$d" in skills/evals/results/) continue ;; esac
    cp -R "${d%/}" "$to/skills/evals/"
  done
  echo "saved your skills/on-call-triage, skills/evals cases and skills/.claude-plugin to $to"
}
stale() {
  echo "your eval results in skills/evals/results/ are kept but are now stale: run the full suite (Step 4) before the checker"
}

case "${1:-}" in
  --reset)
    save
    R="$(ref main)"
    rm -rf skills/on-call-triage
    git checkout "$R" -- skills/on-call-triage skills/evals skills/.claude-plugin
    for d in skills/evals/*/; do
      case "$d" in skills/evals/results/) continue ;; esac
      git cat-file -e "$R:${d%/}/prompt.md" 2>/dev/null || git cat-file -e "$R:${d%/}/case.yaml" 2>/dev/null || rm -rf "$d"
    done
    git reset -q -- skills
    echo "skills/on-call-triage, skills/evals and skills/.claude-plugin as on $R (first draft, 3 planted faults, 3 example cases)"
    stale
    exit 0 ;;
  --answer)
    save
    R="$(ref solution/m4)"; M="$(ref main)"
    rm -rf skills/on-call-triage
    git checkout "$R" -- skills/on-call-triage skills/evals
    git checkout "$M" -- skills/.claude-plugin   # the pack as on main: later modules' skills stay listed
    git reset -q -- skills
    echo "reference skill and eval suite from $R, plugin.json as on $M (unstaged; git diff shows them)"
    stale
    exit 0 ;;
  "") ;;
  *) echo "usage: labs/m4/setup.sh [--reset|--answer]" >&2; exit 2 ;;
esac

fail=0
need() { command -v "$1" >/dev/null || { echo "missing: $1 ($2)"; fail=1; }; }
need claude "Claude Code, Module 1"
need python3 "Python 3.13"
need git "git 2.31 or later"
[ "$fail" = 0 ] || exit 1

cv="$(claude --version | awk '{print $1}')"
gv="$(git --version | awk '{print $3}')"
older() { [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -1)" != "$2" ]; }
older "$cv" 2.1.269 && { echo "Claude Code $cv: claude plugin eval needs 2.1.269 or later (claude update)"; fail=1; }
older "$gv" 2.31 && { echo "git $gv: claude plugin eval needs git 2.31 or later"; fail=1; }
echo "Claude Code $cv, git $gv, $(python3 --version)"

if claude plugin validate ./skills >/tmp/m4-validate.$$ 2>&1; then
  echo "skills pack: $(grep -c 'skills: northstar-ops:' /tmp/m4-validate.$$) skills, manifest valid"
  grep 'skills: northstar-ops:' /tmp/m4-validate.$$ | sed 's/^ *❯ /  /'
else
  cat /tmp/m4-validate.$$; fail=1
fi
rm -f /tmp/m4-validate.$$

echo "planted faults (evidence captured at alert time):"
for d in skills/evals/fault-*/evidence; do
  printf '  %-24s %s files\n' "$(basename "$(dirname "$d")")" "$(ls "$d" | wc -l | tr -d ' ')"
done
echo "eval cases: $(ls -d skills/evals/*/ | grep -vc results/)"
[ "$fail" = 0 ] && echo "next: labs/m4/same-alert.sh --runs 3" || exit 1
