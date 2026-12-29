#!/usr/bin/env python3
"""Offline evidence for build and test experiments. No discovery or automatic reruns."""
import argparse
import hashlib
import heapq
import json
import math
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from test_times import ANSI, read_report


def manifest(root):
    """Fingerprint regular files, modes and layout. Never follow output links."""
    result = {}
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected a real output directory")
    def raise_error(error):
        raise error
    for base, dirs, files in os.walk(root, onerror=raise_error):
        for name in dirs + files:
            p = Path(base) / name
            if p.is_symlink() or not (p.is_file() or p.is_dir()):
                raise ValueError("unsupported output entry: " + str(p))
            digest = hashlib.sha256()
            if p.is_file():
                with p.open("rb") as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        digest.update(chunk)
            result[p.relative_to(root).as_posix()] = [p.stat().st_mode,
                                                      digest.hexdigest() if p.is_file() else None]
    if not any(d for _, d in result.values()):
        raise ValueError("empty output")
    return result


def inventory(path):
    rows, cases, issues = read_report(path)
    counts = Counter(s for _, s, _ in cases)
    if not counts["pass"] or counts["fail"] or counts["error"] or counts["cancelled"]:
        issues.append("no passes or unsuccessful tests")
    if any("\ufffd" in part for ident, _, _ in cases for part in ident):
        issues.append("lossy decoding")
    return dict(timed=len(rows), counts=counts, cases=sorted([list(k), s] for k, s, _ in cases),
                issues=sorted(set(issues)))


def compare_tests(left, right):
    def bag(report):
        return Counter((tuple(k), status) for k, status in report["cases"])
    a, b = bag(left), bag(right)
    info = {"before": left["counts"], "after": right["counts"],
            "removed": list((a-b).elements())[:5], "added": list((b-a).elements())[:5],
            "issues": left["issues"] + right["issues"]}
    info["inventory_match"] = bool(a and a == b and not info["issues"])
    return info


def probe(baseline, faults, controls):
    """Describe which passing cases failed on supplied variants. Never execute a variant."""
    def load(path):
        _, cases, issues = read_report(path)
        statuses = {key: status for key, status, _ in cases}
        if issues:
            raise ValueError(f"{path}: {', '.join(issues)}")
        if len(statuses) != len(cases) or any("\ufffd" in part for k in statuses for part in k):
            raise ValueError(f"{path}: need unique, lossless test IDs")
        if set(statuses.values()) - {"pass", "fail", "skipped", "todo"}:
            raise ValueError(f"{path}: error or unsupported status")
        return statuses

    original = load(baseline)
    if "pass" not in original.values() or "fail" in original.values():
        raise ValueError("need a passing baseline")
    active = {key for key, state in original.items() if state == "pass"}
    patterns = defaultdict(list)
    missed, noisy = [], []
    for kind, paths in (("fault", faults), ("control", controls)):
        for path in paths:
            current = load(path)
            if current.keys() != original.keys() or any(
                    current[key] != original[key] and not (key in active and current[key] == "fail")
                    for key in original):
                raise ValueError(f"{path}: changed test inventory or skip/todo status")
            failed = [key for key, state in current.items() if state == "fail"]
            if kind == "fault" and not failed:
                missed.append(str(path))
            if kind == "control" and failed:
                noisy.append(str(path))
            for key in failed:
                patterns[key].append((kind, str(path)))

    groups = defaultdict(list)
    for key, changes in sorted(patterns.items()):
        groups[tuple(changes)].append(key)
    return dict(baseline_passes=len(active), excluded_skips_todos=len(original)-len(active),
                never_failed=len(active)-len(patterns), faults_without_failure=missed,
                controls_with_failure=noisy,
                observations=[dict(failures_on=changes, cases=ids) for changes, ids in groups.items()])


