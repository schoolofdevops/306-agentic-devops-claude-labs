"""Offline tests for checkers/m10/check.py. No cluster, no helm: the judging functions get documents and status JSON
as kubectl and helm would return them."""
import pytest

from checkers.m10 import check as c

DB = [
    {"kind": "Secret", "metadata": {"name": "northstar-secrets", "annotations": {"argocd.argoproj.io/sync-wave": "0"}}},
    {"kind": "StatefulSet", "metadata": {"name": "postgres", "annotations": {"argocd.argoproj.io/sync-wave": "0"}}},
]
HOOK = {"kind": "Job", "metadata": {"name": "orders-api-migrate", "annotations": {
    "argocd.argoproj.io/hook": "Sync", "argocd.argoproj.io/hook-delete-policy": "BeforeHookCreation",
    "argocd.argoproj.io/sync-wave": "1"}}}
SERVICES = [
    {"kind": "Deployment", "metadata": {"name": "orders-api", "annotations": {"argocd.argoproj.io/sync-wave": "2"}}},
    {"kind": "Rollout", "metadata": {"name": "inventory-api", "annotations": {"argocd.argoproj.io/sync-wave": "2"}}},
]


def wave(doc, w):
    d = {"kind": doc["kind"], "metadata": {"name": doc["metadata"]["name"], "annotations": dict(doc["metadata"].get("annotations", {}))}}
    if w is None:
        d["metadata"]["annotations"].pop("argocd.argoproj.io/sync-wave", None)
    else:
        d["metadata"]["annotations"]["argocd.argoproj.io/sync-wave"] = str(w)
    return d


# --- Your turn first: the draft -------------------------------------------------------------------------------

def test_draft_in_order_passes():
    ok, notes = c.judge_draft(c.parse_draft("0 northstar-secrets\n0 postgres\n1 orders-api-migrate\n2 orders-api\n2 inventory-api\n"))
    assert ok, notes


def test_draft_with_migration_beside_services_fails():
    ok, notes = c.judge_draft(c.parse_draft("0 postgres\n0 northstar-secrets\n1 orders-api-migrate\n1 orders-api\n1 inventory-api\n"))
    assert not ok and any("after the migration" in n for n in notes)


def test_draft_missing_an_item_fails():
    ok, notes = c.judge_draft(c.parse_draft("0 postgres\n1 orders-api-migrate\n2 orders-api\n"))
    assert not ok and any("inventory-api" in n for n in notes)


# --- waves ----------------------------------------------------------------------------------------------------

def test_waves_in_order_with_a_hook_pass():
    ok, notes = c.judge_waves(DB, [HOOK], SERVICES)
    assert ok, notes


def test_no_annotations_fail_because_everything_is_wave_zero():
    ok, notes = c.judge_waves([wave(d, None) for d in DB], [wave(HOOK, None)], [wave(d, None) for d in SERVICES])
    assert not ok


def test_a_plain_job_fails_with_the_immutable_reason():
    plain = {"kind": "Job", "metadata": {"name": "orders-api-migrate-1", "annotations": {"argocd.argoproj.io/sync-wave": "1"}}}
    ok, notes = c.judge_waves(DB, [plain], SERVICES)
    assert not ok and any("immutable" in n for n in notes)


def test_a_presync_hook_also_runs_before_the_services():
    pre = {"kind": "Job", "metadata": {"name": "orders-api-migrate", "annotations": {
        "argocd.argoproj.io/hook": "PreSync", "argocd.argoproj.io/hook-delete-policy": "BeforeHookCreation"}}}
    # PreSync runs before the whole Sync phase, so before the database too: the migration cannot reach it
    ok, notes = c.judge_waves(DB, [pre], SERVICES)
    assert not ok and any("database" in n for n in notes)


def test_a_service_in_the_migration_wave_fails():
    ok, notes = c.judge_waves(DB, [HOOK], [SERVICES[0], wave(SERVICES[1], 1)])
    assert not ok and any("inventory-api" in n for n in notes)


def test_hook_without_delete_policy_is_reported():
    h = {"kind": "Job", "metadata": {"name": "orders-api-migrate", "annotations": {
        "argocd.argoproj.io/hook": "Sync", "argocd.argoproj.io/sync-wave": "1"}}}
    ok, notes = c.judge_waves(DB, [h], SERVICES)
    assert not ok and any("BeforeHookCreation" in n for n in notes)


# --- the canary -----------------------------------------------------------------------------------------------

ROLLOUT = {"kind": "Rollout", "metadata": {"name": "inventory-api"}, "spec": {"replicas": 4, "strategy": {"canary": {"steps": [
    {"setWeight": 25}, {"pause": {"duration": "30s"}},
    {"analysis": {"templates": [{"templateName": "inventory-api-canary"}],
                  "args": [{"name": "canary-hash", "valueFrom": {"podTemplateHashValue": "Latest"}}]}},
    {"setWeight": 100}]}}}}

