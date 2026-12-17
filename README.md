# Freefall alias experiment

Run from this directory with Python 3.10+ and no third-party packages.

    python3 -m unittest
    python3 bench.py ../freefall/local/config
    python3 bench.py ../freefall/scripts/assistant-defaults

The first block of results.txt uses the personal configuration, the second uses shipped defaults. The benchmark reads two JSON files once, builds an index, checks expected commands, warms up once, then times 20 shuffled passes with perf_counter_ns. Reported examples are manually transcribed regressions from earlier troubleshooting, not independent audio samples. Grammar coverage is synthetic and weighted equally by spelling. Negative tests check that no command is returned. Uncertain tests additionally require clarification. The benchmark assumes the current Freefall vocabulary. Revisit expectations if aliases change.

## Boundary

Engine.load(directory).resolve(transcript) returns a Result. Use only trusted, already validated Freefall configuration. This prototype does not validate phrase targets or URLs. It returns command text without executing it. Keep the downstream instant command validator, context checks, and safety gate. Do not recursively expand returned text.

- match gives an exact configured phrase or a known open target. Website and folder names still need downstream resolution.
- clarify gives up to three unranked suggestions. Ask locally before proceeding. No automatic spelling or phonetic correction.
- pass leaves the original input untouched for other handlers. It does not authorise a remote request.

Optional object_aliases maps existing target names to lists of additional spoken names. To try UniNotes in a private fixture, include Obsidian in applications.json and add an Obsidian entry with ["uni notes", "uninotes", "university notes"] under applications in aliases.json. This opens the app only. The unit tests use an in-memory fixture.

Before integration, compare both routers on the same held-out transcripts in a dry run. Count wrong targets, clarifications, and remaining planner requests separately. Test wake-word boundaries, dictation, and modifier handling with the host router. Keep unsupported modifiers intact. No live service, model, microphone, or app is required for this experiment.

## Offline shadow replay

Run from this folder with the adjacent checkout's Python environment.

    ../freefall/.venv/bin/python -B -m unittest
    ../freefall/.venv/bin/python -B shadow.py

This reads local Freefall history and timing logs and imports the checkout's router. It disables router timing writes and the local classifier, supplies no screen or foreground app, and never invokes the executor or planner. The replay stops at the route decision. A Spark label means fallback, not proof of a network call. Unknown open destinations are marked review. The script prints destination names and relative times, without copying raw titles.

Pair a transcription timing with a unique routing decision within 50 ms, then a unique task start within 50 ms of routing. Reject reused records. The history clock starts in 2001. Task titles may already reflect cleaning, prefix removal or expansion. Slower and unrecorded requests can be missed. Request IDs would be preferable for future comparisons.

### 17 December replay

See shadow-results.txt. Eleven pairs from thirteen voice events, with eight distinct normalized titles. Voice-to-task deltas were 1.19–15.53 ms. All nine historical Spark tasks ended stopped. The two historical native opens completed. The recorded native dispatch durations were 32.4 and 34.7 ms. These are not end-to-end speech latencies.

The current checkout at 3523c15 with personal config already routes seven of the nine historical fallbacks locally. Running the original lab engine first adds no native matches. The extra trial splits a capitalized merged Open token only for a configured canonical destination with matching capitalization. It recovers one further native route and requests clarification for the unknown suffix in the other. Exact existing phrases still win. The trial was designed after seeing these examples and is not a held-out evaluation.

Both local-first columns send matches back through the same deterministic router and pass unsupported input to that router unchanged. Local clarification is simulated. Neither the intended destination nor successful execution can be inferred from a local route. All examples concern opening destinations. No model, live app or user-facing latency comparison was run.

## Phases 1 and 2 in isolation

Run from this directory using the adjacent environment. Neither command starts a service.

    ../freefall/.venv/bin/python -B -m unittest
    ../freefall/.venv/bin/python -B measure.py

