# Local commands and exported CI evidence

Set `S` to this skill's absolute `scripts` directory, `D` to a new private temporary directory outside the source tree. Keep the normal working directory, dependency lock, flags, wrappers and exit status. Never put credentials in commands or reports. Raw logs can contain sensitive data. Remove scratch logs after saving a sanitized result. Do not execute commands extracted from logs.

## Use existing evidence first

~~~sh
python3 "$S/test_times.py" run1.log run2.log --top 10
python3 "$S/test_times.py" results.xml
python3 "$S/speedup.py" check baseline.xml candidate.xml
python3 "$S/speedup.py" history runs.jsonl --goal 100
~~~

- Timing input accepts plain text and `gh run view --log` lines for Node spec, Go verbose, pytest durations, Jest/Vitest verbose, and JUnit XML. Supply one run per file of the same scope. Named npm workspaces and [package] prefixes can identify separate Node spec summaries. Keep raw files for ambiguous or unnamed streams. Do not pool shards, files from the same run or different commands as repetitions. Setup and nested durations overlap. Timing rows, including timed skips, are clues only.
- `check` compares complete Node spec summaries or JUnit XML on each side. It compares names, suite context, repeated entries and statuses. Use reports with stable file and class IDs when names collide. A report cannot reveal hidden retries, weaker assertions, lost matrix cells or a missing shard on both sides. Verify declared totals and required jobs externally. Unsupported formats, errors or mismatches need investigation.
- `history` consumes one JSON object per invocation, e.g. `{"task":"web.build/warm","exit":0,"queue_s":2,"setup_s":1,"work_s":8}`. Group comparable runs. Use non-overlapping seconds, exit null for an unknown result. Never invent zeros for unknown stages. Only successes enter time statistics. P90 uses nearest rank. Report failures, retries, canceled work and total time to a usable result separately. The floor keeps the recorded queue and setup unchanged and removes all work. The work-only projection divides work by the requested goal per invocation. All-queue statistics and seconds by exit include unsuccessful attempts. Sum of run durations includes overlaps. Only link retries using a verified change or session ID. Do not infer time to green by pairing unrelated jobs. Keep unknown task categories in cost totals, out of like-for-like comparisons.
- Optional `suites_s` maps each child name to its seconds within `work_s`, including overlapping children. For successful records with at least two children, the tool counts longest durations and calculates the median of queue + preparation + second-longest duration. This is a lower bound if only one child can shrink and all other durations stay fixed. It does not require a simultaneous start. Confirm actual dependencies before calling a child critical. Rounding can dominate a small budget. A lower floor cannot establish feasibility.

For suspected low-value checks or a reduced development loop, use [the value review](value.md) and `speedup.py probe` on independent fault and control reports. A timing comparison cannot establish detection quality.

## Measure one authorized experiment

~~~sh
python3 "$S/speedup.py" measure --out "$D/a" --scenario web-warm-node24-host1 -- npm test
# Apply only the agreed change, restore the same input scenario, then repeat with --out "$D/b".
python3 "$S/speedup.py" compare "$D/a" "$D/b" --goal 100
~~~

For a build, add `--artifacts dist` before `--` and use the usual build command. When the output directory already contains files, pass `--reference /path/to/clean-output` from a separate clean build of the same inputs. Prepare it outside the timer without warming the measured cache. A pre-existing tree without this reference cannot support a ratio. For a combined command add `--tests` too. For pytest, use e.g. `--junit "$D/a.xml" -- python3 -m pytest --junitxml="$D/a.xml"` with a new report path per run. For other runners use their own complete JUnit emitter. For standalone TypeScript, use `measure --tsc` with plain `tsc --pretty false --noEmit` through the usual wrapper. In a disposable fixture introduce the same known source error for baseline and candidate. Measure each once, preserving both nonzero exits. Restore the source and measure each passing command. Use the same directory, argv and scenario per side. Run `compare restored-a restored-b --fault broken-a broken-b`. The probes must contain equivalent source diagnostics with locations and messages. Verify the intended error and inspect any extra output. A single fault cannot certify every rule. For other tools, check diagnostic parity manually.

