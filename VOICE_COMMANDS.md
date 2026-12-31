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

## Send to phone

Say “send to phone” or “send this to my phone”. Yo Chat sends the Finder selection, or the file open in the front window, using `localsend-cli`. Put your phone’s LocalSend name (or IP address) in `local/config/phone.txt`, and keep LocalSend open on the phone. This needs Drive or Background mode.