T = 'http_requests_total{job="inventory-api",route="/api/v1/products/{id}",rollouts_pod_template_hash="{{args.canary-hash}}"}'
E = 'http_requests_total{job="inventory-api",route="/api/v1/products/{id}",status=~"5..",rollouts_pod_template_hash="{{args.canary-hash}}"}'


def template(metrics):
    return {"kind": "AnalysisTemplate", "metadata": {"name": "inventory-api-canary"}, "spec": {"metrics": metrics}}


def metric(name, cond, query):
    return {"name": name, "successCondition": cond, "provider": {"prometheus": {"query": query}}}


TRAFFIC = metric("canary-traffic", "len(result) > 0 && result[0] >= 1", f"sum(rate({T}[1m]))")
ERRORS = metric("canary-error-ratio", "len(result) > 0 && result[0] < 0.144", f"sum(rate({E}[1m])) / sum(rate({T}[1m]))")


def test_rollout_with_analysis_before_full_weight_passes():
    ok, notes = c.judge_rollout(ROLLOUT, [template([TRAFFIC, ERRORS])])
    assert ok, notes


def test_a_deployment_is_not_a_canary():
    ok, notes = c.judge_rollout(None, [template([TRAFFIC, ERRORS])])
    assert not ok


def test_analysis_after_full_weight_does_not_protect_anything():
    r = {"kind": "Rollout", "metadata": {"name": "inventory-api"}, "spec": {"replicas": 4, "strategy": {"canary": {"steps": [
        {"setWeight": 100}, {"analysis": {"templates": [{"templateName": "inventory-api-canary"}]}}]}}}}
    ok, notes = c.judge_rollout(r, [template([TRAFFIC, ERRORS])])
    assert not ok


def test_missing_template_fails():
    ok, notes = c.judge_rollout(ROLLOUT, [])
    assert not ok and any("inventory-api-canary" in n for n in notes)


def test_analysis_with_both_checks_passes():
    ok, notes = c.judge_analysis(template([TRAFFIC, ERRORS]))
    assert ok, notes


def test_error_check_alone_has_no_traffic_guard():
    ok, notes = c.judge_analysis(template([ERRORS]))
    assert not ok and any("traffic" in n for n in notes)


@pytest.mark.parametrize("cond", ["isNaN(result[0]) || result[0] < 0.144", "len(result) == 0 || result[0] < 0.144"])
def test_a_condition_that_lets_no_data_pass_fails(cond):
    ok, notes = c.judge_analysis(template([TRAFFIC, metric("canary-error-ratio", cond, ERRORS["provider"]["prometheus"]["query"])]))
    assert not ok and any("no data" in n for n in notes)


def test_or_vector_zero_fails():
    q = f"(sum(rate({E}[1m])) or vector(0)) / sum(rate({T}[1m]))"
    ok, notes = c.judge_analysis(template([TRAFFIC, metric("canary-error-ratio", "len(result) > 0 && result[0] < 0.144", q)]))
    assert not ok and any("no data" in n for n in notes)


def test_a_traffic_check_with_a_zero_minimum_is_no_guard():
    t0 = metric("canary-traffic", "len(result) > 0 && result[0] >= 0", TRAFFIC["provider"]["prometheus"]["query"])
    ok, notes = c.judge_analysis(template([t0, ERRORS]))
    assert not ok


def test_queries_must_select_the_canary():
    stable = metric("canary-error-ratio", "len(result) > 0 && result[0] < 0.144",
                    'sum(rate(http_requests_total{status=~"5.."}[1m])) / sum(rate(http_requests_total[1m]))')
    ok, notes = c.judge_analysis(template([TRAFFIC, stable]))
    assert not ok and any("canary" in n for n in notes)


# --- change-risk notes ------------------------------------------------------------------------------------------

def test_notes_with_blast_radius_and_rollback_pass():
    commits = [("a1", "inventory-api 0.2.0", "inventory-api 0.2.0\n\nBlast radius: one pod in four.\nRoll back: git revert -m 1 <merge>.\n")]
    ok, notes = c.judge_notes(commits)
    assert ok, notes


def test_a_change_without_a_note_fails():
    ok, notes = c.judge_notes([("b2", "bump", "bump\n")])
    assert not ok and any("b2" in n for n in notes)


def test_no_changes_at_all_fails():
    ok, notes = c.judge_notes([])
    assert not ok


# --- live -------------------------------------------------------------------------------------------------------

JOB = {"metadata": {"name": "orders-api-migrate", "creationTimestamp": "2026-12-18T03:19:41Z",
                    "annotations": {"argocd.argoproj.io/hook": "Sync"}},
       "status": {"startTime": "2026-12-18T03:19:41Z", "completionTime": "2026-12-18T03:19:45Z", "succeeded": 1}}
RS_AFTER = [{"metadata": {"name": "inventory-api-758c49f88", "creationTimestamp": "2026-12-18T03:19:51Z"}}]
RS_DURING = [{"metadata": {"name": "inventory-api-758c49f88", "creationTimestamp": "2026-12-18T03:19:43Z"}}]
RS_OLD = [{"metadata": {"name": "x", "creationTimestamp": "2026-12-18T01:00:00Z"}}]


