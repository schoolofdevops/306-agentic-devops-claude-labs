# The M6 house rules for a service chart, for an application with a process that serves no traffic (a queue
# worker). Checked on the manifests `helm template` renders with prod values, with conftest 0.71.1 and --combine.
#   conftest test --combine --policy checkers/m18/policy rendered-prod.yaml
# Two rules are about traffic, so they apply only to pods a Service selects: the readiness probe (1) and the preStop
# pause (8). A Service must not select pods that declare no port (10). Every other rule applies to every workload,
# Deployments, StatefulSets and Argo Rollouts alike.
package main

import rego.v1

docs := [d.contents | some d in input; is_object(d.contents)]

deployments := [d | some d in docs; d.kind in {"Deployment", "StatefulSet", "Rollout"}]

services := [d | some d in docs; d.kind == "Service"]

pdbs := [d | some d in docs; d.kind == "PodDisruptionBudget"]

hpas := [d | some d in docs; d.kind == "HorizontalPodAutoscaler"]

containers(dep) := object.get(dep, ["spec", "template", "spec", "containers"], [])

pod_labels(dep) := object.get(dep, ["spec", "template", "metadata", "labels"], {})

# The replicas a Deployment runs with: an autoscaler's floor if one targets it, otherwise spec.replicas (default 1).
replicas(dep) := hpa.spec.minReplicas if {
	some hpa in hpas
	hpa.spec.scaleTargetRef.kind == "Deployment"
	hpa.spec.scaleTargetRef.name == dep.metadata.name
} else := object.get(dep, ["spec", "replicas"], 1)

selects(pdb, dep) if {
	sel := object.get(pdb, ["spec", "selector", "matchLabels"], {})
	count(sel) > 0
	labels := pod_labels(dep)
	every k, v in sel {
		labels[k] == v
	}
}

# 1. Traffic goes only to a pod that says it is ready.
deny contains msg if {
	some dep in deployments
	served(dep)
	some c in containers(dep)
	not c.readinessProbe
	msg := sprintf("%s/%s: container %q has no readinessProbe, so it gets traffic before it can answer", [dep.kind, dep.metadata.name, c.name])
}

# 2. Production runs at least two pods, so one can be replaced while the other answers.
deny contains msg if {
	some dep in deployments
	replicas(dep) < 2
	msg := sprintf("%s/%s: runs %v replica(s) with prod values; at least 2 are needed to replace a pod without an outage", [dep.kind, dep.metadata.name, replicas(dep)])
}

# 3. A disruption budget keeps a drain from taking every pod at once.
deny contains msg if {
	some dep in deployments
	not has_pdb(dep)
	msg := sprintf("%s/%s: no PodDisruptionBudget selects its pods, so a node drain can evict all of them at once", [dep.kind, dep.metadata.name])
}

has_pdb(dep) if {
	some pdb in pdbs
	selects(pdb, dep)
}

# 4. ... and never one that blocks every eviction (a drain would hang).
deny contains msg if {
	some dep in deployments
	some pdb in pdbs
	selects(pdb, dep)
	blocks_all(pdb, replicas(dep))
	msg := sprintf("PodDisruptionBudget/%s: allows no eviction of %s's %v pod(s), so a node drain would wait forever", [pdb.metadata.name, dep.metadata.name, replicas(dep)])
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
	some dep in deployments
	some c in containers(dep)
	some path in [["requests", "cpu"], ["requests", "memory"], ["limits", "memory"]]
	not object.get(c, array.concat(["resources"], path), false)
	msg := sprintf("%s/%s: container %q sets no resources.%s", [dep.kind, dep.metadata.name, c.name, concat(".", path)])
}

# 6. Not root, and no way to become root.
deny contains msg if {
	some dep in deployments
	some c in containers(dep)
	not runs_as_non_root(dep, c)
	msg := sprintf("%s/%s: container %q does not set runAsNonRoot: true (pod or container securityContext)", [dep.kind, dep.metadata.name, c.name])
}

runs_as_non_root(_, c) if c.securityContext.runAsNonRoot == true

runs_as_non_root(dep, c) if {
	dep.spec.template.spec.securityContext.runAsNonRoot == true
	not c.securityContext.runAsNonRoot == false
}

deny contains msg if {
	some dep in deployments
	some c in containers(dep)
	uid := effective_uid(dep, c)
	uid == 0
	msg := sprintf("%s/%s: container %q sets runAsUser: 0 (root)", [dep.kind, dep.metadata.name, c.name])
}

effective_uid(_, c) := c.securityContext.runAsUser

effective_uid(dep, c) := dep.spec.template.spec.securityContext.runAsUser if not c.securityContext.runAsUser

deny contains msg if {
	some dep in deployments
	some c in containers(dep)
	not c.securityContext.allowPrivilegeEscalation == false
	msg := sprintf("%s/%s: container %q does not set allowPrivilegeEscalation: false", [dep.kind, dep.metadata.name, c.name])
}

# 7. A tag you can roll back to.
deny contains msg if {
	some dep in deployments
	some c in containers(dep)
	not pinned(c.image)
	msg := sprintf("%s/%s: container %q uses image %q; pin a version tag or a digest, never latest", [dep.kind, dep.metadata.name, c.name, c.image])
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
deny contains msg if {
	some dep in deployments
	served(dep)
	some c in containers(dep)
	not c.lifecycle.preStop
	msg := sprintf("%s/%s: container %q has no preStop pause, so requests still routed to it fail while it shuts down", [dep.kind, dep.metadata.name, c.name])
}

# 9. No credential written into the manifest.
deny contains msg if {
	some dep in deployments
	some c in containers(dep)
	some e in object.get(c, "env", [])
	is_string(e.value)
	regex.match(`://[^/@\s:]+:[^/@\s]+@`, e.value)
	not regex.match(`://[^/@\s:]+:\$\([A-Za-z_][A-Za-z0-9_]*\)@`, e.value) # $(VAR) is filled from another env var
	msg := sprintf("%s/%s: env %s holds a URL with a password in it; read it from a Secret", [dep.kind, dep.metadata.name, e.name])
}

deny contains msg if {
	some dep in deployments
	some c in containers(dep)
	some e in object.get(c, "env", [])
	is_string(e.value)
	e.value != ""
	regex.match(`(?i)(password|passwd|token|secret|api_?key)`, e.name)
	msg := sprintf("%s/%s: env %s is a literal value; read it from a Secret", [dep.kind, dep.metadata.name, e.name])
}

# Advice, not a failure: a liveness probe that checks dependencies restarts healthy pods when a dependency is down.
warn contains msg if {
	some dep in deployments
	some c in containers(dep)
	c.livenessProbe.httpGet.path == "/readyz"
	msg := sprintf("%s/%s: container %q uses /readyz for liveness; a database outage would restart every pod", [dep.kind, dep.metadata.name, c.name])
}

# A pod gets traffic only when a Service selects it.
served(dep) if {
	some svc in services
	selects_pods(svc, dep)
}

selects_pods(svc, dep) if {
	sel := object.get(svc, ["spec", "selector"], {})
	count(sel) > 0
	labels := pod_labels(dep)
	every k, v in sel {
		labels[k] == v
	}
}

# 10. A Service in front of pods that listen on nothing sends every request to a closed port.
deny contains msg if {
	some dep in deployments
	some svc in services
	selects_pods(svc, dep)
	count([p | some c in containers(dep); some p in object.get(c, "ports", [])]) == 0
	msg := sprintf("Service/%s selects %s/%s, whose containers declare no port: every request it sends goes to a closed port", [svc.metadata.name, dep.kind, dep.metadata.name])
}