def measure(args):
    cmd = args.command
    if cmd[:1] == ["--"]:
        cmd = cmd[1:]
    if not cmd:
        raise ValueError("supply -- COMMAND [ARG...]")
    if args.junit and os.path.lexists(args.junit):
        raise ValueError("use a new JUnit path for each run")
    if args.tsc and (args.junit or args.tests or args.artifacts):
        raise ValueError("--tsc is for a standalone type check")
    out = args.out.resolve()
    if args.artifacts and args.artifacts.resolve() in [out, *out.parents]:
        raise ValueError("keep evidence outside measured artifacts")
    preexisting = args.artifacts and args.artifacts.is_dir() and any(args.artifacts.iterdir())
    if args.reference:
        if not args.artifacts:
            raise ValueError("--reference requires --artifacts")
        if (args.reference.resolve() in [args.artifacts.resolve(), *args.artifacts.resolve().parents]
                or args.artifacts.resolve() in args.reference.resolve().parents):
            raise ValueError("use an independent clean reference")
        reference = manifest(args.reference)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    log = out / "output.log"
    run = dict(scenario=args.scenario, machine=[platform.system(), platform.machine()],
               program=Path(cmd[0]).name, first_failure_hint_s=None, issues=[])
    if args.tsc:
        run["tsc"] = []
        run["command_id"] = hashlib.sha256(os.fsencode(os.getcwd()) + b"\0" +
                                          b"\0".join(map(os.fsencode, cmd))).hexdigest()
    cpu = os.times()
    gaps = []
    start = last = time.monotonic()

    def output_gap(end, after_line):
        nonlocal last
        heapq.heappush(gaps, (end - last, last - start, after_line))
        if len(gaps) > 3:
            heapq.heappop(gaps)
        last = end

    line_count = 0
    with log.open("xb") as f, subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                              stderr=subprocess.STDOUT) as child:
        with child.stdout:
            for line in child.stdout:
                output_gap(time.monotonic(), line_count)
                line_count += 1
                if args.tsc or run["first_failure_hint_s"] is None:
                    text = ANSI.sub("", line.decode(errors="replace")).strip()
                    error = re.search(r"\berror TS\d+:", text)
                    if args.tsc and error:
                        run["tsc"].append(text)
                    if run["first_failure_hint_s"] is None and (error or re.match(
                            r"(✖ |FAIL(?:ED)?\s|--- FAIL: |× |error: )", text)):
                        run["first_failure_hint_s"] = last - start
                f.write(line)
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
        run["exit"] = child.wait()
    stop = time.monotonic()
    output_gap(stop, line_count)
    run["wall_s"] = stop - start
    run["quiet_periods"] = [dict(seconds=d, start_s=s, after_line=i)
                            for d, s, i in sorted(gaps, reverse=True)]
    if os.name == "posix":
        end_cpu = os.times()
        run["child_user_s"] = end_cpu.children_user - cpu.children_user
        run["child_system_s"] = end_cpu.children_system - cpu.children_system
    try:
        if args.tsc:
            if run["exit"] == 0 and run["tsc"]:
                run["issues"].append("zero exit despite diagnostics")
        elif args.junit or not args.artifacts or args.tests:
            if args.junit and (args.junit.is_symlink() or not args.junit.is_file()):
                raise ValueError("missing or linked JUnit file")
            run["tests"] = inventory(args.junit or log)
            run["issues"].extend(run["tests"]["issues"])
        if args.artifacts:
            run["artifacts"] = manifest(args.artifacts)
            if preexisting and not args.reference:
                run["issues"].append("existing output requires a separate fresh --reference")
            if args.reference and reference != run["artifacts"]:
                run["issues"].append("differs from clean reference")
    except (OSError, ValueError, ET.ParseError) as e:
        run["issues"].append(str(e))
    (out / "run.json").write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in run.items() if k not in ("tests", "artifacts", "tsc", "command_id")}),
          file=sys.stderr)
    return run["exit"] if run["exit"] >= 0 else 128 - run["exit"]