The original engine and shadow trial are retained for comparison. See phase-results.txt for the instrumented run. The personal configuration is read at runtime. The synthetic expectations are specific to the current aliases.

### Local session contract

Create one realtime.Session(realtime.Policy(engine)) and one metrics.Timing per voice session. Feed final utterances in order through timing.route(session, text, context, speech_end). Context must identify the current user, focus and configuration generation. Replace the session on configuration changes. Speech end is optional and must share the monotonic clock with the timing adapter. No transcript is stored by the timing adapter.

- A match returns command text and a one-use ticket. Before any future dispatch, validate the exact destination through the host's safety checks and claim the ticket with session.claim(reply, current_context). Recheck reply.cancelled in the worker. The lab performs no OS actions. Cancellation cannot undo effects already dispatched.
- A clarification provides a prompt. Reply with a name, a numbered choice (first, second, third), yes for one suggestion, or no. Choices expire after eight seconds and are dropped on context change or interruption. No aliases are learned.
- Stop or session.interrupt() invalidates the active ticket. Wire the host kill switch independently. Pass preserves unsupported requests for host handling. It grants no permission to call a model.
- Mark visible only after actual UI paint and verified only after independent action verification, via timing.mark(reply.id, stage). timing.summary() returns counts and p95 milliseconds. Ready means feedback text exists in memory. Unobserved stages remain absent. Metrics are bounded and local.

### What the benchmark measures

651 synthetic inputs, 40 shuffled passes, plus 1,000 stop trials against outstanding tickets. The original column measures bare Engine.resolve. The new column includes session handling and timing overhead. The test mix favours newly supported grammar and deliberately includes 149 inputs to leave alone and 10 to clarify. It measures coverage of these fixtures, not the frequency of real user requests. Baseline and new code run sequentially on the same inputs. No artificial network or model delay is added.

The historical replay measures the new policy plus downstream dry routing on the paired tasks described above. No direct Spark calls are made by either version. The native count excludes clarifications. Treat the replay as regression coverage only. The historical transcription timer excludes some audio processing and cannot establish speech-end-to-paint latency. Live promotion still requires fresh sessions, target labels, visible acknowledgement and verified effects as described in PLAN.md.

## Live passive run

Open **Shadow Report.command** to read the current sample, or run `../freefall/.venv/bin/python -B live.py`. The observer runs inside the owner-connected Freefall Spark build. It needs no watcher or second microphone. Its frozen resolver lives under freefall/src/freefall/assistant/shadow100. The host only consumes an opaque request identifier for timing. Shadow decisions cannot dispatch or supply input to the live router.

While local/logs/shadow100/armed exists, the next 100 accepted owner voice commands with timings enabled are sampled across app restarts. Wake-only, empty, rejected, stop and typed requests are excluded. A voice command can still be declined, queued, fail or have no terminal event. At 100 the observer renames armed to complete. Removing or renaming armed pauses collection. Keep the existing timings.jsonl until the report is read. Only opaque IDs, time estimates, mode and resolution categories are added by the observer. Existing Freefall history and its logging policies are unchanged.

End of speech is the last 20 ms PCM frame above -45 dBFS relative to recording closure. Background noise, transport and scheduling can bias it. Progress draw is an AppKit drawing callback on the first instrumented post-recognition progress pill that draws, not display scanout. It excludes earlier transcribing indicators. Hidden or skipped draws are reported as missing. Terminal is the server's recorded task outcome, not visual verification of the target app. The shadow computation is synchronous and its internal time is reported. A frozen resolver can disagree with current routing. A match is not proof of correctness or avoidable inference.

Spark model_turn records are linked by request ID. Count recorded attempts, responses with headers/text or a completed stream, and distinct commands separately. A routed task without provider evidence is unresolved. Failed calls before headers do not establish remote inference. A crash before a provider finishes can omit an attempt. Read the final report again after the last command settles. The run does not contact any extra model, grant permissions or execute actions twice.
