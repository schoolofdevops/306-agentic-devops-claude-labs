#!/usr/bin/env bash
# capstone.sh - Module 18, the capstone.
#
#   labs/m18/capstone.sh init [DIR]   make the capstone workspace DIR (default ~/m18):
#       relay/    a fresh Git repository of the second application (capstone/app in the labs), tagged capstone-start
#       pack/     the skills pack as the course left it (this checkout's skills/, with the reference answers of the
#                 skills you built in Modules 8, 9 and 11 from solution/m16), as a Git repository so your fixes show
#                 as a diff; load it with claude --plugin-dir DIR/pack
#       route2/   the one-page agent template, the 30-day plan, the demo outline and Module 17's contract template
#     It changes nothing outside DIR and refuses to run if DIR exists and is not empty.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
LABS="$(cd "$HERE/../.." && pwd)"
die() { echo "capstone.sh: $*" >&2; exit 1; }

init() {
  local dir="${1:-$HOME/m18}"
  [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ] && die "$dir exists and is not empty"
  mkdir -p "$dir/relay" "$dir/pack" "$dir/route2"
  # the application, as a new repository with no history from the labs
  git -C "$LABS" archive HEAD capstone/app | tar -x -C "$dir/relay" --strip-components=2
  printf '.m18/\n' >> "$dir/relay/.gitignore"
  ( cd "$dir/relay" && git init -q -b main && git add -A && git -c user.name=capstone -c user.email=capstone@example.invalid commit -q -m "relay 0.1.0" && git tag capstone-start )
  # the pack: this checkout's skills, with the reference answers of the learner-built skills
  cp -R "$LABS/skills/." "$dir/pack/"
  local ref=""
  for r in origin/solution/m16 solution/m16; do git -C "$LABS" rev-parse -q --verify "$r" >/dev/null && { ref="$r"; break; }; done
  if [ -n "$ref" ]; then
    for s in pipeline-builder observability-setup incident-investigator; do
      rm -rf "$dir/pack/$s"
      # read file by file: the solution branches mark skills/ export-ignore, so git archive leaves it out
      git -C "$LABS" ls-tree -r --name-only "$ref" "skills/$s" | while read -r f; do
        mkdir -p "$dir/pack/$(dirname "${f#skills/}")"
        git -C "$LABS" show "$ref:$f" > "$dir/pack/${f#skills/}"
      done
      [ -f "$dir/pack/$s/SKILL.md" ] || die "could not read skills/$s from $ref"
    done
  else
    echo "note: no solution/m16 branch here; pack/ holds this checkout's skills as they are" >&2
  fi
  local ver; ver="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$dir/pack/.claude-plugin/plugin.json")"
  ( cd "$dir/pack" && git init -q -b main && git add -A && git -c user.name=capstone -c user.email=capstone@example.invalid commit -q -m "northstar-ops $ver as the course left it" )
  cp "$HERE"/templates/*.md "$dir/route2/"
  [ -f "$LABS/labs/m17/workspace/contracts/TEMPLATE.toml" ] && cp "$LABS/labs/m17/workspace/contracts/TEMPLATE.toml" "$dir/route2/TEMPLATE.toml"
  echo "workspace ready: ${dir/#$HOME/\~}"
  echo "  relay/   $(cd "$dir/relay" && git log --oneline -1) (tag capstone-start); $(find "$dir/relay/src" -name '*.ts' | wc -l | tr -d ' ') source files, $(find "$dir/relay/test" -name '*.ts' | wc -l | tr -d ' ') test files"
  echo "  pack/    northstar-ops $ver, $(ls "$dir"/pack/*/SKILL.md | wc -l | tr -d ' ') skills${ref:+ (learner-built skills from $ref)}"
  echo "  route2/  $(cd "$dir/route2" && ls | tr '\n' ' ')"
}

case "${1:-}" in
  init) shift; init "$@" ;;
  *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