def check_tsc_fault(runs, fault):
    """Require a known failing edit on both paths and the same commands on restored inputs."""
    if not fault:
        return "type checks require --fault BAD_BEFORE BAD_AFTER"
    bad = [json.loads((d / "run.json").read_text(encoding="utf-8")) for d in fault]
    for i, probe in enumerate(bad):
        if probe["exit"] not in (1, 2) or probe["issues"] or not probe.get("tsc"):
            return "missing failing TypeScript diagnostic"
        if not any(re.search(r"\(\d+,\d+\): error TS\d+:", line) for line in probe["tsc"]):
            return "expected a source diagnostic with file and location"
        for run in runs[i::2]:
            if (run.get("tsc") != [] or not probe.get("command_id") or
                    any(run[k] != probe[k] for k in ("command_id", "machine", "scenario"))):
                return "restored check and fault probe differ in scope or command"
    if sorted(bad[0]["tsc"]) != sorted(bad[1]["tsc"]):
        return "fault diagnostics differ"


def compare(dirs, goal, fault=None):
    runs = [json.loads((d / "run.json").read_text(encoding="utf-8")) for d in dirs]
    base = runs[0]
    errors = []
    if any("tsc" in run for run in runs):
        issue = check_tsc_fault(runs, fault)
        if issue:
            errors.append(issue)
    elif fault:
        errors.append("--fault applies to --tsc runs only")
    for i, run in enumerate(runs):
        if run["exit"] != 0 or run["issues"]:
            errors.append([i, run["exit"], run["issues"]])
        if not math.isfinite(run["wall_s"]) or run["wall_s"] <= 0:
            errors.append([i, "invalid time"])
        for key in ("scenario", "machine"):
            if run[key] != base[key]:
                errors.append([i, key + " changed"])
        if "tests" in base or "tests" in run:
            if "tests" not in base or "tests" not in run:
                errors.append([i, "missing tests"])
            else:
                delta = compare_tests(base["tests"], run["tests"])
                if not delta["inventory_match"]:
                    errors.append([i, delta])
        if "artifacts" in base or "artifacts" in run:
            a, b = base.get("artifacts", {}), run.get("artifacts", {})
            if not a or a != b:
                errors.append([i, "output mismatch", sorted(k for k in a.keys() | b.keys()
                                                            if a.get(k) != b.get(k))[:5]])
        elif "tests" not in run and "tsc" not in run:
            errors.append([i, "missing evidence"])
    if errors:
        return {"comparable": False, "issues": errors[:6]}
    samples = [[r["wall_s"] for r in part] for part in (runs[::2], runs[1::2])]
    before, after = map(statistics.median, samples)
    return dict(comparable=True, pairs=len(runs)//2, before_median_s=before, after_median_s=after,
                observed_ratio=before/after, target_s=before/goal,
                before_range_s=[min(samples[0]), max(samples[0])],
                after_range_s=[min(samples[1]), max(samples[1])],
                scope="sample only; check inputs, environment, freshness and behavioral controls separately")


