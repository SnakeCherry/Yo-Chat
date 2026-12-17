# Real-time Mac control after the first replay

The current deterministic router already accounts for seven of the nine historical Spark routes. The original lab engine adds zero on this sample. The merged-word experiment adds one local target and one clarification. All 11 paired tasks concern opening destinations. A native route says nothing about whether the intended window appeared.

## 1. Protect target selection first

- Preserve exact shortcuts before interpreting merged speech. Test OpenCode (configured as Claude), OpenClaude (Claude), OpenCord (ask), OpenAI (product name), lowercase variants, wake prefixes, dictation, negations and multi-step commands. The trial depends on capitalisation and misses prefixed variants. Prefer a reviewed spelling for OpenClaude over splitting arbitrary product names.
- Keep ambiguous requests local. Offer a short choice, accept a correction or cancel, and expire it on timeout or context change. Never silently remember a guess. Keep stop available during every stage.
- Validate the resolved target once through Freefall's safety checks. Guard against a second alias expansion changing the destination. An unknown app or unsupported modifier must retain its original meaning. Test the complete fallback chain since a lab pass can still reach Spark.

## 2. Establish a fair baseline

- After coordinating with the active Freefall work, compare both resolvers on the same final transcript before rewriting. Use a request ID across recognition, routing, model invocation, dispatch and outcome. The current 50 ms timestamp join can omit slow requests. History titles may already have been rewritten. Track missing and busy requests separately.
- Keep aggregate timings and route reasons locally by default. Use an opt-in, short-lived labelled set for target accuracy. Freeze config and versions, separate repeated phrases from unique requests and hold out new sessions. Keep the two merged examples as regression tests.
- Record actual planner starts and local classifier availability. Replay disables Qwen and omits foreground context. Report correct first-action rate, wrong targets, clarification rate, unresolved requests and Spark use separately. A clarification only counts as completion after the user gets the intended result.

## 3. Measure perceived speed and roll out gradually

- Start in observation mode with no second executor. Collect at least 100 new routine requests across several sessions plus explicit negative tests. Review every disagreement. Require zero observed wrong actions and no loss of correct first actions before enabling reviewed app shortcuts behind a reversible switch.
- Proposed p95 goals for warm shortcuts are under 10 ms for routing and under 300 ms from end of speech to visible acknowledgement. Measure time to verified effect separately for warm and cold launches. Break out silence detection, transcription, queuing, dispatch and app readiness. Never announce completion before verification.
- Cancel stale work on stop or focus change. Test rapid repeats, unavailable apps, locked screen and a busy planner. Revert to the existing router on a wrong action.

## 4. Expand one capability at a time

Start with focused-window minimise and full screen. Capture the window identity, recheck focus immediately before acting and verify its resulting state. Next add display placement with disconnected-display tests, then player-specific controls and Picture-in-Picture. Give each capability explicit supported verbs, targets, prerequisites and a local failure response. Reserve the planner for requests requiring reasoning across steps.
