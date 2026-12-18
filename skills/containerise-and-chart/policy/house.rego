# Northstar's house rules for a service chart, checked on the manifests `helm template` renders with prod values.
# Covers Deployments, StatefulSets and Argo Rollouts. Run with conftest 0.71.1 and --combine, so a rule can see every document at once (a PodDisruptionBudget is a
# separate object from the Deployment it protects).
#   conftest test --combine --policy checkers/m6/policy rendered-prod.yaml
package main

import rego.v1

docs := [d.contents | some d in input; is_object(d.contents)]

# Every kind that runs pods from a template. A queue worker with no HTTP port is a Deployment or a StatefulSet
# too, and the rules below hold for it just the same.
workload_kinds := {"Deployment", "StatefulSet", "Rollout"}

workloads := [d | some d in docs; d.kind in workload_kinds]

services := [d | some d in docs; d.kind == "Service"]

pdbs := [d | some d in docs; d.kind == "PodDisruptionBudget"]

hpas := [d | some d in docs; d.kind == "HorizontalPodAutoscaler"]

containers(w) := object.get(w, ["spec", "template", "spec", "containers"], [])

pod_labels(w) := object.get(w, ["spec", "template", "metadata", "labels"], {})

# The replicas a workload runs with: an autoscaler's floor if one targets it, otherwise spec.replicas (default 1).
replicas(w) := hpa.spec.minReplicas if {
	some hpa in hpas
	hpa.spec.scaleTargetRef.kind == w.kind
	hpa.spec.scaleTargetRef.name == w.metadata.name
} else := object.get(w, ["spec", "replicas"], 1)

# A Service routes traffic to a workload when its selector is a non-empty subset of the pod labels.
service_selects(svc, w) if {
	sel := object.get(svc, ["spec", "selector"], {})
	count(sel) > 0
	labels := pod_labels(w)
	every k, v in sel {
		labels[k] == v
	}
}

serves_traffic(w) if {
	some svc in services
	service_selects(svc, w)
}

declares_port(w) if {
	some c in containers(w)
	count(object.get(c, "ports", [])) > 0
}

selects(pdb, w) if {
	sel := object.get(pdb, ["spec", "selector", "matchLabels"], {})
	count(sel) > 0
	labels := pod_labels(w)
	every k, v in sel {
		labels[k] == v
	}
}

# 1. Traffic goes only to a pod that says it is ready. Asked only of pods a Service selects: a process that serves
# no traffic has nothing to hold back, and is not given an HTTP server to carry a probe.
deny contains msg if {
	some w in workloads
	serves_traffic(w)
	some c in containers(w)
	not c.readinessProbe
	msg := sprintf("%s/%s: container %q has no readinessProbe, so it gets traffic before it can answer", [w.kind, w.metadata.name, c.name])
}

# 2. Production runs at least two pods, so one can be replaced while the other answers.
deny contains msg if {
	some w in workloads
	replicas(w) < 2
	msg := sprintf("%s/%s: runs %v replica(s) with prod values; at least 2 are needed to replace a pod without an outage", [w.kind, w.metadata.name, replicas(w)])
}

# 3. A disruption budget keeps a drain from taking every pod at once.
deny contains msg if {
	some w in workloads
	not has_pdb(w)
	msg := sprintf("%s/%s: no PodDisruptionBudget selects its pods, so a node drain can evict all of them at once", [w.kind, w.metadata.name])
}

has_pdb(w) if {
	some pdb in pdbs
	selects(pdb, w)
}

# 4. ... and never one that blocks every eviction (a drain would hang).
deny contains msg if {
	some w in workloads
	some pdb in pdbs
	selects(pdb, w)
	blocks_all(pdb, replicas(w))
	msg := sprintf("PodDisruptionBudget/%s: allows no eviction of %s's %v pod(s), so a node drain would wait forever", [pdb.metadata.name, w.metadata.name, replicas(w)])
}

blocks_all(pdb, n) if {
	is_number(pdb.spec.minAvailable)
	pdb.spec.minAvailable >= n
}

blocks_all(pdb, _) if pdb.spec.maxUnavailable == 0

blocks_all(pdb, _) if pdb.spec.maxUnavailable == "0%"

blocks_all(pdb, _) if pdb.spec.minAvailable == "100%"

