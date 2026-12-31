# Verifying local voice actions

A reply should describe only what Yo Chat observed for this request. Approval lets an action proceed. An acknowledgement means the Mac accepted a command. Neither proves the user's goal. A timeout may mean the action is still running. Never repeat a mutation to obtain proof.

## What the local voice path can establish today

| Request | Evidence and limit |
| --- | --- |
| Open an app or control a named window | The registered app is active in Drive or running in Background. Window operations check the pinned window or app state. Closing a window does not prove the process quit. |
| Open a site or search | Drive checks the browser address. A matching address can still show an error page. Background can acknowledge dispatch only. |
| Play or control YouTube | The player exposes progress, button state or seek position. A search address does not establish that a particular video played. |
| Set volume | The same default device reports the level. Muted output can still have a nonzero level. |
| Type | Owner Drive checks the expected whole value on the same focused nonsecure field. Unsupported fields, large values, formatting changes and delayed updates can go unconfirmed. |
| Find, highlight or click | Find can verify the query in the bar. A found control, highlight request or click acknowledgement cannot prove the resulting navigation. An explicit screen condition can be checked separately. |
| Other shortcuts, helper jobs and sequences | No general completion claim. A final step or a planner caption cannot prove the whole request. |

The local voice backend checks the server transcript against the required line before releasing action audio. A mismatch or oversized response can leave a caption without speech. This check trusts the speech server to synthesize its transcript. General conversation and other voice providers have separate paths.

## Work in priority order

1. **P0 — Keep missed commands out of conversation.** Test indirect requests, corrections, mixed questions and commands, and commands in supported languages. Route uncertain action requests to clarification. Let normal questions such as “How does gravity work?” stay conversational. Prevent ungrounded promises and completion claims in general speech and planner captions. Use direct synthesis of approved result text where available. Require zero false completions in a replay set with audio, transcript and actual command traces.
2. **P0 — Handle slow and interrupted work.** Carry a turn ID through the command, evidence and audio stream. Separate dispatch failure from missing evidence. Keep listening during longer video actions. Deliver at most one final update for the same active request. Test late replies after Stop, focus changes, denied approval and a newer request. Log only action category, elapsed time, evidence source and outcome. Exclude URLs, titles, text and audio.
3. **P1 — Verify browser and OCR outcomes.** Pin the tab, window and matched link before acting. Check the requested destination, document readiness and error state after navigation. Compare tab identity, scroll offset or selected control for shortcuts. Test duplicate YouTube title prefixes, a blocked click, a redirect and an unchanged page. Ask for a choice when multiple items match.
4. **P1 — Cover editing, files and media.** Compare selection and pasteboard change count locally for copy, field changes for paste and undo, final file identity and completion for downloads, and playback progress for other players. Test a locked field, unchanged clipboard, partial download and stalled player. Never read secure text or send clipboard contents for verification.
5. **P2 — Verify compound goals.** Give each required step a testable outcome before dispatch. Track partial completion, stop on failed prerequisites and check the final requested state. Test “open Notes and type hello” with either step failing. Report only the verified portion. Never retry a click, send, purchase or deletion automatically.

## Release check

Use a disposable Mac profile with a test document. Run each supported action once successfully and once with its effect blocked. Include an offline browser, a declined close, a field that loses focus and a delayed response. Compare the audible reply and caption with the actual target. Count incorrect confirmations separately from unconfirmed successes and measure time to reply. Ship only with zero incorrect confirmations in this matrix.
