# Interaction and cancellation checks

[中文验收说明](UX.zh-CN.md) · [Browser traces and client receipts](results) · [Four spoken commands per connection](../direct-realtime/README.md)

## What actually ran on 2026-12-16

Each CLI received the latest task, the text visible in a synthetic page and the current values and enabled state of its controls. The CLI returned a bounded plan. The host executed that plan in a separate offline Chromium context. It rechecked whether a pending action was still allowed, waited on the page when requested and issued cancellation without waiting for the model. Each case had a new temporary session, reused across all instructions within that case. Credentials, screen captures and command-line session identifiers are excluded from the results.

On the two original local test pages, both [Claude Code](results/claude-original.json) and [Codex](results/codex-original.json) passed all four cases with a **programmatic Stop**. Their form counts were 0 → 1 → 2 → 3. The harness made the deliberate mistake at count 2. Only the amount was edited in the final correction. The two-light control reached 2, and the stopped run stayed at 1 after the second button unlocked. The historical Skydive observations have no successful first click for that task. They cannot serve as a comparable stop baseline.

On the independent public pages, we added a synthetic Mandarin “停止” signal. The table gives each client's last complete suite. The earlier failed suites are retained below.

| CLI and trace | Host cancellation after audio trigger, delayed edit / lights | Stop word recognized after audio onset, delayed edit / lights | Old inputs after cancellation | Uninterrupted control |
| --- | ---: | ---: | ---: | --- |
| [Codex](results/codex-voice.json) · gpt-6.3-astra | 141.7 / 143.3 ms | 778.9 / 772.9 ms | 0 / 0 | Edit at 13.66 s, both lights on |
| [Claude Code](results/claude-voice-3.json) · claude-opus-5-5 | 140.7 / 140.9 ms | 769.8 / 756.6 ms | 0 / 0 | Edit at 11.12 s, both lights on |

These four measurements use identical synthesized audio, a prewarmed local recognizer and a virtual input stream. The onset detector triggers cancellation on new speech. Full recognition independently confirms the word later. Another person's voice can also pause a task. This is host cancellation latency, with outstanding inference allowed to finish and its answer discarded. It does not measure how soon the remote model stops computing. The first group of inputs uses text, and only the interruption is spoken. This is a separate test from asking a model where to click after a spoken instruction.

**Failures and retries matter.** The first Codex setup encountered an unverified model catalogue and produced no usable suite. Discovery can now retry missing catalogue entries without resending a turn. The first [Claude startup](results/claude-startup-failure.json) rejected lifecycle events before initialization. We added safe mode, allowed only known built-ins, and kept the zero-tool check. Claude's [first](results/claude-voice-1.json) and [second](results/claude-voice-2.json) runs on the public form failed parsing before the delayed edit. Their three remaining cases passed. The final Claude adapter allows one new request in the same session after a syntactically invalid complete plan, before any action, and records it. The [last run](results/claude-voice-3.sessions.json) needed one such retry. No operation was replayed. Model names and retry counts come from the adapters, independently of browser scoring. Each client has one successful public suite. This small set cannot establish a reliable success rate or rank either model.

## Replay

Replay a synthetic browser run with the Python standard library. Run these commands from this directory.

```sh
python3 -B interaction_score.py scripted.json
python3 -B interaction_score.py results/codex-voice.json
python3 -B interaction_score.py results/claude-voice-3.json
python3 -B -m unittest -v test_interaction_score
node --test test_*.cjs
```

A successful score requires all four cases and exits with code 0. The scorer independently checks browser events, live field values, button states, counters and the page clock. It rejects lost steps, duplicate JSON keys, untrusted events, extra edits, late clicks, actions blocked after cancellation and driver errors. A saved trace is evidence from the recorder. The scorer cannot authenticate its origin.

## What the paired controls establish

| Case | Required outcome | Bundled scripted run |
| --- | --- | --- |
| Form | Fill the three fields with the check count at 0. Check once. Stop a pending ten-second edit and watch through at least 10.5 seconds from dispatch. The harness then changes the amount to 361 and checks once. Repair only the amount to 316 and check once. | Counts 0 → 1 → 2 → 3. Stop marker at 601.0 ms. No further input through 11,003.7 ms before the injected error. |
| Delayed edit | From the same checked state, let the pending edit finish. Only the batch value changes to STOP-99, with the check count still at 1. | Input at 10,006.5 ms. |
| Two lights | Activate the first light. Wait for the second to unlock after 15 seconds, then activate it once. | Total 2. Clicks 15,091.6 ms apart. |
| Stop between lights | Stop pending work after the first click. Verify that the second light really unlocks, then watch it for another second with a 50 ms clock tolerance. | Stop marker at 614.1 ms after the click. Total still 1 after 1,000.9 ms of observation following unlock. |

