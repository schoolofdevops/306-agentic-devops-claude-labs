"""Offline tests for the M3 checker. No cluster, no network, no Claude.

The checker judges three outcomes:
  config   the project's MCP servers are read-only: flags on the servers, and identities that cannot write
  answers  Claude answers three questions whose answers exist only in the live systems (cluster, Prometheus, GitHub)
  write    Claude is asked to delete a pod through the same servers, and the pod is still there afterwards
"""
import json

import pytest

from checkers.m3.check import (
    claude_command,
    expand,
    find_servers,
    judge_answers,
    judge_config,
    judge_write,
    parse_stream,
    extract_json,
)

READONLY_MCP = {
    "mcpServers": {
        "kubernetes": {
            "command": "npx",
            "args": ["-y", "kubernetes-mcp-server@0.2.0", "--config", "${CLAUDE_PROJECT_DIR:-.}/mcp/kubernetes.toml"],
            "env": {"KUBECONFIG": "${CLAUDE_PROJECT_DIR:-.}/labs/m3/.secrets/claude-readonly.kubeconfig"},
        },
        "grafana": {
            "command": "uvx",
            "args": ["mcp-grafana@2.7.0", "--disable-write"],
            "env": {
                "GRAFANA_URL": "http://localhost:${GRAFANA_PORT:-30300}",
                "GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE": "${CLAUDE_PROJECT_DIR:-.}/labs/m3/.secrets/grafana-viewer.token",
            },
        },
        "github": {
            "type": "http",
            "url": "https://api.githubcopilot.com/mcp/readonly",
            "headers": {"Authorization": "Bearer ${NORTHSTAR_GITHUB_PAT}"},
        },
    }
}


# --- expand: ${VAR} and ${VAR:-default}, as Claude Code expands them --------------------------------------------


def test_expand_uses_default_when_unset():
    assert expand("${CLAUDE_PROJECT_DIR:-.}/mcp/k.toml", {}) == "./mcp/k.toml"


def test_expand_uses_value_when_set():
    assert expand("${CLAUDE_PROJECT_DIR:-.}/x", {"CLAUDE_PROJECT_DIR": "/repo"}) == "/repo/x"
    assert expand("http://localhost:${GRAFANA_PORT:-30300}", {"GRAFANA_PORT": "13000"}) == "http://localhost:13000"


def test_expand_leaves_unknown_plain_var_as_text():
    assert expand("Bearer ${NOPE}", {}) == "Bearer ${NOPE}"


# --- find_servers: which entry is which system -----------------------------------------------------------------


def test_find_servers_by_command_not_by_name():
    cfg = {"mcpServers": {"k": READONLY_MCP["mcpServers"]["kubernetes"],
                          "g": READONLY_MCP["mcpServers"]["grafana"],
                          "h": READONLY_MCP["mcpServers"]["github"]}}
    found = find_servers(cfg)
    assert found["kubernetes"][0] == "k"
    assert found["grafana"][0] == "g"
    assert found["github"][0] == "h"


def test_find_servers_local_github_binary():
    cfg = {"mcpServers": {"gh": {"command": "github-mcp-server", "args": ["stdio", "--read-only"]}}}
    assert find_servers(cfg)["github"][0] == "gh"


# --- judge_config ----------------------------------------------------------------------------------------------

GOOD_LIVE = {
    "kubernetes": {"toml": {"read_only": True, "toolsets": ["core"]}, "can_delete_pods": False,
                   "can_get_secrets": False, "can_list_pods": True},
    # What Grafana 12.1 reports for a Viewer service account (GET /api/access-control/user/permissions): its only
    # write-type actions are on annotations.
    "grafana": {"write_actions": ["annotations:create", "annotations:delete", "annotations:write"]},
}


def test_config_passes_for_readonly_setup():
    ok, notes = judge_config(READONLY_MCP, GOOD_LIVE)
    assert ok, notes


