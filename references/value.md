# Which checks earn their cost?

Use this when a check seems redundant, slow, brittle, or too frequent. Start with the decision it protects. A suite can be both too expensive and blind to an important failure.

## Follow one operation

Pick a frequent edit, a costly retry or a release requirement. Trace the real entry point down to the consuming step. Include implicit hooks, generated inputs, fixtures, environment and cleanup. For each suspect occurrence record:

- **Contract** — observable failure, affected user or consumer, configuration and state. Identify where this must be caught.
- **Work** — who invokes it, on which inputs, how often, preparation versus assertion cost, what waits for it. Count repeats across processes and retries.
- **Evidence** — a concrete defect this occurrence catches, other detectors and any unique boundary. Distinguish an independent oracle from a second call to the same implementation.

Follow the most expensive or consequential uncertainty first. With no timings, a historical bug or a credible false positive is enough to start a quality review. Label missing cost evidence. Never rank tests by deletion potential from names, identical code, line coverage, age or a long green streak.

## Try to disprove redundancy

Use existing regressions or saved reports first. For authorized experiments, run a passing baseline, change one input or behavior in a disposable fixture, then restore and verify. Keep the tests fixed during each probe. Use realistic faults and harmless edits separately. Verify the faulty path was reached and observe the wrong result independently. A crash in setup, a hidden retry, an unrelated timeout or a broken compiler cannot establish that a test detected its target.

| Suspected waste | Discriminating experiment | Decision |
|---|---|---|
| Source snapshots or literal matches | Change only formatting while preserving the output. Then break an actual value or call while leaving the expected text present. | Prefer observing the value at the consumer. Preserve text checks where text, layout or source policy is the contract. |
| Similar checks in multiple layers | Break the shared rule, then break only the adapter, serialization, persisted state or rendered result. Repeat per distinct platform or configuration. | Keep independent detectors. Move pure permutations down only if the boundary cases remain covered. |
| Many scenarios repeat a long setup | Time setup apart from negative cases. Cross one common failure with a different state. Try isolated and reordered execution. | Share immutable preparation first. Keep state isolated. Preserve interactions and each distinct side effect. |
| Repeated build, generator, type check or package step | Compare effective inputs and outputs. Break a shared input, remove a source, then run a downstream consumer from the actual packaged output. | Reuse one verified result only when equivalent. A different target, flag, install hook, timestamp policy or consumer may require separate work. |
| Supposedly obsolete check | Trace supported versions, prior regressions, compatibility obligations, external consumers and required gates. | Retire only with evidence the contract ended or a verified replacement and scope to make the change. Otherwise keep and flag uncertainty. |

### Optional offline comparison

For complete JUnit XML or Node spec reports from one scope, use the same reporter and stable IDs. Set S to the skill's scripts directory. Each flag takes one report and may repeat.

~~~sh
python3 "$S/speedup.py" probe passing.xml --fault wrong-total.xml --fault bad-render.xml --control reformat.xml
~~~

Read failures_on as observed failures on the named variants. A group shares a pattern on **these inputs only**. Try a fault that separates its members. A single failure suggests a unique detector worth protecting. never_failed counts passing cases that did not fail in the supplied sample. It gives no reason to delete them. Investigate controls_with_failure and faults_without_failure. A fault run with failures can still miss its intended target. If a test computes its own receipt, URL or manifest, check whether it ever calls the production renderer, router or packager. Changing the real consumer should break a test claiming to verify it. Inspect the actual diagnostics, process exits, freshness, expected tests and matrix outside this tool.

Exit zero means every supplied fault report contains some failure and no supplied control fails. It cannot approve a change. An alert or unusable evidence returns nonzero. Missing, renamed, duplicated or ambiguously parsed cases, changed skips or errors require inspection. Stable skipped/todo cases are excluded. Use native reports or manual case-by-case comparison for unsupported formats, partial runs and fail-fast output. For a changed inventory, probe each version against **its own baseline** and map old contracts to replacements. Keep ordinary inventory checks strict.

## Change the least work that solves the problem

- **Same check, wrong moment.** Run affected and last-failing checks first during iteration. Prefer existing dependency graphs and selectors. Include generated code, configuration, toolchain, fixtures, reverse dependencies and platform differences. Broaden when dependencies are uncertain. Replay proposed selections against a separate window of full runs, including failures. Record misses, unknowns and time to first useful error. Roll back on a missed required failure. Keep the full required run on final inputs.
- **Same result requested twice.** Before caching, measure eligible repeats, publication and restore costs. Include validation, transfer and eviction. Test success → forced failure → ordinary retry and concurrent refresh. A newer failed, cancelled or unfinished result must not be masked by an older success. Check the actual artifact and its provenance as well as the status.
- **Different tests, same protection.** Prefer sharing work over removing cases. Where consolidation is authorized, record old → new checks, run historical faults and distinguishing controls on both, and check thresholds, isolation and required matrix. Report changed scope explicitly. Keep the original path if parity is uncertain. An inventory mismatch remains a mismatch.
- **New review or regression.** Ask what breaks uniquely and where the cheapest reliable observer lives. Extend an existing case or fixture where appropriate. Add integration work where the boundary itself can fail. Avoid adding a permanent service or mandatory gate for speculative savings.

## Apply this to another toolchain

Start with the native command, its authoritative list of targets and its evidence of completion. Map its events to invocation, inputs, result and consumer. For a code generator this might mean editing a schema, checking the generated client and compiling a caller. For a migration it might mean applying it to a disposable previous schema and reading existing rows through the updated service. Respect local requirements for real services and release runs. Use the existing report and timing readers where possible. Add a reader only for recurring formats with stable identity and reliable completion signals. Test it against incomplete evidence as well as good and faulty runs.

Return the most useful decision first. For each recommendation give the protected outcome, evidence or counterexample, reversible change, measurable benefit and rollback condition. State what was not tested. Sum of durations is work, not wall time saved.
