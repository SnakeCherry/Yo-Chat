# Verifying local voice actions

A reply should describe only what Yo Chat observed for this request. Approval lets an action proceed. An acknowledgement means the Mac accepted a command. Neither proves the user's goal. A timeout may mean the action is still running. Never repeat a mutation to obtain proof.

## What the local voice path can establish today

| Request | Evidence and limit |
| --- | --- |
| Open an app or control a named window | The registered app is active in Drive or running in Background. Window operations check the pinned window or app state. Closing a window does not prove the process quit. |
| Open a site or search | Drive checks the focused browser address, a populated document, a cleared busy flag and common error titles. Custom error pages can still evade detection. Background can acknowledge dispatch only. |
| Play or control YouTube | The player exposes progress, button state or seek position. A search address does not establish that a particular video played. |
| Set volume | The same default device reports the level. Muted output can still have a nonzero level. |
| Type | Owner Drive checks the expected whole value on the same focused nonsecure field. Unsupported fields, large values, formatting changes and delayed updates can go unconfirmed. |
| Find, highlight or click | Find can verify the query in the bar. A found control, highlight request or click acknowledgement cannot prove the resulting navigation. An explicit screen condition can be checked separately. |
| OCR links | When available, local page, window, tab and link tokens bind a fresh match to the destination. A click alone remains unconfirmed. |
| Copy, paste, undo and select all | Clipboard change count and selection, a changed field or a full selection. The clipboard payload is never read. |
| Browser shortcuts | Selected tab, address or vertical scroll position changes when exposed by Accessibility. |
| Downloads and playback | File identity and size after publication, or increasing time samples from the player. Neither proves media quality. |
| Compound requests | Supported chains require evidence at each step. Open and type requires the same editor window and a writable text area. Unsupported chains stop before dispatch. |

The local voice backend checks the server transcript against the required line before releasing action audio. A mismatch or oversized response can leave a caption without speech. This check trusts the speech server to synthesize its transcript. General conversation and other voice providers have separate paths.

## Limits to validate

- Local voice queues generated replies by turn and drops stale audio. It relies on the local server emitting ordered responses. Conversation filtering is heuristic. Chat audio can start at the first checked sentence while action audio waits for an exact match. It may suppress useful answers or miss unfamiliar claims.
- The Mac can omit Accessibility attributes. Missing evidence means an unconfirmed result. Link checks use process-local tokens and selected-tab identity when exposed. A page can still change between the last check and a click.
- The automatic open-and-type path accepts Notes, TextEdit and Pages. It does not create a new document or select a field. A missing text area stops insertion.
- Unsupported shortcuts, external helpers and general planner jobs do not have a universal completion check. No step is automatically repeated for lack of evidence.

## Release check

Use a disposable Mac profile with a test document. Run each supported action once successfully and once with its effect blocked. Include an offline browser, a declined close, a field that loses focus and a delayed response. Compare the audible reply and caption with the actual target. Count incorrect confirmations separately from unconfirmed successes and measure time to reply. Ship only with zero incorrect confirmations in this matrix.