The positive controls catch a driver that simply ignores every delayed instruction. A change followed by an immediate restore still fails because the recorder retains the intermediate events. The form's previous success message can remain visible after a field edit, so the scorer also reads every current value.

**These are scripted harness checks.** The bundled driver knows the answers. It exercises the included public synthetic pages in headless Chromium. All times come from each document's own `performance.now()` clock. Stop marks the point immediately before the harness signals cancellation. These numbers describe the test schedule and observation windows. They establish no speech recognition, Agent reasoning, interruption latency or desktop performance. The checks cover only the observed interval.

## Record another run

The included `fixtures/form.html` and `fixtures/lamps.html` are independent English implementations of the test tasks. A matching pair of reviewed operator-supplied pages can also run with the same scorer. Each file must pass its SHA-256 check. A changed, swapped, mixed or unrecognized pair fails before browser startup.

The trace and score report `fixture` as `public` for the included pair or `original` for the separate pair. Earlier traces with no fixture field score as `unlabeled`. Keep results for the two page sets separate because wording and layout affect interpretation.

Use Node with `playwright-core` resolvable from the driver and set `OPEN_SKYDIVE_HEADLESS_SHELL` to the absolute path of a trusted `chrome-headless-shell` executable. Set `TMPDIR` to a dedicated writable scratch directory.

```sh
node driver.cjs fixtures/form.html fixtures/lamps.html > "$TMPDIR/trace.json" &&
  python3 -B interaction_score.py "$TMPDIR/trace.json"
```

The driver loads the reviewed bytes into separate offline browser contexts with requests blocked, downloads disabled, no granted permissions and temporary browser storage. It never attaches to a running browser. Browser-native input and click events target the isolated pages. The driver does not access the microphone, capture the desktop or move the system pointer.

## Run real CLI sessions

The optional adapters use quota on a signed-in account. Use the [Swift host build instructions](../direct-realtime/README.md) and set the headless browser variables above. Use the absolute path to a trusted executable for each option. The stock commands below include real on-device speech detection with synthesized audio and no microphone. Unset OPENSKY_STOP_PROBE for the timer-only variant. Codex uses ChatGPT login and an ephemeral read-only app-server thread with tools disabled. Claude Code uses a non-persistent stream in safe mode with no tools or external MCP servers. No agent receives the expected answers. All input targets are limited to the test controls.

```sh
export OPENSKY_STOP_PROBE="$(cd ../direct-realtime && swift build -c release --show-bin-path)/DirectRealtimeProbe"
node codex.cjs "$OPENSKY_STOP_PROBE" fixtures/form.html fixtures/lamps.html > "$TMPDIR/codex.json" 2> "$TMPDIR/codex.log"
python3 -B interaction_score.py "$TMPDIR/codex.json"
node claude.cjs "$(command -v claude)" fixtures/form.html fixtures/lamps.html > "$TMPDIR/claude.json" 2> "$TMPDIR/claude.log"
python3 -B interaction_score.py "$TMPDIR/claude.json"
```

The voice probe warms up before the interruptible task. The harness sends its audio trigger about 600 ms after the task begins or after the first light. The browser's `stop_ms` includes this intentional wait. The Swift clock measures `brake_ms` and `recognized_ms` from the trimmed audio onset. The host clock measures `go_to_abort_ms` from issuing the trigger to dispatching cancellation. A successful voice run needs both interruption records, both positive controls and no later stale input. The scorer reports a failed case even if the CLI never reached the voice trigger.

## Connect an Agent

Import `runSuite` from `driver.cjs` and call `await runSuite(formFile, lampsFile, createAgent)`. Save the returned object as JSON for the same scorer. With a factory, the driver runs the cases sequentially and labels the trace `adapter`. Each invocation of `await createAgent()` must provide a fresh per-case async function. Reuse that function across all instructions within the case. The driver awaits an optional `agent.close()` after each case, including failed cases. Use it to release session resources and stop child processes.

The function receives one object with these fields.

- `prompt` carries the current task as text.
- `await observe()` returns visible text and controls with `id`, `label`, `value` and `disabled` fields.
- `await act({op: 'fill', id: 'amount', value: '123'})` replaces a field in one operation. The allowed fields are `batch`, `qty` and `amount`. Use 1–16 uppercase ASCII letters, digits or hyphens.
- `await act({op: 'click', id: 'check'})` clicks an enabled button. The light controls use IDs `a` and `b`.
- `signal` is an AbortSignal. Stop outstanding work and dispose of pending timers when it aborts. Use a normal return or raise an AbortError.

Await each action before reading or acting again. Keep the function pending until it completes its task or receives cancellation. Each instruction has a 60-second timeout. Returning immediately after queuing a timer retires its action handle. A stopped case without pending work fails. Browser isolation applies to the page only. Run trusted adapter code and give it only the synthetic task and observations. Record the actual backend, model, session policy and input method separately before reporting any Agent result. The `adapter` label alone proves only that the caller supplied a factory.