def history(lines, goal):
    """One JSON object per invocation. Components are disjoint wall intervals."""
    groups = defaultdict(list)
    def duration(value):
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    for line in lines:
        r = json.loads(line)
        if not isinstance(r["task"], str) or not r["task"].strip() or (r["exit"] is not None and type(r["exit"]) is not int):
            raise ValueError("invalid task or exit")
        values = [r[k] for k in ("queue_s", "setup_s", "work_s")]
        if not all(map(duration, values)):
            raise ValueError("invalid seconds")
        suites = r.get("suites_s", {})
        if not isinstance(suites, dict) or any(not k or not duration(v) or v > values[2]
                                               for k, v in suites.items()):
            raise ValueError("suite durations must fit inside work_s")
        groups[r["task"]].append((r["exit"], values, suites))
    if not groups:
        raise ValueError("empty history")
    for task, rows in sorted(groups.items()):
        ok = [v for code, v, _ in rows if code == 0]
        queues = sorted(v[0] for _, v, _ in rows)
        per_exit = Counter()
        for code, v, _ in rows:
            per_exit[str(code)] += sum(v)
        result = dict(task=task, runs=len(rows), exits=Counter(str(row[0]) for row in rows),
                      ok=len(ok), seconds_by_exit=per_exit, total_run_s=sum(per_exit.values()),
                      all_queue_s=sum(queues), all_queue_mean_s=statistics.mean(queues),
                      all_queue_p90_s=queues[math.ceil(.9 * len(rows))-1],
                      all_queue_max_s=max(queues))
        measured = [(v, suites) for code, v, suites in rows if code == 0 and len(suites) > 1]
        if measured:
            # Even if the longest suite disappears, the runner must finish the second longest.
            floors, leaders = [], Counter()
            for (q, prep, _), suites in measured:
                first, second = sorted(suites.values(), reverse=True)[:2]
                winners = [k for k, v in suites.items() if v == first]
                if len(winners) == 1:
                    leaders[winners[0]] += 1
                floors.append(q + prep + second)
            result.update(suite_samples=len(measured), unique_longest=leaders,
                          tied_longest=len(measured)-sum(leaders.values()),
                          one_suite_only_floor_median_s=statistics.median(floors))
        if ok:
            times = sorted(map(sum, ok))
            med = statistics.median(times)
            overhead = statistics.median(q+s for q, s, _ in ok)
            result.update(median_s=med, p90_s=times[math.ceil(.9*len(times))-1],
                          queue_median_s=statistics.median(q for q, _, _ in ok),
                          setup_median_s=statistics.median(s for _, s, _ in ok),
                          work_median_s=statistics.median(w for _, _, w in ok),
                          target_s=med/goal, unchanged_queue_setup_floor_s=overhead,
                          work_only_projection_s=statistics.median(q+s+w/goal for q, s, w in ok),
                          must_reduce_overhead=overhead > med/goal)
        yield result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(required=True, dest="mode")
    check = sub.add_parser("check", help="compare two test inventories only")
    check.add_argument("reports", type=Path, nargs=2)
    probes = sub.add_parser("probe", help="map test failures on faults and behavior-preserving controls")
    probes.add_argument("baseline", type=Path)
    probes.add_argument("--fault", type=Path, action="append", required=True, help="repeat per known fault")
    probes.add_argument("--control", type=Path, action="append", default=[], help="repeat per neutral change")
    run = sub.add_parser("measure", help="capture one authorized command, preserve its exit code")
    run.add_argument("--out", required=True, type=Path)
    run.add_argument("--scenario", required=True, help="task + inputs + toolchain + machine + cache state")
    run.add_argument("--junit", type=Path)
    run.add_argument("--tsc", action="store_true", help="standalone TypeScript --pretty false diagnostics")
    run.add_argument("--tests", action="store_true", help="also check tests when collecting outputs")
    run.add_argument("--artifacts", type=Path)
    run.add_argument("--reference", type=Path, help="fresh independent output from the same inputs")
    run.add_argument("command", nargs=argparse.REMAINDER)
    diff = sub.add_parser("compare", help="alternating BEFORE AFTER directories, one or more pairs")
    diff.add_argument("--fault", type=Path, nargs=2, metavar=("BAD_BEFORE", "BAD_AFTER"))
    diff.add_argument("dirs", type=Path, nargs="+")
    hist = sub.add_parser("history", help="JSONL: task, exit, queue_s, setup_s, work_s")
    hist.add_argument("file", type=argparse.FileType("r", encoding="utf-8"))
    for p in (diff, hist):
        p.add_argument("--goal", type=float, default=100)
    args = ap.parse_args()
    if args.mode == "measure":
        return measure(args)
    if args.mode == "probe":
        paths = [args.baseline, *args.fault, *args.control]
        if len({path.resolve() for path in paths}) != len(paths):
            ap.error("supply a separate report for each run")
        info = probe(args.baseline, args.fault, args.control)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return int(bool(info["faults_without_failure"] or info["controls_with_failure"]))
    if args.mode == "check":
        info = compare_tests(*(inventory(path) for path in args.reports))
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return int(not info["inventory_match"])
    if not math.isfinite(args.goal) or args.goal <= 0:
        ap.error("goal must be positive")
    if args.mode == "history":
        for result in history(args.file, args.goal):
            print(json.dumps(result, ensure_ascii=False))
        return 0
    if len(args.dirs) % 2:
        ap.error("supply BEFORE AFTER pairs")
    result = compare(args.dirs, args.goal, args.fault)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(not result["comparable"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as error:
        sys.exit("invalid input: " + str(error))
