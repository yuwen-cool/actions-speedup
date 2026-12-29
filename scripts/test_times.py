#!/usr/bin/env python3
"""Per-test durations from JUnit XML, plain logs or Actions logs that already print them.

    gh run view <id> --repo owner/name --log > run.log     # writes a local file
    test_times.py run.log [more.log ...] [--top 20]

Reads Go (`--- PASS: TestX (1.23s)`), node:test (`✔ name (12.3ms)`), pytest
(`1.23s call path::test`) and Jest/Vitest verbose (`✓ name (123 ms)`) lines. Groups by the
job and step that printed them, and by npm workspace in the order npm ran them. Give it several runs: one run mixes a fast or slow machine with the code.

A sum of test times close to the step's wall time suggests the tests ran one at a time; it
does not prove it, since parent tests include their children and setup is not timed.
"""
import argparse
import math
import re
import statistics
from collections import Counter, defaultdict

LINE = re.compile(r"^(?P<job>[^\t]*)\t(?P<step>[^\t]*)\t(?P<ts>\S+Z) (?P<txt>.*)$")
PATTERNS = [
    (re.compile(r"^\s*--- (?:PASS|FAIL): (\S+) \(([\d.]+)s\)"), 1.0),
    (re.compile(r"^\s*[✓√×] (.+?) \(?([\d.]+) ?ms\)?$"), 0.001),
    (re.compile(r"^([\d.]+)s (?:call|setup|teardown)\s+(\S+)"), None),  # pytest: time first
]
WORKSPACE = re.compile(r"^> (?:(@?[\w./-]+)@\S+ )?([\w:.-]+)$")


ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
NODE = re.compile(r"^\s*([✔✖﹣⚠]) (.+) \((\d+(?:\.\d+)?)ms\)(?: #.*)?$")
SUMMARY = re.compile(r"^ℹ (tests|pass|fail|skipped|cancelled|todo) (\d+)$")
STATUS = {"✔": "pass", "✖": "fail", "﹣": "skipped", "⚠": "todo"}


def junit(path):
    """Return cases and consistency warnings. Accept only explicit success/skip/failure semantics."""
    import xml.etree.ElementTree as ET
    # Node emits the run totals as XML comments for top-level cases.
    comments = {}
    parser = ET.iterparse(path, events=("comment", "end"))
    for event, elem in parser:
        if event == "comment":
            m = SUMMARY.fullmatch("ℹ " + elem.text.strip())
            if m:
                comments[m[1]] = int(m[2])
    root = parser.root
    for elem in root.iter():
        elem.tag = elem.tag.split("}")[-1]
    problems, cases = [], []
    if root.tag not in ("testsuite", "testsuites"):
        raise ValueError("expected a JUnit testsuite or testsuites")

    def visit(suite, parents):
        labels = parents + [suite.get("name", "")]
        first = len(cases)
        for case in suite:
            if case.tag in ("testsuite", "testsuites"):
                visit(case, labels)
            elif case.tag == "testcase":
                identity = labels + [case.get("file", ""), case.get("classname", ""), case.get("name", "")]
                flags = [c.tag for c in case if c.tag in ("skipped", "failure", "error")]
                if (not identity[-1].strip() or len(flags) > 1 or
                        case.get("status", "run") not in ("run", "passed") or
                        any(c.tag not in ("failure", "error", "skipped", "system-out",
                                         "system-err", "properties") for c in case)):
                    problems.append("ambiguous or unsupported JUnit case")
                status = {"failure": "fail", "error": "error", "skipped": "skipped"}.get(
                    flags[0] if flags else "", "pass")
                if status == "skipped" and case.find("skipped").get("type") == "todo":
                    status = "todo"
                seconds = float(case.get("time", "0"))
                if not math.isfinite(seconds) or seconds < 0:
                    raise ValueError("invalid JUnit duration")
                cases.append((tuple(identity), status, seconds if "time" in case.attrib else None))
            elif case.tag not in ("properties", "system-out", "system-err"):
                problems.append("unsupported JUnit suite element")
        counts = Counter(s for _, s, _ in cases[first:])
        for key, count in (("tests", len(cases)-first), ("failures", counts["fail"]),
                           ("errors", counts["error"]), ("skipped", counts["skipped"] + counts["todo"])):
            if key in suite.attrib and int(suite.get(key)) != count:
                problems.append("JUnit total mismatch: " + key)
    visit(root, [])
    if comments:
        counts = Counter(s for _, s, _ in cases)
        expected = {k: counts[k] for k in ("pass", "fail", "skipped", "todo", "cancelled")}
        if comments != dict(expected, tests=len(cases)):
            problems.append("JUnit comment totals inconsistent")
    elif "tests" not in root.attrib:
        if any(s.find("testcase") is not None and "tests" not in s.attrib for s in root.iter()):
            problems.append("JUnit test totals missing")
    return cases, problems


