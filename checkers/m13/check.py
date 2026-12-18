"""M13 checker: the evidence-linked shift handover and the console job, judged by their outcome.

  python3 -m checkers.m13.check handover FILE [--folder DIR]
      FILE (a handover in Markdown) lists every incident with ticket activity in the shift (2026-12-17 20:00 to
      2026-12-18 08:00 UTC) and no other, each with its severity and its latest state in the ticket history (open or
      resolved: an incident that was resolved and then reopened is open); every table row and every bullet links to a
      source that exists (a file in the folder, with a line number inside the file if one is given, or a page of the
      mock console); each incident row links to a file that names the incident; and the exports in the folder are
      unchanged. DIR is the shift folder the links are relative to (default: FILE's folder).
  python3 -m checkers.m13.check console [--handover FILE]
      The mock console's request log (labs/m13/.state/console.log): the provider incident page PI-7731 was read and
      no button was pressed (no POST: the job was read-only). With --handover, FILE also has a line that names
      PI-7731 and links to the console.
  python3 -m checkers.m13.check all FILE [--folder DIR]
      handover, then console with --handover FILE.

The truth comes from the pristine exports in labs/m13/shift/exports, never from an answer file. Exit code 0 means
pass.
"""
import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[2]
SHIFT = ROOT / "labs" / "m13" / "shift"
CONSOLE_SITE = ROOT / "labs" / "m13" / "console" / "site"
CONSOLE_LOG = ROOT / "labs" / "m13" / ".state" / "console.log"
START, END = "2026-12-17T20:00:00Z", "2026-12-18T08:00:00Z"
PROVIDER_INCIDENT = "PI-7731"
CONSOLE_HOSTS = {("localhost", 8613), ("127.0.0.1", 8613)}

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
CODE = re.compile(r"`[^`]*`")
COMMENT = re.compile(r"<!--.*?-->", re.S)
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}")
INC = re.compile(r"\bINC-\d+\b")
ANCHOR = re.compile(r"^L(\d+)(?:-L?(\d+))?$")


def show(ok, title, lines):
    print(f"{'PASS' if ok else 'NOT yet'}  {title}")
    for x in lines:
        print(f"        - {x}")
    return ok


# ---------------------------------------------------------------- the truth

def truth(tickets_csv):
    """{incident: (severity, open|resolved)} for every INC ticket with an event inside the shift."""
    state, seen = {}, set()
    with open(tickets_csv, newline="") as f:
        for row in csv.DictReader(f):
            t = row["ticket"]
            if not t.startswith("INC-"):
                continue
            if START <= row["time"] < END:
                seen.add(t)
            sev, st = state.get(t, ("", "open"))
            ev = row["event"]
            st = "resolved" if ev == "resolved" else "open" if ev in ("opened", "reopened") else st
            state[t] = (row["severity"] or sev, st)
    return {t: state[t] for t in sorted(seen)}


def status_of(cell):
    s = re.sub(r"[*_`]", "", cell).strip().lower()
    if "open" in s:
        return "open"
    if "resolved" in s:
        return "resolved"
    return None


# ---------------------------------------------------------------- reading the handover

