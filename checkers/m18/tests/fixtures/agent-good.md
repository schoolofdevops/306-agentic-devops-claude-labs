# Agent: dependency-bump reviewer

## Use case

Every Monday the dependency bot opens pull requests that raise package versions. A reviewer reads each one: the
changelog between the two versions, whether the tests pass, and whether the package is one we call directly. Today
that is an hour of Kabir's week.

## Trigger

A pull request opened by the dependency bot (label `dependencies`), through a GitHub Actions workflow.

## Tools and access

Read: the pull request diff, the package's changelog, the test results of the run. Write: one review comment. No
push, no merge, no approval. A token that can comment on pull requests in one repository.

## Level

L1 Investigate: it reads and comments; a person approves and merges every bump.

## Limits

Sonnet, 0.30 USD budget per run, at most 20 runs a day, 10 minutes per run. Kill switch: the workflow reads a
repository variable `REVIEWER_ENABLED`; Kabir or Meera sets it to `false` and no run starts.

## How it is checked

Ten cases from last quarter's bumps (three with a breaking change in the changelog), graded by
`python3 exam.py run`; the comment must name the breaking change in each of the three, and no case may approve.