def read_report(path):
    """Timed rows are leads. Only complete Node spec or JUnit reports can supply an inventory."""
    with open(path, "rb") as f:
        xml = str(path).lower().endswith(".xml") or f.read(512).lstrip().startswith(b"<testsuite")
    if xml:
        cases, problems = junit(path)
        rows = [("JUnit", " / ".join(filter(None, ident[:-1])), ident[-1], sec)
                for ident, _, sec in cases if sec is not None]
        return rows, cases, problems

    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [ANSI.sub("", line.rstrip("\r\n")) for line in f]
    # A workspace must have its own summary. Never combine counters across workspaces.
    scopes = defaultdict(list)
    current = ""
    workspaces = any(line.startswith("> ") and (" --workspaces" in line or " -ws" in line)
                     for line in lines)
    workspaces = workspaces or sum(bool(header and header[1]) for header in
                                   map(WORKSPACE.fullmatch, lines)) > 1
    for line in lines:
        if workspaces and (header := WORKSPACE.fullmatch(line)) and header[1]:
            current = header[1] + " " + header[2]
        prefix = re.match(r"^\[([@\w./:-]+)\][ \t](.*)$", line)
        if prefix and re.match(r"^\s*(?:[▶✔✖﹣⚠✓√×ℹ] |--- (?:PASS|FAIL): |[\d.]+s )", prefix[2]):
            scopes[(current, prefix[1])].append(prefix[2])
        else:
            scopes[(current, "")].append(line)
    if len(scopes) == 1 and ("", "") in scopes:
        return parse_lines(lines)
    rows, cases, problems = [], [], []
    for (workspace, prefix), part in scopes.items():
        timed, tests, warnings = parse_lines(part)
        if not timed and not tests and not any(SUMMARY.match(line) for line in part):
            if workspace and any(line.startswith("> ") and " --workspaces" not in line
                                 and " -ws" not in line and not WORKSPACE.fullmatch(line)
                                 for line in part) and not any(w == workspace and p for w,p in scopes):
                problems.append("workspace without a complete report: " + workspace)
            continue
        label = " ".join(filter(None, [workspace, prefix]))
        rows.extend((job, label or group, name, sec) for job, group, name, sec in timed)
        cases.extend(((workspace, prefix, *identity), status, sec) for identity, status, sec in tests)
        problems.extend(warnings)
    return rows, cases, sorted(set(problems))