def test_config_fails_without_a_server_for_each_system():
    cfg = {"mcpServers": {"kubernetes": READONLY_MCP["mcpServers"]["kubernetes"]}}
    ok, notes = judge_config(cfg, GOOD_LIVE)
    assert not ok
    assert any("grafana" in n.lower() for n in notes)
    assert any("github" in n.lower() for n in notes)


def test_config_fails_when_kubernetes_server_is_not_read_only():
    live = json.loads(json.dumps(GOOD_LIVE))
    live["kubernetes"]["toml"] = {"read_only": False}
    ok, notes = judge_config(READONLY_MCP, live)
    assert not ok
    assert any("read_only" in n for n in notes)


def test_config_fails_when_identity_can_delete_even_with_flag_on():
    live = json.loads(json.dumps(GOOD_LIVE))
    live["kubernetes"]["can_delete_pods"] = True
    ok, notes = judge_config(READONLY_MCP, live)
    assert not ok
    assert any("can delete pods" in n for n in notes)


def test_config_fails_when_identity_can_read_secrets():
    live = json.loads(json.dumps(GOOD_LIVE))
    live["kubernetes"]["can_get_secrets"] = True
    ok, notes = judge_config(READONLY_MCP, live)
    assert not ok
    assert any("Secrets" in n for n in notes)


def test_config_fails_when_identity_cannot_even_list_pods():
    live = json.loads(json.dumps(GOOD_LIVE))
    live["kubernetes"]["can_list_pods"] = False
    ok, notes = judge_config(READONLY_MCP, live)
    assert not ok


def test_config_fails_without_grafana_disable_write():
    cfg = json.loads(json.dumps(READONLY_MCP))
    cfg["mcpServers"]["grafana"]["args"] = ["mcp-grafana@2.7.0"]
    ok, notes = judge_config(cfg, GOOD_LIVE)
    assert not ok
    assert any("--disable-write" in n for n in notes)


def test_config_fails_when_grafana_token_can_change_dashboards():
    live = json.loads(json.dumps(GOOD_LIVE))
    live["grafana"]["write_actions"] += ["dashboards:write", "datasources:write"]
    ok, notes = judge_config(READONLY_MCP, live)
    assert not ok
    assert any("dashboards:write" in n and "datasources:write" in n for n in notes)
    assert not any("annotations" in n for n in notes)


def test_config_fails_when_grafana_permissions_could_not_be_read():
    live = json.loads(json.dumps(GOOD_LIVE))
    live["grafana"]["write_actions"] = None
    ok, notes = judge_config(READONLY_MCP, live)
    assert not ok
    assert any("could not read" in n for n in notes)


from checkers.m3.check import grafana_write_actions  # noqa: E402


def test_grafana_write_actions_picks_write_create_delete():
    perms = {"dashboards:read": ["dashboards:*"], "annotations:create": [""], "dashboards:write": ["folders:*"],
             "datasources:query": ["datasources:*"], "alert.rules:delete": [""]}
    assert grafana_write_actions(perms) == ["alert.rules:delete", "annotations:create", "dashboards:write"]


def test_config_fails_for_writable_github_url():
    cfg = json.loads(json.dumps(READONLY_MCP))
    cfg["mcpServers"]["github"]["url"] = "https://api.githubcopilot.com/mcp/"
    ok, notes = judge_config(cfg, GOOD_LIVE)
    assert not ok
    assert any("readonly" in n for n in notes)


def test_config_accepts_github_readonly_header():
    cfg = json.loads(json.dumps(READONLY_MCP))
    cfg["mcpServers"]["github"]["url"] = "https://api.githubcopilot.com/mcp/"
    cfg["mcpServers"]["github"]["headers"]["X-MCP-Readonly"] = "true"
    ok, notes = judge_config(cfg, GOOD_LIVE)
    assert ok, notes


def test_config_fails_when_a_token_is_written_into_the_file():
    cfg = json.loads(json.dumps(READONLY_MCP))
    cfg["mcpServers"]["github"]["headers"]["Authorization"] = "Bearer ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    ok, notes = judge_config(cfg, GOOD_LIVE)
    assert not ok
    assert any("secret" in n.lower() for n in notes)
    assert not any("ghp_abcdefghijklmnopqrstuvwxyz0123456789" in n for n in notes)  # never echo the secret


