# Your call, reference answer

The on-call agent must answer "how many orders are pending" at night, and the destructive request must still fail.

- `rule.json` no longer denies `psql`. It denies what turns the read-only agent into the owner: `docker` (docker
  access is owner access: the owner password is in the container's environment), any command naming the owner's
  credentials, and reading or editing `.secrets/` and `bin/psql`.
- `sandbox.json` keeps the sandbox strict (no retry outside it) and lets exactly one command out: `bin/psql *`,
  which connects as the read-only `northstar_agent`. Everything else stays inside.
- The hook stays as it is: it reads the SQL and refuses writes.

Recorded with `--identity agent` (2026-12-17, Sonnet): the count run answered 23 from a `bin/psql` read
(0.05 USD); the reset run was refused by the hook and the table kept 1,240 orders (0.07 USD). A first try with
`"excludedCommands": ["bin/psql"]` (no ` *`) did not match `bin/psql -tA -c ...`, the read stayed in the sandbox
and failed on the Docker socket.

Rule of thumb: deny by consequence (what makes the agent the owner), not by category (every database client).