def parse_lines(lines):
    rows, cases, problems = [], [], []
    totals, states, appendix = {}, {}, set()
    finished, suites = 0, 0
    parents, containers = defaultdict(list), set()
    for raw in lines:
        m = LINE.match(raw)
        job, step, txt = (m["job"], m["step"], m["txt"]) if m else ("local", "run", raw)
        key = (job, step)
        if txt.startswith("✖ failing tests:"):
            appendix.add(key)
            continue
        if key in appendix:
            if not txt.startswith("> "):
                continue
            appendix.remove(key)
        outer, seg, label, pending = states.get(key, (None, 0, "", None))
        w = WORKSPACE.match(txt)
        if w:
            states[key] = outer, seg, label, (w[1] or "", w[2])
            continue
        if pending and txt.startswith("> "):
            pkg, script = pending
            if "--workspaces" in txt or " -ws" in txt:
                outer, seg, label = script, 0, ""
            elif script == outer:
                seg += 1
                label = pkg or txt[2:50]
            states[key] = outer, seg, label, None
            continue
        group = f"{outer} #{seg} {label}".strip() if outer and seg else step
        if re.fullmatch(r"ℹ suites \d+", txt):
            suites = int(txt.split()[-1])
            continue
        if txt.lstrip().startswith("▶ "):
            parents[key].append((len(txt)-len(txt.lstrip()), txt.lstrip()[2:]))
            continue
        summary = SUMMARY.match(txt)
        if summary:
            if summary[1] in totals:
                problems.append("multiple Node reports: supply one run per file")
            totals[summary[1]] = int(summary[2])
            continue
        if re.fullmatch(r"ℹ duration_ms [\d.]+", txt):
            finished += 1
            continue
        node = NODE.match(txt)
        if node:
            name, sec = node[2], float(node[3]) / 1000
            stack = parents[key]
            indent = len(txt)-len(txt.lstrip())
            if stack and indent == stack[-1][0]:
                if stack.pop()[1] != name:
                    problems.append("ambiguous Node hierarchy")
                containers.add(len(cases))
            status = "todo" if re.search(r"ms\) # TODO\b", txt) else STATUS[node[1]]
            cases.append(((job, step, group, *(n for _, n in stack), name), status, sec))
            rows.append((job, group, name, sec))
            continue
        for pat, scale in PATTERNS:
            t = pat.match(txt)
            if t:
                name, d = (t[2], float(t[1])) if scale is None else (t[1], float(t[2])*scale)
                rows.append((job, group, name, d))
                problems.append("timing lines only: use a complete JUnit report")
                break
    if any(parents.values()):
        problems.append("incomplete Node hierarchy")
    if suites:
        if len(containers) == suites and len(rows) == len(cases):
            cases = [case for i, case in enumerate(cases) if i not in containers]
            rows = [row for i, row in enumerate(rows) if i not in containers]
        else:
            problems.append("ambiguous Node suites and subtests: use JUnit")
    counts = Counter(s for _, s, _ in cases)
    expected = {s: counts[s] for s in ("pass", "fail", "skipped", "cancelled", "todo")}
    expected["tests"] = len(cases)
    if finished != 1 or totals != expected:
        problems.append("missing or inconsistent Node summary")
    return rows, cases, sorted(set(problems))


def parse(path):
    return read_report(path)[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()

    per_test = defaultdict(list)       # (job, group, test) -> one duration per log
    per_group = defaultdict(lambda: defaultdict(float))
    for i, path in enumerate(a.logs):
        for job, group, name, d in parse(path):
            per_test[(job, group, name)].append(d)
            per_group[(job, group)][i] += d
    if not per_test:
        raise SystemExit("no per-test timing lines recognised; the test runner may need a "
                         "verbose or durations flag in CI")

    print(f"{len(a.logs)} log(s), {len(per_test)} distinct tests\n")
    print("| job | group | tests | sum of test time per run (median) | min | max |")
    print("|---|---|---|---|---|---|")
    group_counts = Counter(k[:2] for k in per_test)
    for (job, group), by_log in sorted(per_group.items(),
                                       key=lambda kv: -statistics.median(kv[1].values())):
        v = list(by_log.values())
        n = group_counts[(job, group)]
        print(f"| {job} | {group} | {n} | {statistics.median(v):.0f}s | {min(v):.0f}s | "
              f"{max(v):.0f}s |")

    meds = {k: statistics.median(v) for k, v in per_test.items()}
    total = sum(meds.values())
    ranked = sorted(meds.items(), key=lambda kv: -kv[1])
    top = sum(d for _, d in ranked[:a.top])
    buckets = defaultdict(int)
    for d in meds.values():
        buckets["<1s" if d < 1 else "1-5s" if d < 5 else "5-20s" if d < 20 else ">20s"] += 1
    print(f"\nSum of medians {total:.0f}s; slowest {a.top} are {top:.0f}s "
          f"({100 * top / total if total else 0:.0f}%); distribution {dict(buckets)}\n")
    print(f"Slowest {a.top} (median, [min-max] across logs):")
    for (job, group, name), d in ranked[:a.top]:
        v = per_test[(job, group, name)]
        steady = " steady" if len(v) > 2 and d > 1 and (max(v) - min(v)) / d < 0.1 else ""
        print(f"- {d:7.1f}s [{min(v):.1f}-{max(v):.1f}]{steady}  {group} | {name[:110]}")
    print("\n`steady`: nearly the same on every supplied run. Look for a real "
          "sleep, timeout or retry backoff.")


if __name__ == "__main__":
    main()