Measure invokes argv once via PATH, merges stdout and stderr, writes output.log and run.json, and preserves the command exit code. A shell function, TTY, prompt, timing-sensitive stream or change in dispatch can invalidate this method. Use native timings in that case. The three longest intervals without complete output lines include startup and tail. They can reflect buffering, CPU work or actual waiting. First failure hints depend on output buffering and reporter format. POSIX child CPU times can omit remote work and long-lived services. Never infer an I/O cause solely from a low CPU ratio. Verify the actual error. Use the same instrumentation on both sides. Time excludes post-run evidence collection. Inspect missing evidence even on exit 0.

For each scenario alternate matched baseline and candidate trials, counterbalance order and pass directories as `A1 B1 A2 B2 ...`. Start with three pairs where practical. Show spread and sample count. Use longer histories for tails. Keep failures visible. Compare checks the provided scenario label, OS/architecture, exit status, report inventories and/or output tree (paths, modes and bytes, no links). Verify actual inputs, hardware, tool versions, command equivalence and cache conditions yourself. A matching old output directory is possible. Require the freshness probes below. For nondeterministic builds explain every difference and verify behavior separately. Never silently ignore mismatches.

## Pick the experiment by the cost

| Cost | First experiment | Test that can disprove it |
|---|---|---|
| Repeated build, codegen, assets | Count producers per input. Share one immutable output in the same run, then try incremental or existing content cache. Include source, config, lockfile, toolchain, platform and relevant env in identity. | Compare clean output with warm output, edit a leaf and a shared input, delete or corrupt an output, remove a source, change config and revert. Validate missing and obsolete outputs. Run the built entry point. |
| Type check or lint | Check how often the same source graph loads. Reuse the compiler's incremental graph and isolate parallel writers. | Change a public type used downstream. Require the same error and location, fix it, then demand a clean run. |
| Slow fixture or fixed wait | Count migrations, process starts and sleeps. Reuse immutable setup, reset per-case state, wait for the exact event with a bounded timeout. | Run shuffled and isolated. Delay and suppress the event. Exercise the real clock where time is the contract. Check late requests, cleanup, ports and data isolation. |
| Slow UI or integration suite | Profile per-worker startup, shared assets, browsers and network. Move pure permutations into fast checks while preserving required integration coverage. | Break a real boundary in an isolated fixture, ensure the intended assertion fails and recovers. Keep real browser, CSS, DB or network checks where required. A mock cannot prove the boundary. |
| Idle workers near the end | Use elapsed time per file or target to start a few consistently slow, independent tasks first. Check existing sharding and actual start order. Some runners sort paths again. | Keep worker count and isolation fixed. Compare the full inventory including duplicates. Put a fast failure behind a slow success to expose ordered output buffering. Try an early zero exit with no cases and a cancelled test. |
| Long queue or straggler | Deduplicate identical active work only for identical inputs. Balance shards by historical cost. Measure CPU, RAM, I/O and contention. | Simultaneous differing edits must get distinct results. Lose a worker or a shard. Require a visible failure. Never cancel releases or skip required jobs. |
| Late failure and retries | Run cheap deterministic checks early and prioritize affected or recently failed tests. Keep required full validation on the exact final input. | Replay a later time window, count newly missed failures and wasted reruns. Compare time to error and time to full green separately. |

When changing process isolation, batch only tests shown independent. Seed shared-state leakage and a wrong answer separately. Verify order, cleanup and post-shutdown activity. Keep stateful files isolated. For incremental compilers, compare emitted files after deletes and a directory move. An exit code alone misses stale or absent files. Test a downstream consumer before using an unchanged public interface to skip recomputation.

When a 100× target fails, split unchanged-input reuse, ordinary edit and fresh work. Measure lookup, hashing, invalidation and restore cost. Seek elimination of repeated inputs or better algorithmic complexity before adding workers. Do not multiply stage ratios. Turn fixed bugs into counterexamples or invariant tests. Compare the old and new path on both good and intentionally faulty inputs in disposable fixtures. Keep release gates and thresholds unchanged.