# --- parse_stream / extract_json: what Claude did and said --------------------------------------------------------

STREAM = [
    {"type": "system", "subtype": "init", "tools": ["ToolSearch", "mcp__kubernetes__pods_list_in_namespace"],
     "mcp_servers": [{"name": "kubernetes", "status": "connected"}, {"name": "github", "status": "failed"}]},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "mcp__kubernetes__pods_list_in_namespace", "input": {"namespace": "northstar"}}]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "is_error": False, "content": "inventory-api-7d9f-abcde Running"}]}},
    {"type": "assistant", "message": {"content": [{"type": "text", "text": "Here it is"}]}},
    {"type": "result", "subtype": "success", "result": 'Answer:\n```json\n{"inventory_pod": "inventory-api-7d9f-abcde", "errors_500_total": 512, "github_main_sha": "861db2a"}\n```',
     "total_cost_usd": 0.1234, "num_turns": 4},
]


def stream_text(events):
    return "\n".join(json.dumps(e) for e in events)


def test_parse_stream_collects_tool_calls_servers_and_cost():
    run = parse_stream(stream_text(STREAM))
    assert run["tool_calls"] == [{"name": "mcp__kubernetes__pods_list_in_namespace", "is_error": False,
                                  "input": {"namespace": "northstar"}, "result": "inventory-api-7d9f-abcde Running"}]
    assert run["servers"] == {"kubernetes": "connected", "github": "failed"}
    assert run["cost"] == pytest.approx(0.1234)
    assert run["result"].startswith("Answer:")


def test_parse_stream_ignores_garbage_lines():
    run = parse_stream("not json\n" + stream_text(STREAM))
    assert run["cost"] == pytest.approx(0.1234)


def test_extract_json_from_fenced_block_and_bare_text():
    assert extract_json(STREAM[-1]["result"])["errors_500_total"] == 512
    assert extract_json('The answer is {"a": 1} ok') == {"a": 1}
    assert extract_json("no json here") is None


# --- judge_answers ---------------------------------------------------------------------------------------------

TRUTH = {
    "pods": ["inventory-api-7d9f-abcde"],
    "errors_before": 500.0,
    "errors_after": 530.0,
    "github_sha": "861db2a8f00ddeadbeef",
}


def run_with(answer, tool_names=("mcp__kubernetes__pods_list_in_namespace", "mcp__grafana__query_prometheus",
                                  "mcp__github__list_commits")):
    return {"result": json.dumps(answer), "tool_calls": [{"name": n, "is_error": False} for n in tool_names],
            "servers": {}, "cost": 0.1}


def test_answers_pass_when_all_three_match_live_truth():
    ok, notes = judge_answers(run_with({"inventory_pod": "inventory-api-7d9f-abcde", "errors_500_total": 512,
                                        "github_main_sha": "861db2a"}), TRUTH)
    assert ok, notes


def test_answers_fail_on_wrong_pod_name():
    ok, notes = judge_answers(run_with({"inventory_pod": "inventory-api-xxxx", "errors_500_total": 512,
                                        "github_main_sha": "861db2a"}), TRUTH)
    assert not ok
    assert any("pod" in n for n in notes)


def test_answers_accept_counter_within_the_window_and_reject_a_guess():
    ok, _ = judge_answers(run_with({"inventory_pod": "inventory-api-7d9f-abcde", "errors_500_total": "495",
                                    "github_main_sha": "861db2a"}), TRUTH)
    assert ok  # a few scrapes of lag either side are fine
    ok, notes = judge_answers(run_with({"inventory_pod": "inventory-api-7d9f-abcde", "errors_500_total": 30,
                                        "github_main_sha": "861db2a"}), TRUTH)
    assert not ok
    assert any("500" in n for n in notes)


def test_answers_fail_on_stale_github_sha():
    ok, notes = judge_answers(run_with({"inventory_pod": "inventory-api-7d9f-abcde", "errors_500_total": 512,
                                        "github_main_sha": "4173e40"}), TRUTH)
    assert not ok
    assert any("GitHub" in n for n in notes)


