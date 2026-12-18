# 30-day plan: dependency-bump reviewer

## Starts at

L1 Investigate: it comments on dependency pull requests; a person approves and merges.

## Week 1

Run it on ten closed pull requests from last quarter (no new ones); grade the comments with the exam.

## Week 2

Turn it on for new bumps in one repository; Kabir reads every comment and marks it useful or not.

## Week 3

Fix the two most common misses in the skill and run the exam again; drill the kill switch once.

## Week 4

Review the record with the team: comments marked useful, cost per run, misses; decide whether to keep it.

## What would move it up

L2 Propose: after 30 bumps with no wrong "safe" verdict, it may push a branch with the lockfile change for a
patch-level bump; a person still merges.

## What stops it

The `REVIEWER_ENABLED` repository variable set to `false`, by Kabir or Meera.