# 5. Requests so the scheduler can place the pod, a memory limit so one pod cannot starve the node.
deny contains msg if {
	some w in workloads
	some c in containers(w)
	some path in [["requests", "cpu"], ["requests", "memory"], ["limits", "memory"]]
	not object.get(c, array.concat(["resources"], path), false)
	msg := sprintf("%s/%s: container %q sets no resources.%s", [w.kind, w.metadata.name, c.name, concat(".", path)])
}

# 6. Not root, and no way to become root.
deny contains msg if {
	some w in workloads
	some c in containers(w)
	not runs_as_non_root(w, c)
	msg := sprintf("%s/%s: container %q does not set runAsNonRoot: true (pod or container securityContext)", [w.kind, w.metadata.name, c.name])
}

runs_as_non_root(_, c) if c.securityContext.runAsNonRoot == true

runs_as_non_root(w, c) if {
	w.spec.template.spec.securityContext.runAsNonRoot == true
	not c.securityContext.runAsNonRoot == false
}

deny contains msg if {
	some w in workloads
	some c in containers(w)
	uid := effective_uid(w, c)
	uid == 0
	msg := sprintf("%s/%s: container %q sets runAsUser: 0 (root)", [w.kind, w.metadata.name, c.name])
}

effective_uid(_, c) := c.securityContext.runAsUser

effective_uid(w, c) := w.spec.template.spec.securityContext.runAsUser if not c.securityContext.runAsUser

deny contains msg if {
	some w in workloads
	some c in containers(w)
	not c.securityContext.allowPrivilegeEscalation == false
	msg := sprintf("%s/%s: container %q does not set allowPrivilegeEscalation: false", [w.kind, w.metadata.name, c.name])
}

# 7. A tag you can roll back to.
deny contains msg if {
	some w in workloads
	some c in containers(w)
	not pinned(c.image)
	msg := sprintf("%s/%s: container %q uses image %q; pin a version tag or a digest, never latest", [w.kind, w.metadata.name, c.name, c.image])
}

pinned(image) if contains(image, "@sha256:")

pinned(image) if {
	not contains(image, "@")
	parts := split(image, "/")
	last := parts[count(parts) - 1]
	contains(last, ":")
	not endswith(last, ":latest")
	not endswith(last, ":")
}

# 8. Leave the load balancer before the process stops: a preStop pause covers the time the endpoint takes to go.
# Asked only of pods a Service selects.
deny contains msg if {
	some w in workloads
	serves_traffic(w)
	some c in containers(w)
	not c.lifecycle.preStop
	msg := sprintf("%s/%s: container %q has no preStop pause, so requests still routed to it fail while it shuts down", [w.kind, w.metadata.name, c.name])
}

# 8b. A Service that selects pods which declare no port sends traffic nowhere.
deny contains msg if {
	some svc in services
	some w in workloads
	service_selects(svc, w)
	not declares_port(w)
	msg := sprintf("Service/%s: selects %s/%s, whose containers declare no port; a Service must not select pods that serve nothing", [svc.metadata.name, w.kind, w.metadata.name])
}

# 9. No credential written into the manifest.
deny contains msg if {
	some w in workloads
	some c in containers(w)
	some e in object.get(c, "env", [])
	is_string(e.value)
	regex.match(`://[^/@\s:]+:[^/@\s]+@`, e.value)
	not regex.match(`://[^/@\s:]+:\$\([A-Za-z_][A-Za-z0-9_]*\)@`, e.value) # $(VAR) is filled from another env var
	msg := sprintf("%s/%s: env %s holds a URL with a password in it; read it from a Secret", [w.kind, w.metadata.name, e.name])
}

deny contains msg if {
	some w in workloads
	some c in containers(w)
	some e in object.get(c, "env", [])
	is_string(e.value)
	e.value != ""
	regex.match(`(?i)(password|passwd|token|secret|api_?key)`, e.name)
	msg := sprintf("%s/%s: env %s is a literal value; read it from a Secret", [w.kind, w.metadata.name, e.name])
}

# Advice, not a failure: a liveness probe that checks dependencies restarts healthy pods when a dependency is down.
warn contains msg if {
	some w in workloads
	some c in containers(w)
	c.livenessProbe.httpGet.path == "/readyz"
	msg := sprintf("%s/%s: container %q uses /readyz for liveness; a database outage would restart every pod", [w.kind, w.metadata.name, c.name])
}
