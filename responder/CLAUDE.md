# Alert responder

A web service (Python 3.11+, standard library server) that runs an agent through the Claude Agent SDK when
Alertmanager posts an alert. `responder.py` is the service; `agent.py` holds the agents (stub, hang, obey, sdk).

- Tests: `.venv/bin/python -m pytest -q`. They call no model. Write a failing test before you change behaviour.
- The agent never pushes or merges. The service pushes only `responder/` branches; a person merges.
- Keep the fields of the incident records (`state/incidents/INC-n.json`): the outcome checker reads them.
