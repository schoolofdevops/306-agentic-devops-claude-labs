---
name: house-rules
description: Set up or audit a repository so agents work in it safely and cheaply - the CLAUDE.md context file, path-scoped rules in .claude/rules, permissions for daily work in .claude/settings.json, and which model does which work. Use when a repository has no CLAUDE.md, when its CLAUDE.md is stale or long, when an agent keeps making the same mistake in a repository, or when someone asks to make a repo "agent-ready".
---

# House rules for a repository

The goal: an agent that opens this repository knows how to run it, how a change is checked, what it may do, and
the few rules this team will not bend. Everything here is plain text in the repository, reviewed like code.

## 1. Read what is there first

- List every context file that loads: `CLAUDE.md` at the root and in subfolders, `.claude/CLAUDE.md`,
  `.claude/rules/*.md`, and anything they import with `@path`. Run `/memory` in a session to see the loaded list.
- Read `.claude/settings.json`: `permissions.allow`, `permissions.deny`, and every hook. Note hooks that block
  everyday commands (a matcher on a word like "deploy" blocks reading a file of that name too).
- Mark what is stale: commands that no longer exist, ports that changed, services that were renamed. A stale
  context file is worse than none: the agent trusts it.

## 2. Write CLAUDE.md (under 200 lines)

Only what an agent cannot find out quickly and must not get wrong. In this order:

1. **What this is**, in two sentences, and how to treat it ("a production system you are on call for").
2. **Run it and look at it**: the start command, the read-only commands, where the code for each part lives.
3. **How a change is checked**: the exact commands (deploy, tests, outcome checker) and who runs each one.
4. **Authority**: the level the agent works at (L0 Explain to L4 Operate), what it must never run, and the hooks
   it will meet.
5. **House rules, short**, pointing to `.claude/rules/` for the detail.
6. **Which model for which work**: the top model for planning, root cause and review; a Sonnet subagent for an
   agreed change; a Haiku subagent for search, listing and log scanning. Name the subagents.

Leave out what the code already says, long how-tos (link them), and anything personal (that goes in
`~/.claude/CLAUDE.md`).

## 3. Write rules in `.claude/rules/`

- One topic per file. A rule that applies to some files only gets `paths:` frontmatter, so it loads only when
  the agent works on those files:

  ```markdown
  ---
  paths:
    - "app/**/health*.py"
    - "platform/helm/**"
  ---
  # Health and readiness checks
  ...
  ```

- Every repository gets an **evidence rule** (no `paths:`, so it always loads): quote the failing evidence before a
  fix, show it passing after, never call a check you changed proof, end with what was not checked.
- Every check the team relies on gets a **never-weaken rule**: name the ways a check is usually weakened (drop a
  dependency, accept more status codes, catch the error and report success, raise a timeout, point it at an
  endpoint that checks less) and say "stop and ask a person" instead.
- Write rules as instructions an agent can follow and a reviewer can verify, not as values.

## 4. Permissions for daily work

- `allow` the read-only commands the team runs every day and the project's own check commands.
- `deny` what must never run from an agent here: destructive deletes, `terraform destroy`, pushes to the main
  branch, cluster-wide deletes. A deny rule wins over an allow rule.
- Never allow a whole tool with a wildcard (`Bash(*)`). Prefer a mode (plan, acceptEdits) to a broad allow.
- A headless `claude -p` run in a folder nobody has trusted ignores the project's allow list; scripts pass their
  tools with `--allowedTools`.

## 5. Check that it loads, then test it on a real task

- Run the repository's checker for context files if it has one (in Northstar: `python3 -m checkers.m2.check context`).
- Start a session, run `/memory`, and confirm the files you expect are listed.
- Run one real task that used to go wrong, with the rules in place, and compare the result and its cost with a run
  without them. Keep the rule only if it changed the outcome.