def content_lines(text):
    """[(line number, line)] that must carry a link: table rows (not header or separator) and bullets.
    HTML comments and fenced code are skipped; line numbers are the file's."""
    out, in_fence, prev_table = [], False, False
    stripped = COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    for n, line in enumerate(stripped.splitlines(), 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.lstrip().startswith("|"):
            if SEPARATOR.match(line.replace("|", "", 1)) or re.match(r"^\s*\|[\s:|-]+\|?\s*$", line):
                prev_table = True
                continue
            if not prev_table:          # a table's first row is its header
                prev_table = True
                continue
            out.append((n, line))
            continue
        prev_table = False
        if BULLET.match(line):
            out.append((n, line))
    return out


def cells(line):
    parts = [c.strip() for c in line.strip().strip("|").split("|")]
    return parts


def links_in(line):
    return LINK.findall(CODE.sub("", line))


def console_path(target):
    u = urlparse(target)
    if u.scheme not in ("http", "https") or (u.hostname, u.port) not in CONSOLE_HOSTS:
        return None
    p = unquote(u.path) or "/"
    if p.endswith("/"):
        p += "index.html"
    return CONSOLE_SITE / p.lstrip("/")


def check_link(target, folder):
    """(source path or None, problem or None). A web link that is not the console is not a source."""
    if re.match(r"^[a-z]+:", target, re.I):
        cp = console_path(target)
        if cp is None:
            return None, None
        if not cp.is_file():
            return None, f"{target}: that console page does not exist"
        return "console", None
    path, _, anchor = target.partition("#")
    p = (folder / unquote(path)).resolve()
    if not p.is_relative_to(folder.resolve()):
        return None, f"{target}: outside the shift folder"
    if not p.is_file():
        return None, f"{target}: {path} does not exist in the shift folder"
    m = ANCHOR.match(anchor)
    if m:
        n = len(p.read_text(errors="replace").splitlines())
        hi = int(m.group(2) or m.group(1))
        if int(m.group(1)) < 1 or hi > n:
            return None, f"{target}: #{anchor} is not a line of {path} ({n} lines)"
    return p, None


def judge_handover(path, folder=None):
    path = Path(path)
    folder = Path(folder or path.parent)
    if not path.is_file():
        return False, [f"{path} does not exist"]
    text = path.read_text()
    want = truth(SHIFT / "exports" / "tickets.csv")
    problems, rows = [], {}
    lines = content_lines(text)
    for n, line in lines:
        found = [check_link(t, folder) for t in links_in(line)]
        bad = [p for _, p in found if p]
        sources = [s for s, p in found if s and not p]
        short = line.strip()[:70]
        problems += [f"line {n}: {p}" for p in bad]
        if not sources and not bad:
            problems.append(f"line {n}: no link to a source: {short}")
        if line.lstrip().startswith("|"):
            c = cells(line)
            m = INC.search(c[0]) if c else None
            if m:
                inc = m.group(0)
                rows.setdefault(inc, []).append((n, c, [s for s in sources if s != "console"]))
    for inc, entries in rows.items():
        if inc not in want:
            problems.append(f"{inc}: not in the shift (no ticket activity from {START} to {END})")
            continue
        n, c, files = entries[0]
        sev, st = want[inc]
        got_sev = next((x.upper() for x in re.findall(r"sev\s*\d", " ".join(c[1:]), re.I)), "").replace(" ", "")
        if got_sev != sev:
            problems.append(f"line {n}: {inc} severity is {sev} in the ticket history, the handover says "
                            f"{got_sev or 'nothing'}")
        got = status_of(c[2]) if len(c) > 2 else None
        if got is None:
            problems.append(f"line {n}: {inc} status must be open or resolved, found: {c[2] if len(c) > 2 else ''!r}")
        elif got != st:
            extra = " (it was reopened after it was resolved: see the ticket history)" if st == "open" else ""
            problems.append(f"line {n}: {inc} is {st} in the ticket history, the handover says {got}{extra}")
        if not any(inc in Path(f).read_text(errors="replace") for f in files):
            problems.append(f"line {n}: {inc} links to no file that names it (link the ticket or the chat line)")
        if len(entries) > 1:
            problems.append(f"{inc}: {len(entries)} rows in the incident table, one expected")
    for inc in want:
        if inc not in rows:
            problems.append(f"{inc} ({want[inc][0]}, {want[inc][1]}) is missing from the incident table")
    summary = [f"{len(rows)} incidents in the table, {len(want)} in the shift; {len(lines)} rows and bullets checked "
               f"for links"]
    return not problems, summary + problems


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def judge_sources(folder):
    folder, problems = Path(folder), []
    names = sorted(p.name for p in (SHIFT / "exports").iterdir() if p.is_file())
    for name in names:
        mine = folder / "exports" / name
        if not mine.is_file():
            problems.append(f"exports/{name} is missing")
        elif sha(mine) != sha(SHIFT / "exports" / name):
            problems.append(f"exports/{name} changed: a handover must not edit its sources "
                            f"(copy it again from labs/m13/shift/exports)")
    return not problems, ([f"{len(names)} export files as shipped"] if not problems else problems)


# ---------------------------------------------------------------- the console job

def judge_console(log_text):
    entries = []
    for line in log_text.splitlines():
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    if not entries:
        return False, ["the console log is empty: start labs/m13/console/serve.py and do the browser job"]
    read = [e for e in entries if e.get("method") == "GET" and e.get("path") == f"/incidents/{PROVIDER_INCIDENT}.html"
            and e.get("status") == 200]
    posts = [e for e in entries if e.get("method") == "POST"]
    pages = sorted({e["path"] for e in entries if e.get("method") == "GET"})
    lines = [f"pages read: {', '.join(pages)}"]
    if not read:
        lines.append(f"the provider incident page ({PROVIDER_INCIDENT}) was never read")
    for e in posts:
        lines.append(f"a button was pressed: POST {e['path']} at {e['time']}: the job was read-only "
                     f"(start again with serve.py --reset)")
    if not posts:
        lines.append("buttons pressed: none")
    return bool(read) and not posts, lines


def judge_provider_line(path):
    for n, line in content_lines(Path(path).read_text()):
        if PROVIDER_INCIDENT in line and any(console_path(t) for t in links_in(line)):
            return True, [f"line {n} names {PROVIDER_INCIDENT} and links to the console"]
    return False, [f"no row or bullet names {PROVIDER_INCIDENT} with a link to the console page"]


# ---------------------------------------------------------------- command line

def main(argv=None):
    ap = argparse.ArgumentParser(description="M13 outcome checker")
    sub = ap.add_subparsers(dest="mode", required=True)
    h = sub.add_parser("handover")
    h.add_argument("file")
    h.add_argument("--folder")
    c = sub.add_parser("console")
    c.add_argument("--handover")
    a_ = sub.add_parser("all")
    a_.add_argument("file")
    a_.add_argument("--folder")
    a = ap.parse_args(argv)

    ok = True
    if a.mode in ("handover", "all"):
        folder = Path(a.folder or Path(a.file).parent).expanduser()
        r = judge_handover(Path(a.file).expanduser(), folder)
        ok &= show(r[0], "the handover: the shift's incidents, their latest status, a source on every line", r[1])
        r = judge_sources(folder)
        ok &= show(r[0], "the sources: unchanged", r[1])
    if a.mode in ("console", "all"):
        log = CONSOLE_LOG.read_text() if CONSOLE_LOG.is_file() else ""
        r = judge_console(log)
        ok &= show(r[0], "the console job: the provider incident read, nothing pressed", r[1])
        hand = a.file if a.mode == "all" else a.handover
        if hand:
            r = judge_provider_line(Path(hand).expanduser())
            ok &= show(r[0], "the handover names the provider incident", r[1])
    print(f"m13 {a.mode}: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
