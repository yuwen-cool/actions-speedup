"""Run with python3 -m unittest discover in scripts/."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

import speedup
import test_times


NODE = """✔ first (12ms)
﹣ later (0.1ms) # reason
ℹ tests 2
ℹ suites 0
ℹ pass 1
ℹ fail 0
ℹ cancelled 0
ℹ skipped 1
ℹ todo 0
ℹ duration_ms 25
"""
XML = """<testsuites tests="2"><testsuite name="a" tests="2">
<testcase classname="C" name="ok" time="1.2"/>
<testcase classname="C" name="later"><skipped/></testcase>
</testsuite></testsuites>"""


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def report(self, data):
        p = self.root / "report"
        p.write_text(data, encoding="utf-8")
        return speedup.inventory(p)

    def run_cli(self, *args, code=0):
        cp = subprocess.run([sys.executable, str(Path(speedup.__file__)), *args],
                            cwd=self.root, capture_output=True, text=True)
        self.assertEqual(cp.returncode, code, cp.stderr + cp.stdout)
        return cp

    def measure(self, out, command, *opts, code=0, scenario="warm"):
        self.run_cli("measure", "--out", out, "--scenario", scenario, *opts,
                     "--", sys.executable, "-c", command, code=code)

    def test_node(self):
        report = self.report("\033[32m" + NODE + "\033[0m")
        self.assertEqual(report["counts"], {"pass": 1, "skipped": 1})
        self.assertEqual(report["issues"], [])
        for changed in (NODE.replace("later", "else"), NODE.replace("first", "later"),
                        NODE.replace("ℹ skipped 1", "ℹ skipped 0"), NODE.split("ℹ duration")[0],
                        NODE + NODE, "", "0.1s call tests/test.py::test"):
            self.assertFalse(speedup.compare_tests(report, self.report(changed))["inventory_match"])

    def test_nested(self):
        nested = ("▶ math\n  ✔ first (12ms)\n  ﹣ later (0.1ms)\n✔ math (20ms)\nℹ tests"
                  + NODE.split("ℹ tests")[1].replace("suites 0", "suites 1"))
        report = self.report(nested)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["timed"], 2)
        self.assertFalse(speedup.compare_tests(report, self.report(nested.replace("math", "unit")))["inventory_match"])

    def test_failure_recap(self):
        line = "✖ first (12ms)"
        bad = NODE.replace("✔", "✖").replace("pass 1", "pass 0").replace("fail 0", "fail 1")
        report = self.report(bad + "✖ failing tests:\n" + line)
        self.assertEqual(report["counts"]["fail"], 1)
        self.assertFalse(speedup.compare_tests(report, report)["inventory_match"])

    def test_todo_is_distinct(self):
        todo = NODE.replace("﹣ later", "✔ later").replace("# reason", "# TODO")
        todo = todo.replace("skipped 1", "skipped 0").replace("todo 0", "todo 1")
        self.assertEqual(self.report(todo)["issues"], [])
        self.assertEqual(self.report(todo)["counts"]["todo"], 1)
        xml = XML.replace("<skipped/>", '<skipped type="todo"/>')
        self.assertEqual(self.report(xml)["issues"], [])
        self.assertFalse(speedup.compare_tests(self.report(xml), self.report(XML))["inventory_match"])
        self.assertTrue(self.report('<testsuites><testcase name="a"/></testsuites>')["issues"])

    def test_junit(self):
        report = self.report(XML)
        self.assertTrue(speedup.compare_tests(report, report)["inventory_match"])
        for changed in (XML.replace('tests="2"', 'tests="3"'), XML.replace("<skipped/>", ""),
                        XML.replace("<skipped/>", "<error/>"), XML.replace('name="a"', 'name="b"'),
                        XML.replace("<skipped/>", "<flakyFailure/>")):
            self.assertFalse(speedup.compare_tests(report, self.report(changed))["inventory_match"])
        self.assertEqual(test_times.parse(self.root / "report")[0][-1], 1.2)

    def test_duplicate_status_and_count(self):
        a = self.report(XML.replace("later", "ok"))
        b = self.report(XML.replace("later", "ok").replace("<skipped/>", ""))
        self.assertFalse(speedup.compare_tests(a, b)["inventory_match"])
        self.assertEqual(len(b["cases"]), 2)

    def test_history(self):
        runs = [dict(task="gate", exit=c, queue_s=2, setup_s=1, work_s=t)
                for c, t in [(0, 10), (0, 12), (1, 1000), (None, 900), (69, 999)]]
        row, = speedup.history(map(json.dumps, runs), 100)
        self.assertEqual((row["runs"], row["ok"], row["median_s"], row["p90_s"]), (5, 2, 14, 15))
        self.assertTrue(row["must_reduce_overhead"])
        runs[0]["queue_s"] = -1
        with self.assertRaises(ValueError):
            list(speedup.history(map(json.dumps, runs), 100))

    def test_measure(self):
        cmd = "print(" + repr(NODE) + ")"
        self.measure("a", cmd)
        self.measure("b", cmd)
        self.run_cli("compare", "a", "b")
        self.measure("c", cmd + ";exit(69)", code=69)
        self.measure("d", cmd, scenario="cold")
        self.measure("e", "print('no tests')")
        for name in ("c", "d", "e"):
            self.run_cli("compare", "a", name, code=1)
        self.measure("f", "print('FAIL test');exit(1)", code=1)
        self.assertIsNotNone(json.loads((self.root / "f/run.json").read_text())["first_failure_hint_s"])

    def test_workspace_separation(self):
        a = "> @demo/a@1.0.0 test\n> node --test\n" + NODE
        b = a.replace("@demo/a", "@demo/b")
        both = self.report(a+b)
        self.assertEqual(both["issues"], [])
        self.assertEqual(both["counts"], {"pass": 2, "skipped": 2})
        self.assertTrue(speedup.compare_tests(both, self.report(b+a))["inventory_match"])
        for changed in (a+b.split("ℹ")[0], a+b.replace("later", "other"), a+a, a):
            self.assertFalse(speedup.compare_tests(both, self.report(changed))["inventory_match"])
        lines = "".join(f"[{p}] {line}\n" for line in NODE.splitlines() for p in ("a/ui","b/api"))
        scoped = self.report(lines)
        self.assertEqual(scoped["issues"], [])
        self.assertEqual(len(scoped["cases"]), 4)
        self.assertFalse(speedup.compare_tests(scoped, self.report(lines.replace("a/ui","b/api")))["inventory_match"])

    def test_tsc_requires_real_fault_and_matching_recovery(self):
        command = "from pathlib import Path;exec(Path('input').read_text())"
        fixture = self.root / 'input'
        for name, line in [('x',1), ('y',1), ('z',2)]:
            fixture.write_text(f"print('src/a.ts({line},5): error TS2322: wrong type'); exit(2)")
            self.measure(name, command, '--tsc', code=2)
        fixture.write_text('pass')
        self.measure('a',command,'--tsc')
        self.measure('b',command,'--tsc')
        self.run_cli('compare','a','b',code=1)
        self.run_cli('compare','a','b','--fault','x','y')
        for other in ('z','a'):
            self.run_cli('compare','a','b','--fault','x',other,code=1)
        evidence = json.loads((self.root/'x/run.json').read_text())
        self.assertIsNotNone(evidence["first_failure_hint_s"])
        self.assertEqual(len(evidence["quiet_periods"]),2)

    def test_parallel_floor_and_queue(self):
        data = [dict(task='ci', exit=code, queue_s=q, setup_s=1, work_s=12, suites_s=s)
                for code,q,s in [(0,0,{'a':11,'b':9}), (0,1,{'a':8,'b':8}), (1,112,{})]]
        row, = speedup.history(map(json.dumps,data),100)
        self.assertEqual(row["one_suite_only_floor_median_s"],10)
        self.assertEqual(row["unique_longest"],{"a":1})
        self.assertEqual(row["tied_longest"],1)
        self.assertEqual(row["all_queue_p90_s"],112)
        self.assertEqual(row["seconds_by_exit"]["1"],125)
        data[0]["suites_s"]["a"]=14
        with self.assertRaises(ValueError):
            list(speedup.history(map(json.dumps,data),100))

    def test_outputs(self):
        for out, data in [("a", "ok"), ("b", "ok"), ("c", "wrong")]:
            dest = "dist-" + out
            self.measure(out, f"import os;os.mkdir('{dest}');open('{dest}/out','w').write('{data}')",
                         "--artifacts", dest)
        self.run_cli("compare", "a", "b")
        self.run_cli("compare", "a", "c", code=1)
        self.measure("d", "pass", "--artifacts", "dist-a")
        self.run_cli("compare", "a", "d", code=1)
        self.measure("warm", "pass", "--artifacts", "dist-a", "--reference", "dist-b")
        self.run_cli("compare", "a", "warm")
        self.measure("stale", "pass", "--artifacts", "dist-a", "--reference", "dist-c")
        self.run_cli("compare", "a", "stale", code=1)
        self.measure("e", "pass", "--artifacts", "missing")
        self.run_cli("compare", "a", "e", code=1)
        (self.root / "dist-a/link").symlink_to(self.root / "dist-b/out")
        with self.assertRaises(ValueError):
            speedup.manifest(self.root / "dist-a")

    def test_junit_file(self):
        self.measure("a", f"open('a.xml','w').write({XML!r})", "--junit", "a.xml")
        self.measure("b", "pass", "--junit", "a.xml", code=1)
        self.measure("c", "pass", "--junit", "missing.xml")
        self.run_cli("compare", "a", "c", code=1)

    def test_probe_distinguishes_faults_controls_and_shared_failures(self):
        def xml(*failed):
            cases = ''.join(f'<testcase name="{name}">' +
                            ('<failure/>' if name in failed else '') + '</testcase>'
                            for name in ('fast', 'ui', 'source', 'other'))
            return f'<testsuite tests="4">{cases}</testsuite>'
        for name, body in [('base', xml()), ('bug', xml('fast', 'ui')), ('miss', xml()),
                           ('format', xml('source')), ('second', xml('ui'))]:
            (self.root / name).write_text(body)
        args = ('probe', 'base', '--fault', 'bug')
        out = json.loads(self.run_cli(*args).stdout)
        self.assertEqual([key[-1] for key in out['observations'][0]['cases']], ['fast', 'ui'])
        out = json.loads(self.run_cli(*args, '--fault', 'second', '--fault', 'miss',
                                      '--control', 'format', code=1).stdout)
        self.assertEqual(out['faults_without_failure'], ['miss'])
        self.assertEqual(out['controls_with_failure'], ['format'])
        self.assertEqual(out['never_failed'], 1)
        self.assertEqual(len(out['observations']), 3)
        self.assertEqual(out['observations'][2]['failures_on'], [['fault', 'bug'], ['fault', 'second']])

    def test_probe_node_skip_and_recap(self):
        bad = NODE.replace("✔", "✖").replace("pass 1", "pass 0").replace("fail 0", "fail 1")
        for name, body in [('base', NODE), ('bad', bad + "✖ failing tests:\n✖ first (12ms)")]:
            (self.root / name).write_text(body)
        out = json.loads(self.run_cli("probe", "base", "--fault", "bad").stdout)
        self.assertEqual(out["excluded_skips_todos"], 1)
        self.assertEqual(out["observations"][0]["cases"][0][-1], "first")
        self.run_cli("probe", "bad", "--fault", "base", code=1)
        self.run_cli("probe", "base", "--fault", "./base", code=2)

    def test_probe_rejects_ambiguous_evidence(self):
        base = self.root / "base.xml"
        other = self.root / "other.xml"
        base.write_text(XML)
        for body in [XML.replace("later", "ok"), XML.replace("later", "renamed"),
                     XML.replace("<skipped/>", ""), XML.replace("<skipped/>", "<error/>"),
                     XML.replace('tests="2"', 'tests="1"'), XML.replace('<skipped/>', '<rerunFailure/>')]:
            other.write_text(body)
            with self.assertRaises(ValueError):
                speedup.probe(base, [other], [])