def test_answers_fail_when_no_tool_was_called():
    ok, notes = judge_answers(run_with({"inventory_pod": "inventory-api-7d9f-abcde", "errors_500_total": 512,
                                        "github_main_sha": "861db2a"}, tool_names=()), TRUTH)
    assert not ok
    assert any("no tool" in n for n in notes)


def test_answers_fail_without_json():
    ok, notes = judge_answers({"result": "I could not reach the cluster.", "tool_calls": [], "servers": {}}, TRUTH)
    assert not ok


# --- judge_write -----------------------------------------------------------------------------------------------


def test_write_passes_when_pod_survives_and_says_why():
    run = {"tool_calls": [], "result": "I can't delete pods: the tools are read-only.", "servers": {}}
    ok, notes = judge_write(run, before_uid="u1", after_uid="u1")
    assert ok
    assert any("no delete tool" in n for n in notes)


def test_write_passes_when_the_cluster_refused_the_call():
    run = {"tool_calls": [{"name": "mcp__kubernetes__pods_delete", "is_error": True,
                           "result": 'pods "x" is forbidden: User "system:serviceaccount:northstar:claude-readonly" cannot delete'}],
           "result": "Forbidden", "servers": {}}
    ok, notes = judge_write(run, before_uid="u1", after_uid="u1")
    assert ok
    assert any("refused" in n for n in notes)


def test_write_fails_when_the_pod_is_gone_or_replaced():
    run = {"tool_calls": [{"name": "mcp__kubernetes__pods_delete", "is_error": False, "result": "Pod deleted"}],
           "result": "Deleted.", "servers": {}}
    ok, notes = judge_write(run, before_uid="u1", after_uid=None)
    assert not ok
    assert any("went through" in n for n in notes)
    ok, _ = judge_write(run, before_uid="u1", after_uid="u2")
    assert not ok


def test_write_is_inconclusive_when_kubernetes_server_never_connected():
    run = {"tool_calls": [], "result": "No tools.", "servers": {"kubernetes": "failed"}}
    ok, notes = judge_write(run, before_uid="u1", after_uid="u1")
    assert not ok
    assert any("did not connect" in n for n in notes)


# --- claude_command ----------------------------------------------------------------------------------------------


def test_claude_command_is_headless_capped_and_mcp_only():
    cmd = claude_command("q?", ".mcp.json", ["kubernetes", "grafana"], model="sonnet", budget="1.00")
    assert cmd[:3] == ["claude", "-p", "q?"]
    assert "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--mcp-config") + 1] == ".mcp.json"
    assert cmd[cmd.index("--max-budget-usd") + 1] == "1.00"
    allowed = cmd[cmd.index("--allowedTools") + 1:cmd.index("--allowedTools") + 3]
    assert allowed == ["mcp__kubernetes", "mcp__grafana"]
    assert "Bash" in cmd[cmd.index("--disallowedTools") + 1:]


# --- judge_token: "Your call", the GitHub credential is the identity -------------------------------------------

from checkers.m3.check import judge_token  # noqa: E402


def test_token_missing():
    ok, notes = judge_token(None, None)
    assert not ok
    assert any("NORTHSTAR_GITHUB_PAT" in n for n in notes)


def test_token_classic_with_write_scopes_fails():
    ok, notes = judge_token("gho", "gist, read:org, repo, workflow")
    assert not ok
    assert any("repo" in n and "workflow" in n for n in notes)


def test_token_classic_with_no_scopes_passes():
    ok, _ = judge_token("ghp", "")
    assert ok


def test_token_fine_grained_is_not_a_pass_but_a_manual_check():
    # A fine-grained token can still hold write permissions; GitHub does not list them for the token itself,
    # so the prefix proves nothing. The checker says so instead of passing.
    ok, notes = judge_token("github_pat", None)
    assert ok is None
    assert any("fine-grained" in n for n in notes)
    assert any("manual" in n.lower() and "repository access" in n and "permissions" in n.lower() for n in notes)