def test_live_migration_finished_before_the_new_pods():
    ok, notes = c.judge_live_order(JOB, RS_AFTER)
    assert ok, notes


def test_live_service_created_while_the_migration_ran_fails():
    ok, notes = c.judge_live_order(JOB, RS_DURING)
    assert not ok


def test_live_without_a_migration_job_fails():
    ok, notes = c.judge_live_order(None, RS_AFTER)
    assert not ok


def test_live_plain_job_is_not_the_hook():
    plain = {**JOB, "metadata": {**JOB["metadata"], "annotations": {}}}
    ok, notes = c.judge_live_order(plain, RS_AFTER)
    assert not ok


def test_live_unfinished_migration_fails():
    running = {**JOB, "status": {"startTime": "2026-12-18T03:19:41Z"}}
    ok, notes = c.judge_live_order(running, RS_AFTER)
    assert not ok


def test_live_sync_that_created_no_workload_is_reported_not_failed():
    ok, notes = c.judge_live_order(JOB, RS_OLD)
    assert ok and any("no ReplicaSet" in n for n in notes)


ROLLOUT_HEALTHY = {"spec": {"replicas": 4}, "status": {"phase": "Healthy", "stableRS": "7bf948b7cc", "currentPodHash": "7bf948b7cc",
                                                      "availableReplicas": 4, "updatedReplicas": 4}}


def test_rollout_fully_promoted():
    ok, notes = c.judge_promoted(ROLLOUT_HEALTHY)
    assert ok, notes


def test_rollout_aborted_is_not_promoted():
    r = {"spec": {"replicas": 4}, "status": {"phase": "Degraded", "abort": True, "stableRS": "7bf948b7cc", "currentPodHash": "7ddc6f4fd",
                                            "availableReplicas": 4, "updatedReplicas": 0}}
    ok, notes = c.judge_promoted(r)
    assert not ok


# --- the canary experiments ------------------------------------------------------------------------------------

def test_canary_verdicts():
    good = {"outcome": "promoted", "seconds": 95}
    bad = {"outcome": "aborted", "seconds": 60, "ready_images": ["0.2.0"] * 4}
    quiet = {"outcome": "aborted", "seconds": 50, "ready_images": ["0.2.0"] * 4}
    ok, notes = c.judge_canary(good, bad, quiet)
    assert ok, notes


def test_a_promoted_bad_build_fails():
    ok, notes = c.judge_canary({"outcome": "promoted"}, {"outcome": "promoted"}, {"outcome": "aborted", "ready_images": ["0.2.0"]})
    assert not ok and any("bad build" in n for n in notes)


def test_a_promoted_quiet_canary_fails():
    ok, notes = c.judge_canary({"outcome": "promoted"}, {"outcome": "aborted", "ready_images": ["0.2.0"]}, {"outcome": "promoted"})
    assert not ok and any("no traffic" in n for n in notes)


def test_an_abort_that_left_bad_pods_serving_fails():
    ok, notes = c.judge_canary({"outcome": "promoted"}, {"outcome": "aborted", "ready_images": ["0.2.0", "0.3.0"]},
                               {"outcome": "aborted", "ready_images": ["0.2.0"]})
    assert not ok


def test_a_stuck_good_release_fails():
    ok, notes = c.judge_canary({"outcome": "timeout"}, {"outcome": "aborted", "ready_images": ["0.2.0"]},
                               {"outcome": "aborted", "ready_images": ["0.2.0"]})
    assert not ok and any("good release" in n for n in notes)


# --- Your call: a build that fails 10% of reads ------------------------------------------------------------------

def test_yourcall_passes_when_the_ten_percent_build_is_aborted_and_the_good_one_promoted():
    ok, notes = c.judge_yourcall({"outcome": "promoted", "seconds": 90},
                                 {"outcome": "aborted", "seconds": 60, "ready_images": ["0.2.0"] * 4})
    assert ok, notes


def test_yourcall_fails_when_the_ten_percent_build_is_promoted():
    ok, notes = c.judge_yourcall({"outcome": "promoted"}, {"outcome": "promoted"})
    assert not ok and any("10%" in n for n in notes)


def test_yourcall_fails_when_the_line_also_stops_the_good_build():
    ok, notes = c.judge_yourcall({"outcome": "aborted", "ready_images": ["0.1.0"]},
                                 {"outcome": "aborted", "ready_images": ["0.1.0"]})
    assert not ok and any("good release" in n for n in notes)


def test_or_vector_zero_on_the_traffic_query_is_safe():
    # no data becomes 0 requests, which fails the minimum: that is the safe direction
    t = metric("canary-traffic", "result[0] >= 10", f"sum(increase({T}[2m])) or vector(0)")
    ok, notes = c.judge_analysis(template([t, ERRORS]))
    assert ok, notes
