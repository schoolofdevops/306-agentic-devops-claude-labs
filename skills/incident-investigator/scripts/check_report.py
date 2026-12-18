#!/usr/bin/env python3
"""check_report.py - is this incident report in the house format, with every claim linked to evidence that exists?

  check_report.py incidents/INC-1/report.md

It judges the form, not the truth: a status (root cause found, or inconclusive); a timeline whose every row links
to an evidence file; a cause with a change (a commit) or "none", a confidence, and a link on every claim; other
explanations ruled out with links; for an inconclusive report, the evidence that is missing; every link resolving
to a file under evidence/. Whether the cause is right is for the person who grades the report.
Exit code 0 means the format holds. Standard library only.
"""
import re
import sys
from pathlib import Path

LINK = re.compile(r"\[([^\]]+)\]\((evidence/[^)\s]+)\)")
STATUSES = {"root cause found", "inconclusive"}
CONFIDENCES = {"high", "medium", "low"}


def sections(text):
    """{lowercased heading: body} for every ## heading."""
    out, current, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if current is not None:
                out[current] = "\n".join(buf)
            current, buf = m.group(1).strip().lower(), []
        elif current is not None:
            buf.append(line)
    if current is not None:
        out[current] = "\n".join(buf)
    return out


def find(secs, prefix):
    for k, v in secs.items():
        if k.startswith(prefix):
            return v
    return None


def bullets(body):
    items, cur = [], None
    for line in (body or "").splitlines():
        if re.match(r"^\s*[-*]\s+", line):
            if cur is not None:
                items.append(cur)
            cur = re.sub(r"^\s*[-*]\s+", "", line)
        elif cur is not None and line.startswith("  ") and line.strip():
            cur += " " + line.strip()
        elif not line.strip() and cur is not None:
            items.append(cur)
            cur = None
    if cur is not None:
        items.append(cur)
    return items


def field(text, name):
    m = re.search(rf"^\s*\**{name}\**\s*:\s*(.+?)\s*$", text or "", re.I | re.M)
    return m.group(1).strip().strip("*`").strip() if m else None


def check(path):
    path = Path(path)
    problems = []
    if not path.is_file():
        return [f"{path} does not exist"], {}
    text = path.read_text()
    base = path.parent
    secs = sections(text)
    facts = {}

    if not re.search(r"^#\s+\S", text, re.M):
        problems.append("no title: start with '# INC-<n>: <one line>'")
    status = (field(text, "Status") or "").lower()
    facts["status"] = status
    if status not in STATUSES:
        problems.append("no 'Status: root cause found' or 'Status: inconclusive' line")

    for label, target in LINK.findall(text):
        if not (base / target).is_file():
            problems.append(f"link [{label}]({target}) points at a file that does not exist")

    timeline = find(secs, "timeline")
    if timeline is None:
        problems.append("no '## Timeline' section")
    else:
        rows = [r for r in timeline.splitlines() if r.strip().startswith("|") and not re.match(r"^\s*\|[\s:|-]+\|\s*$", r)]
        rows = rows[1:] if rows else rows  # the header
        if len(rows) < 3:
            problems.append(f"the timeline has {len(rows)} rows; an incident needs at least 3 (alert, change or first symptom, now)")
        for r in rows:
            if not LINK.search(r):
                problems.append(f"timeline row without evidence: {r.strip()[:90]}")
        facts["timeline_rows"] = len(rows)

    cause = find(secs, "cause")
    if cause is None:
        problems.append("no '## Cause' section")
    else:
        change = field(cause, "Change") or ""
        conf = (field(cause, "Confidence") or "").lower()
        facts["change"], facts["confidence"] = change, conf
        if conf not in CONFIDENCES:
            problems.append("the cause has no 'Confidence: high|medium|low' line")
        shas = re.findall(r"\b[0-9a-f]{7,40}\b", change)
        if status == "root cause found" and not shas:
            problems.append("root cause found, but 'Change:' names no commit (a 7 to 40 character hash)")
        if status == "inconclusive" and not change.lower().startswith("none"):
            problems.append("inconclusive, so 'Change:' must say none")
        claims = bullets(cause)
        if not claims:
            problems.append("the cause has no claims (bullets)")
        for c in claims:
            if not LINK.search(c):
                problems.append(f"claim without evidence in Cause: {c[:90]}")

    ruled = find(secs, "ruled out")
    if ruled is None or not bullets(ruled):
        problems.append("no '## Ruled out' section with at least one other explanation")
    else:
        for c in bullets(ruled):
            if not LINK.search(c):
                problems.append(f"ruled out without evidence: {c[:90]}")

    missing = find(secs, "missing evidence")
    if status == "inconclusive" and (missing is None or not bullets(missing)):
        problems.append("inconclusive, so '## Missing evidence' must name what would settle it")

    verify = find(secs, "verify")
    if verify is not None:
        for c in bullets(verify):
            if not LINK.search(c):
                problems.append(f"verification claim without evidence: {c[:90]}")
    facts["links"] = len(LINK.findall(text))
    return problems, facts


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    problems, facts = check(argv[1])
    if problems:
        print(f"NOT yet  {argv[1]}")
        for p in problems:
            print(f"        - {p}")
        return 1
    print(f"PASS  {argv[1]}: status {facts['status']}, change {facts['change'] or 'none'}, "
          f"confidence {facts['confidence']}, {facts['timeline_rows']} timeline rows, {facts['links']} links")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
