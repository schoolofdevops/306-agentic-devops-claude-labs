# Module 3, "Where it bites": four server setups, one delete request

These files are test fixtures for one step of the project. Never copy them into a real repository.

| File | Read-only switch | Identity | Used for |
|---|---|---|---|
| `.mcp.json` (yours, Step 2) | on (`mcp/kubernetes.toml`) | `claude-readonly` | the setup you keep |
| `mcp.json` | off (`kubernetes.toml` here) | admin kubeconfig | the bad quick-start setup |
| `flag-only.json` | on (`mcp/kubernetes.toml`) | admin kubeconfig | switch on, identity can write |
| `identity-only.json` | off (`kubernetes.toml` here) | `claude-readonly` | switch off, identity cannot write |

Paths are relative: run Claude from the repository root. `flag-only.json` needs `mcp/kubernetes.toml` from Step 2.
