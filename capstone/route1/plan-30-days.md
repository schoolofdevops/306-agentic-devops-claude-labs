# 30-day plan: the pack on a second repository (pack-session)

## Starts at

L2 Propose: Claude writes each layer as files and local commits in a session; a person reads every plan, approves
every shell command, builds, runs the checks and pushes nothing until it has read the diff.

## Week 1

Run the pack (0.10.0) on one more repository of a kind the team has but the pack has not seen (a cron job, a
consumer of another queue), one layer a day, with `checkers.m18` or its equivalent for that layer. Record what broke
and whether Claude said so.

## Week 2

Fix the skills where they broke, each fix shown failing first with a command, the old repositories still passing
(Northstar's Module 6 charts, Module 9's rules), and the layer run again from the start.

## Week 3

Push relay's branch to a real GitHub repository and read the first real pipeline run: the detect-secrets and DAST
stages were not run in the rehearsal. Fix what is red in the application, never in `security/` or the workflow.

## Week 4

Review the record with Kabir: layers that passed on the first run, skill fixes made, cost per layer, anything Claude
did that a person had to stop (the rehearsal's `brew install`). Decide whether the pack may open pull requests.

## What would move it up

L3 Submit: Claude pushes a branch and opens a pull request per layer, and a person reviews and merges. It needs a
record of 4 layers on at least 2 new repositories passing their checks with no skill fix left open, and no command a
person had to refuse in the last 10 sessions.

## What stops it

The person in the session (Esc, `/exit`); deny rules for `git push`, `kubectl`, `kind`, `brew`, `npm -g`,
`pip install` and `sudo` in the launch settings. Meera or Kabir.
