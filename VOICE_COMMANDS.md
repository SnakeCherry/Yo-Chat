# Everyday commands for Yo Chat

Hold the talk keys, or enable hands-free and start with “Yo Chat”. Try “Yo Chat, pull up GPT”. During the follow-up window you can simply say “start a new chat”.

| Where | Things to say |
|---|---|
| Apps | “Fire up Clawd” · “Switch over to Kitty” · “Close Claude” · “Open VS Code” |
| Sites | “Take me to Blackboard” · “Show me my inbox” · “Open the browser” |
| Timed breaks | “Open Reels” opens Instagram · “Open TikTok” opens TikTok. Each starts a fresh five-minute timer in the top right. Drag it to move it or click × to dismiss. The chime leaves Firefox open. |
| Windows | “Snap left” · “Centre this window” · “Move this to the other monitor” · “Hide everything else” |
| Browser | “Give me a fresh tab” · “One tab right” · “Bring that tab back” · “Copy this link” · “Reload without cache” |
| Finder | “Show my downloads” · “Go up a folder” · “Preview this file” · “Show file info” · “Make a folder” |
| Editing | “Highlight everything” · “Grab that” · “Paste without formatting” · “Undo my last change” · “Save my work” |
| Local music | “Play Waka Waka” · “Put on Boys Don’t Cry” · “Shuffle my music” · “What’s playing?” · “Start this song again” |
| Sound | “Set volume to 35 percent” · “A little quieter” · “A bit more” · “Mute the sound” |
| YouTube in Firefox | “Download this song” for MP3 · “Save this video” for MP4 |
| Conversation | “Actually I meant Claude” · “Thanks” · “That’s all” |
| Pending confirmation | “Yep” · “Please do” · “Go ahead” · “Not now” · “Nah” · “Cancel” |

Try combining independent requests with “Open Claude and play The Cure”. Keep dictation separate. “Type open Code” types the words. “Open Code” launches Claude. Use “Open code editor” for Visual Studio Code.

Shortcuts depend on the frontmost app, its selection and macOS permissions. Some actions ask first. Check the displayed target before answering. Anyone near the microphone can answer while the confirmation listener is active. “Thanks” acknowledges a result and does not approve a prompt.

## Local screen commands

In the Mac assistant, use Drive or Background with Accessibility and screen sharing active.
Try these with push-to-talk or say “Yo Chat” first. You can leave Live and Spark disconnected.

| What to say | What to check |
|---|---|
| “Find the gear next to my profile” | A brief circle marks the gear. Nothing is clicked. |
| “Click the button in the top right” | It clicks only if that quarter contains one visible button. |
| “Find the second link” | It counts visible links by centre position, top to bottom and then left to right. |
| “Wait until Continue is enabled then click Continue” | The click waits for Accessibility to report an enabled control. |
| “Click Next then wait for Finish then click Finish” | After navigation it checks the new screen and looks up Finish again. |
| “Wait until Uploading disappears” | It needs two complete observations without Uploading in the same app. |

Use up to three steps joined by “then”. Say the exact control name in a sequence.
Each wait allows five seconds. After a click the next target needs a changed frame
within three seconds of starting that check. A changed frame alone cannot prove that
navigation succeeded. Use an explicit wait for the expected destination.

Ordinals run from first to fifth. “Search result” counts only links explicitly labelled
as search results. Try “find” before clicking. An incomplete control list, a risky
action, a missing unique match or a change of app can stop a command. Earlier clicks
remain in effect. Recognised local commands stop without asking a model to retry.
Free-form instructions outside this grammar still use the existing assistant routes.

## Teach it a phrase

Choose **Settings → Voice → Open command vocabulary**. Edit a file in `local/config/vocabulary/` and save it. Changes apply on the next request. The running app keeps the last valid vocabulary if an edit fails validation.

| File | What to change |
|---|---|
| `misheard.json` | Add app spellings such as “Clowd” under Claude. These match whole targets. |
| `actions.json` | Change app verbs, window controls, Finder or editing phrases. |
| `browser.json` | Add tab, search or navigation phrases. |
| `media.json` | Change playback, volume or download phrases. |
| `corrections.json` | Adjust polite openings, connectors, corrections and feedback. |
| `confirmations.json` | Keep replies short and unambiguous. Yes, no and cancel retain their meanings. |

For example, append “park this” to the existing list in `actions.json`. Keep the surrounding entries.

```json
{
  "hide this": ["hide this window", "hide the current app", "park this"]
}
```

Each list replaces the defaults for its key. Omitted keys use built-in defaults. Use literal phrases and existing keys. For `open {target}`, add only the verb, such as “bring out”. No regular expressions or shell commands are needed. For personal apps, folders, websites and fixed phrases, use `local/config/aliases.json`. Check that file too if a nickname already has a meaning.