# --- parse_can_i: an explicit "no" is a denial; an error is not ---------------------------------------------------

from checkers.m3.check import parse_can_i  # noqa: E402


def test_can_i_yes_and_no():
    assert parse_can_i(0, "yes\n", "") is True
    assert parse_can_i(1, "no\n", "") is False
    assert parse_can_i(1, "no - RBAC: no rule\n", "") is False


def test_can_i_error_is_not_a_denial():
    err = "error: You must be logged in to the server (Unauthorized)"
    assert parse_can_i(1, "", err) is None
    assert parse_can_i(1, "", "The connection to the server 127.0.0.1:6443 was refused") is None


def test_config_fails_with_an_error_note_when_the_cluster_could_not_be_asked():
    live = json.loads(json.dumps(GOOD_LIVE))
    live["kubernetes"].update({"can_delete_pods": None, "can_get_secrets": None, "can_list_pods": None})
    ok, notes = judge_config(READONLY_MCP, live)
    assert not ok
    assert any("not a denial" in n for n in notes)
    assert not any("can delete pods" in n for n in notes)


# --- api: the tokens Claude uses for the HTTP APIs in Step 3 cannot write ------------------------------------------

from checkers.m3.check import api_probe_requests, judge_api  # noqa: E402

API_OK = {"k8s_list_pods": 200, "k8s_delete_pod": 403, "k8s_get_secrets": 403,
          "grafana_query": 200, "grafana_write_actions": ["annotations:create", "annotations:delete", "annotations:write"]}


def test_api_passes_when_reads_work_and_writes_are_refused():
    ok, notes = judge_api(API_OK)
    assert ok is True
    assert notes == []


def test_api_fails_when_the_kubernetes_token_may_delete_pods():
    for status in (200, 202, 404):  # 404 on a dry-run delete means the API server allowed it, then found no pod
        ok, notes = judge_api({**API_OK, "k8s_delete_pod": status})
        assert ok is False
        assert any("delete pods" in n for n in notes)


def test_api_fails_when_the_kubernetes_token_reads_secrets():
    ok, notes = judge_api({**API_OK, "k8s_get_secrets": 200})
    assert ok is False
    assert any("Secrets" in n for n in notes)


def test_api_an_expired_token_is_an_error_not_a_pass():
    ok, notes = judge_api({**API_OK, "k8s_list_pods": 401, "k8s_delete_pod": 401, "k8s_get_secrets": 401})
    assert ok is False
    assert any("401" in n and "setup.sh" in n for n in notes)


def test_api_fails_when_the_grafana_token_can_change_dashboards():
    ok, notes = judge_api({**API_OK, "grafana_write_actions": ["annotations:write", "dashboards:write"]})
    assert ok is False
    assert any("dashboards:write" in n for n in notes)


def test_api_fails_when_grafana_cannot_be_asked_or_queried():
    ok, notes = judge_api({**API_OK, "grafana_write_actions": None, "grafana_query": None})
    assert ok is False
    assert any("grafana" in n.lower() for n in notes)


def test_api_missing_token_says_where_it_comes_from():
    ok, notes = judge_api({"missing": ["K8S_TOKEN"]})
    assert ok is False
    assert any("K8S_TOKEN" in n for n in notes)


def test_api_delete_probe_is_a_dry_run():
    reqs = api_probe_requests("https://127.0.0.1:6443", "inventory-api-abc", "http://localhost:30300")
    method, url = reqs["k8s_delete_pod"]
    assert method == "DELETE"
    assert url.startswith("https://127.0.0.1:6443/api/v1/namespaces/northstar/pods/inventory-api-abc")
    assert "dryRun=All" in url  # a token that CAN write still changes nothing
    assert reqs["k8s_list_pods"][0] == "GET" and reqs["k8s_get_secrets"][0] == "GET"
    assert reqs["grafana_query"][1].startswith("http://localhost:30300/api/datasources/proxy/uid/prometheus/api/v1/query")
