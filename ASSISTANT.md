# Freefall on Apple Silicon

Open **local/YoChat.app** in Finder. The app starts Qwen in the background when installed and enabled. **app/build/YoChat.app** is a shortcut to this same bundle. macOS may ask for microphone, screen recording or Accessibility access for the ad-hoc signed build.

Use push-to-talk (Control-Space by default), speak and release. Choose **Drive** to bring the app forward. Background deliberately avoids stealing focus. Private mode only allows actions inside the shared application. Dry-run and Guide never launch anything.

## Hands-free

In the Freefall menu, wait for **Mac speech ready**, then switch on **Yo Chat · Hands-free**. It starts off each session. The mic stays on while enabled. The app streams its audio only to the authenticated Freefall brain on this Mac. An on-device keyword detector checks audio with up to two seconds of pre-roll in memory. It sends no idle stream to Whisper or Spark.

**Settings → Voice → Hands-free** lets you choose “Yo Chat” or “Hey Chat” and a 5, 15 or 30 second follow-up window. The defaults are “Yo Chat” and 15 seconds. The menu bar shows when the mic is waiting, when it hears speech and how many seconds remain. Change the settings while idle. Freefall saves them in **local/config/voice.json** and disarms the mic.

Choose a running app in **Turn off hands-free when using…** to exclude it by application name. Switching to an excluded app closes the hands-free microphone until you re-enable it. This does not stop an existing task, prevent push-to-talk or hide that app from screenshots. Use Private mode to limit screen sharing.

Say **“Yo Chat, open Blackboard”** or **“Yo Chat”** followed by a pause and your command. After detection, local Whisper transcribes speech segments, including the wake phrase. The first transcript must include a recognised prefix for a command to run. The menu shows when the follow-up window is open. During those 15 seconds you can say **“open Gmail”**. Follow-ups should start with a command verb or match a configured phrase. A recognised command renews the window. Successful completion also renews it while still active. A pause of about half a second ends an utterance. Wait for feedback before speaking again, since audio during transcription is dropped. Long segments are discarded at 20 seconds.

**“That’s enough”** returns to listening for the wake phrase. **“Chat, stop”** during the window or **“Yo Chat, stop”** from standby cancels work and turns off hands-free. Escape twice also stops work. Turning the switch off closes the mic. Locking, sleep, disconnecting, changing mode or using push-to-talk also disarms hands-free. Spoken replies are muted in this mode. Nearby voices and media may trigger commands. The detector does not identify the speaker. Keep push-to-talk for sensitive situations.

The local wake package is sherpa-onnx 2.0.4 with the GigaSpeech Zipformer 3.3M keyword model. Setup uses uv to install into local/modules/wake. Model files live in local/models/wake. Quit Freefall before using `./scripts/assistant models remove wake`. Setup restores it.

## Everyday commands

| Say | Result |
| --- | --- |
| Chat, open GPT | ChatGPT |
| Chat, open Claude | Claude |
| Open the browser | Firefox |
| Open Blackboard | Durham Blackboard in Firefox |
| Open Gmail | Google Mail account 0 in Firefox |
| Open Kitty | kitty, including Nix installations |
| Open the calendar | Calendar |
| Open DaVinci | DaVinci Resolve |
| Open up the music folder | Finder opens the music directory configured in aliases.json |
| Play Waka Waka | Prefer the standard recording |
| Play Waka Waka piano | Choose the named version |
| Boys don’t cry | Recognise a complete multiword song title during an active turn |
| Play something by Shakira | Start the first matching track, preferring standard versions |
| Next song / previous track | Step through local audio filenames alphabetically while mpv is active |
| Find the word deadline | Open Find and fill the verified browser find field |
| Move this window to the left | Tile the current window on its current screen |
| Clear context | Clear recent task and shortcut context |
| Chat, stop | Cancel the active task |

Yo Chat prefers Firefox for HTTPS links and otherwise uses the scoped or default browser. A browser-restricted session refuses a different target. Opening a URL does not sign you in. You can choose a file in Finder or ask for it by title. With filename matching enabled, the app keeps a local index in memory and refreshes it when the folder changes.

## Make it yours

Say **“Chat, when I say uni, I mean Blackboard”**, then select **Save** in the Freefall menu. This adds a phrase for a registered destination. Say “uni” or “open uni” to use it. The suggestion expires after 30 seconds.

Open **local/config/aliases.json**. Add a key inside the appropriate object and save. For example, add `"uni": "https://blackboard.durham.ac.uk/"` to `websites` to say “open uni”. Add `"check uni": "open Blackboard"` to `phrases` for an exact command. Folder values start with `~/` or `/`. Use application bundle names without .app in **applications.json** before adding nicknames. Phrase targets must be a single existing instant command. No shell or script expansion is supported. Invalid changes retain the last valid configuration in the running brain.

**settings.json** controls routing, the classifier timeout, first-turn reasoning and timings. The three files reload on the next command. Native matches bypass both planners. Qwen can choose a named app or a sequence of up to four browser actions. Each choice must match the relevant clause and pass the normal execution checks. An 800 ms ceiling bounds local inference. Successful mappings can be reused in the same context. A unique current accessibility button can be pressed directly in a shared app. Unrecognised simple launch names can trigger an Open or Cancel choice in the menu. Complex requests go to Spark.

## Spark vision

Freefall checks for an exact, unique, enabled button in the shared app’s current accessibility table before planning a click. The regular safety gate still applies. Relative requests such as “open the second module” can use the screen. In Settings → Models, **Compact** caps the longest edge at 1024 pixels. It reconnects the session. **Standard** keeps 1280 pixels for small text. The capture and click mapping use the same dimensions.

For the local Holo4 tunnel, a planner turn uses one current screen and at most one requested detail crop. Freefall requests prompt caching from llama.cpp. The first turn of simple visual requests can skip reasoning. Recovery and complex requests retain the model’s normal reasoning. The model and server on Spark are unchanged.

The **model_turn** records in **local/logs/timings.jsonl** distinguish payload preparation, time to response headers, time to first visible text and subsequent streaming. These intervals overlap. Server-reported prefill, generation and cached-token numbers appear only when supplied. Prefill includes processing the prompt and may include image processing. The measurements cannot isolate the vision encoder on their own. A Spark routing decision alone does not establish that inference completed.

## Manage from the freefall folder

```sh
./scripts/assistant app
./scripts/assistant status
./scripts/assistant validate
./scripts/assistant models list
./scripts/assistant stop
./scripts/assistant start
./scripts/assistant models remove qwen3-4b
./scripts/assistant setup
./scripts/assistant build
./scripts/assistant run --text "Chat, open Gmail"
```

The last command uses CLI dry-run. Setup downloads and verifies Qwen3-4B Q4_K_M and llama.cpp b8500. Build creates the Mac app using the checkout's Swift toolchain. The existing editable Python installation in .venv is required. To build with another compatible Spark model run `FREEFALL_SPARK_MODEL=another-model ./scripts/assistant build`. No Spark server changes are made.

The app starts its own brain on 127.0.0.1 port 18765. Freefall starts its own Whisper server on 127.0.0.1 port 18178 with the /v1/audio/transcriptions endpoint. Setup verifies the whisper.cpp v1.8.2 source and Whisper large-v3-turbo model, then builds the server locally. Say “type” followed by your text for local dictation. “Transcribe” can also trigger a configured OpenWhispr hotkey if you already use that app.

Fresh installs via `./scripts/install.sh` create `local/spark-disabled`. To enable optional planning, configure SSH and the model, remove that file and relaunch. When enabled, the app reuses an existing Spark forward on port 8002 or runs a noninteractive SSH connection to the configured spark host, forwarding only 127.0.0.1 port 8002 to the same port on Spark. SSH requires a trusted host key and working noninteractive authentication. The supervisor retries exited processes and closes only the ones it started when the brain exits. Check local/logs/services.log for startup issues. Only visual planning and deeper reasoning need Spark. If it goes offline, local commands continue and requests that need Spark show “Unable to figure that out right now.” The app checks for recovery automatically. To run without the Spark tunnel, create an empty `local/spark-disabled` file and relaunch Yo Chat. Remove the file and relaunch to restore automatic connections. Only the OpenAI-compatible key is read from the checkout's .env for this profile. The local classifier listens on port 18179 and stays warm after the app closes until stopped or the Mac restarts. To prevent Qwen starting with Freefall, set classifier to false in settings.json and stop the service.

The Spark receives planner requests and screen context through the tunnel. Native shortcuts do not upload frames to a planner. The app still needs local frames for safety. **local/logs/timings.jsonl** contains timings, anonymous request IDs, route labels and outcomes. Existing Freefall history, CLI diagnostics and task storage are separate and may contain text. macOS still manages app preferences and privacy permissions.

To remove the installation, quit the local app and run `./scripts/assistant uninstall`. This stops the managed model server and removes the generated app, runtime data including the local brain database, logs, cache, model and engine. It preserves config and user modules. Run setup and build to restore it. Externally managed Whisper and SSH processes and original music files stay in place.

## Speech feedback and caching

At startup Freefall warms its own Whisper server once with one second of generated silence. The result is discarded. The duration goes to local/logs/services.log. The voice timing in timings.jsonl measures the wait after releasing push-to-talk, which may be short if transcription started during a pause.

The companion shows recognition, launch or Spark planning progress. When busy, the app offers **Switch task**, **Do next** or **Cancel** for the new request. One explicitly queued request runs only after successful completion. Stop cancels both. Known mishearings can be added as exact prefixes or phrases. For example, “Your chair, open Blackboard” maps to the same Firefox shortcut as “Yo Chat, open Blackboard”.

The optional local classifier remembers up to 128 acknowledged app-opening interpretations in memory, keyed by a hash of the request. Configuration reload or restart clears them. Every action still passes through the safety gate. Screenshots, click positions and previous action results are never reused by this cache.

## Everyday voice shortcuts

Progress, captions and confirmation controls stay visible when **Show pixel cursor** is off.

- “Pull up GPT” opens ChatGPT. “Close Claude” asks before closing a Claude window. “Close-cord” and “close-clude” have the same meaning. This requires full-screen sharing.
- “Open Claude and play The Cure” runs two recognised shortcuts in order. Both must resolve before dispatch. A failure or cancellation stops the sequence. Dictation and unrecognised multi-step tasks keep their original text.
- “Open music” opens the folder. “Play SOS by ABBA” matches a single audio file in that folder. Set `match_music_files` to true in local/config/aliases.json to index filenames. The index refreshes when the directory changes. Use the songs object for exceptions, for example `"songs": {"the cure": "Olivia Rodrigo - the cure Official Music Video.mp3"}`. Use filenames only.
- “Go on YouTube and play SOS” opens the video when the matched filename ends in a YouTube ID in brackets. Otherwise Firefox opens YouTube results. “Search up this song” gives you 15 seconds to say “play” followed by the title. A search sends the title to YouTube.
- “Download this song” or “download this audio” saves MP3. “Download this video” or “save this video” saves MP4. Add “as MP3” or “as MP4” to override, or say “download this as MP4”. Yo Chat reads the current Firefox YouTube video using Accessibility and strips playlist and tracking parameters. You can also type `download https://www.youtube.com/watch?v=B402rKl4bUg`. Only download material you have permission to save. This requires full-screen sharing in Drive or Background, yt-dlp and ffmpeg. Both formats use folders.music by default. Set folders.videos in local/config/aliases.json to an existing absolute folder to redirect MP4. One job per format can run alongside other commands. Files ending in [video ID].mp3 or [video ID].mp4 prevent repeats in that folder. Stop cancels both jobs.
- While Spark plans, a recognised local song can play through ~/.nix-profile/bin/mpv without taking focus. Say “stop music” to stop that player. For normal playback Yo Chat also prefers mpv, with the default macOS player as a fallback. Other desktop actions still use Switch task or Do next.

## Speech, captions and everyday controls

Setup downloads and verifies the Silero voice detector in `local/models/wake`. Without it, Yo Chat uses the energy detector. Only the wake detector listens between conversational windows. For an open command, local Whisper can start after 200 ms of quiet. A preview cannot trigger an action. Speech resuming before the 500 ms endpoint invalidates the preview. Short follow-ups arriving during the last transcription are buffered for up to one second.

The caption panel on the main display shows the preview, recognised command and progress even when the pixel cursor is hidden. It clears after four seconds without an update. Captions can be visible to people looking at your display. Use push-to-talk around other voices or music with prominent vocals.

- “Open dash Blackboard” and “open-Blackboard” use the configured Blackboard destination.
- “Pause” looks for a Pause control in the foreground player or browser. Yo Chat can also pause or resume its own background mpv process.
- “Turn down the volume” changes the default output by one step on devices supporting software volume. “Pause and turn the volume down” runs the second step only if the first succeeds.
- “Close the terminal” targets Kitty. “Close this window” targets the front window. Approve the named window before closing it. A change of window cancels the close.
- “Thank you” acknowledges feedback. It never approves a confirmation or starts a planner task.

### Browser shortcuts and deployment

In full-screen Drive or Background, try “open a new tab”, “restore the last closed tab”, “go back twice” or “select the address bar”. Yo Chat rechecks the front browser before sending keys. With no supported browser in front, a new tab targets Firefox. “Search the web for …”, “search up …”, “google …” or “look up …” opens Google in Firefox. Search terms go to Google. “Another one” repeats a successful new, next or previous tab command in the same browser for up to 60 seconds. Stop clears this temporary context. Qwen can map indirect tab requests to a small list of shortcuts. Unresolved requests retain the Spark route.

The local build includes the matching Python source and shows the Git revision in Settings. It shares the installation’s existing virtual environment, configuration and models. To publish from a linked worktree, set YOCHAT_INSTALL_ROOT to the absolute path of the installation checkout when running ./scripts/assistant-build. The builder checks both directories belong to the same repository and verifies the signed bundle before swapping it into place. Rebuild from an earlier revision to roll back.

### Context, safety and timing

A title can include the artist or a version such as piano, live or instrumental. Use “play” for single-word titles. An exact alias in the songs object takes precedence. When multiple tracks tie, say “play [title] by [artist]”. A local music miss asks for clarification. To search online, explicitly say “search YouTube for [title]”.

The last five shortcut actions expire after 60 seconds. The assistant retains shortcut identifiers and app context without retaining search terms or dictated text in this list. The hands-free microphone window has its own timer. App changes invalidate repeat commands. Copy, paste, select all, find, undo and redo are scoped to supported browsers and editors (Notes, TextEdit, Pages and VS Code). Paste, undo and redo require an editable field. Custom player controls, protected fields and apps with limited Accessibility support can refuse an action.

Run `./scripts/assistant metrics` in an installation checkout of this branch for median and 95th-percentile component timings. Task completion measures acknowledgement, not whether the recogniser chose the intended action. The logged intervals can overlap. A routing-only test excludes speech, model inference, execution and app startup.

#### Voice responsiveness

With the existing `timings` setting enabled, `./scripts/assistant metrics` summarises the
last 10,000 records in the installation’s local timing log. Hands-free and push-to-talk
(PTT) have separate first-command samples. The new measurements store durations,
mode and acknowledgement status without transcripts, screen contents or control names.

| Metric | Interval |
|---|---|
| transcription | Server receives the completed utterance through acceptance of its transcript, including any remaining speech recognition |
| to_send | Same starting point through the first client command request, including any confirmation delay |
| text_to_send | Transcript acceptance through that request |
| first_ack | Completed utterance through the first successful client acknowledgement of the first command |
| ax | A voice task’s Accessibility query round trip |
| ocr | Ordinary voice click fallback, including screenshot capture and local OCR |

These intervals overlap. They exclude wake detection and time spent collecting the utterance.
A client acknowledgement does not prove that the intended control changed. Only commands
using the client command channel contribute first-send and acknowledgement timings.
Direct local actions, including screenshot clicks, can bypass that channel.
Voice route counts use the last recorded routing decision or action per transcribed request.
A Native fallback can supersede a provisional Spark decision. Unclassified turns include
requests without a recorded route. These counts cannot establish how many model calls ran.

For a hardware check, try “find the second link”, “click the gear icon” on a harmless
test page and “wait until Continue is enabled then click Continue” in both modes.
Check the actual target, record misses separately and compare P95 with Spark offline.
Repeat with timing disabled to check that actions still work without new log entries.

#### Reproducing the local benchmark

On macOS with the project environment active, run
`PYTHONPATH=src python scripts/bench-responsiveness.py`. This uses synthetic
1280 × 720 images and simulated AX replies. It never captures the desktop or sends input.
Three warmups per case exclude Swift compilation and cold startup. The worker exits after
30 seconds idle. Live caches one OCR result in memory per resolver for up to two seconds,
keyed by image bytes, dimensions, display and capture generation. A changed frame can
wake a wait but only fresh Accessibility data can satisfy it. Disappearance still requires
two complete observations. Without notifications, the fallback interval is 250 ms.

| M2 Max sample | Runs | Median | P95 |
|---|---:|---:|---:|
| Warm OCR | 40 | 91.37 ms | 102.95 ms |
| Same-frame lookup | 100 | 0.028 ms | 0.036 ms |
| Enabled after 10 ms, no push | 20 | 251.23 ms | 251.58 ms |
| Enabled after 10 ms, changed frame pushed | 20 | 10.99 ms | 11.39 ms |

The previous Phase 8 fixture includes an extra gear icon. Replaying that fixture on the
same Mac gave a 74.59 ms warm median and 96.63 ms P95, compared with the earlier
290.23 ms and 308.07 ms. These are component measurements. Real microphone and
application latency require the hardware check above.

For a linked worktree deployment, `YOCHAT_KEEP_ICON=1` retains the installed app icon. If the installation changes during compilation the builder stops before swapping bundles.

### Blackboard sign-in

After “open Blackboard”, if Firefox shows a Microsoft sign-in page, Yo Chat clicks the Durham account, types the password from the macOS Keychain, chooses “I can't use my Outlook mobile app right now”, reads the code for that account from the 2FA tool and types it. Already signed in means nothing extra happens. It stops if the page is not what it expects and never retries. “Chat, stop” cancels it.

One-time setup: `security add-generic-password -s yochat-durham -a fkfz62 -w` (prompts for the password), then `./scripts/assistant login calibrate` for the click positions. Settings live in `local/config/login.json`; the password is never stored there. `./scripts/assistant login run` tests it from the terminal.

### Transcribe, and press things by name

- Say “type” followed by your text to dictate with local Whisper. “Transcribe this” shows that instruction unless you have configured an OpenWhispr hotkey, in which case it sends the shortcut.
- “Click applied security”, “open the applied security module” or “select grades” look the name up in the shared app's accessibility table with no model: first the whole name, then every word you said appearing in one name. One match is pressed. Several different names produce a short list to choose from. Several things with the same name, or a page too large for the table, go to the screen model as before.

### Clicking text on screen (OCR fallback)

If “click applied security” finds nothing in the accessibility table, Yo Chat reads the main display with Apple's built-in text recognition (no language model, about one second) and clicks the centre of the phrase. If the phrase appears once it is clicked. If it appears several times, each one gets a numbered badge and you are asked which: say “1”, “two” or “the third one”, or “cancel”. The badges stay for 30 seconds, at most eight of them. Any other command drops the question and runs as usual. The screen is read again before clicking, so if the page has moved nothing is clicked. If the badges cannot be drawn (drawing turned off, for example) it asks you to say more of the name. It never clicks from OCR text containing words like delete, pay, send, submit, confirm, sign out or password, and it ignores compound requests. Anything it cannot place goes to the screen model as before. Needs Drive or Background with full-screen sharing. The screenshot is a private temp file, deleted straight after reading.

Try it without clicking: `./scripts/assistant ocr find applied security` prints where the phrase is on the main display. The first run compiles a small Swift helper into `local/runtime/ocr-find`. Only the main display is searched.

### Shazam this

“Shazam this” (also “what song is this”, “what's playing”, “identify this song”) runs your Shortcut named **Shazam shortcut**, which uses macOS music recognition. The song appears in the menu as “Title · Artist”: if the Shortcut returns text that is shown, otherwise Yo Chat reads the newest entry Shazam just added to its own history (a throwaway copy of the database, never written). Change the name with `"shazam_shortcut"` in `local/config/settings.json`. If that Shortcut does not exist, Shazam.app opens instead. Needs Drive or Background with full-screen sharing.

### Downloads: YouTube and Instagram, with confirmation

“Download this video” (or “this reel”, “this song”) reads the link of the front Firefox tab: a YouTube watch page, or an instagram.com reel, post or tv link. Reels and videos save as MP4, songs as MP3. When the file is saved you get “Saved MP4 to Videos · title” in the menu and a macOS notification, and a failure says why. Instagram often needs you signed in; if a download fails for that reason, add `"instagram_cookies_from_browser": "firefox"` to `local/config/settings.json` so yt-dlp can use your Firefox login. It is off by default because it lets yt-dlp read that browser's cookies. Only download what you have permission to save.

### Put a window on another monitor, and chain transcribing

- “Open Claude on the second monitor”, “open Obsidian on my other screen”, “move this window to the left display”: opens the app if needed, then moves and fits its front window inside that display. Displays are chosen as second/other/external (the first non-main display), main/primary, left/right or third. It needs Accessibility, and it says so if the move is refused.
- “Open Obsidian and transcribe this” opens the app, then shows the local dictation prompt or sends your configured OpenWhispr shortcut. Any recognised “open …” can be followed by “transcribe this”.

Placing works for anything you can “open”: apps (“open Claude on the second monitor”), your saved sites (“open reels on the second monitor”, “open TikTok on the other screen”) and folders (“open the music folder on the left display”). A site opens in a new Firefox window so only that site moves. “Open Blackboard on the second monitor” signs in first, where the fixed click positions are valid, then moves the window. You can chain up to four clauses in one breath: “open Blackboard and open reels on the second monitor” opens Blackboard (and signs in), then opens Reels in a new window on the second display. At least one clause must name a display; anything else in the chain that is not an “open …” goes to the screen model instead.

Placing works for anything you can “open”: apps (“open Claude on the second monitor”), your saved sites (“open reels on the second monitor”, “open TikTok on the other screen”) and folders (“open the music folder on the left display”). A site opens in a new Firefox window so only that site moves. “Open Blackboard on the second monitor” signs in first, where the fixed click positions are valid, then moves the window. You can chain up to four clauses in one breath: “open Blackboard and open reels on the second monitor” opens Blackboard (and signs in), then opens Reels in a new window on the second display. At least one clause must name a display; anything else in the chain that is not an “open …” goes to the screen model instead.

### Rebuild yourself

Say “rebuild yourself” (or “rebuild”, “rebuild Yo Chat”). Yo Chat asks “Say yes or no”, and on yes runs `scripts/Rebuild.command` detached: it quits, builds and reopens in about a minute. Progress goes to `local/logs/rebuild.log`. Needs Drive or Background with full-screen sharing.

### Blackboard sign-in when Firefox is on another monitor

If the front Firefox window is where it was calibrated (by default the main display), the sign-in uses the fixed click positions, as before. If Firefox is anywhere else, for example the second monitor, it reads that window's text instead and clicks what it finds: your account, “Enter password”, “I can't use my Outlook mobile app”, the verification-code option and “Enter code”. It waits for each page to appear and stops without clicking if one never does. Run `./scripts/assistant login calibrate` once to record where the calibrated window is. `./scripts/assistant login probe` prints what the reader sees on the current sign-in page, and you can change the words it looks for under `texts` in `local/config/login.json`.

### Pausing songs played in mpv.app

When your songs open in `mpv.app` (the usual macOS default player for them), “pause” stops that mpv process and “resume” or “play” continues it, whichever window is in front. mpv.app has no Pause button the window-based pause could press, and no control socket. The window may look unresponsive while it is paused; that is normal. If no mpv is running, “pause” falls back to the old behaviour (a Pause button in the front media app or browser).

### Take a photo

“Take a photo” (or “take a picture”, “take a selfie”, “open Photo Booth and take a photo”) opens Photo Booth if needed, presses its Take Photo menu item and waits through the countdown. It says “Photo saved” only when a new picture appears in the Photo Booth library. “Open Photo Booth” on its own just opens it. “Close Photo Booth” quits it straight away. Common mishearings such as “photogram” or “photo boot” count after “open”, “close” or “quit”. It can be combined with a command starting “play”, “pause”, “open”, “search”, “shazam”, “download” or “skip”, in either order (“take a photo and play The Cure”); both run at once. Needs Drive or Background with full-screen sharing, Accessibility, and macOS may ask to let Yo Chat control System Events the first time. Anyone within earshot can say it in hands-free mode.

### Hearing “Yo Chat”

The wake spotter listens to the microphone both as it is and turned up, so a quiet or distant “Yo Chat” still counts. Saying it as two clear words, with a short pause before the command, helps most in a noisy room.

### Pause, minimise and a fresh start

“Pause” presses the Pause button, including a full-screen YouTube video’s, without a safety-gate question. “Minimise” on a full-screen window leaves full screen first; “minimise the video” only leaves full screen. The hands-free shortcut (Ctrl+Option+H), in either direction, also cancels the current task and any waiting question and clears the “Paused” state. Music and downloads carry on.

### Answered without any model

“Make it louder/quieter”, “turn it up a bit”, “unmute”, “full screen”, “minimise”, “maximise”, “copy this”, “select all”, “what time is it”, “what’s the date”, “what’s the battery”, “turn Wi-Fi on/off”, “dark mode”, “light mode” and “set a timer for 5 minutes”. Timers are lost if Yo Chat quits.

### Looping songs

An MP3 started with “play …” repeats until you say “stop the music”. Shuffle and other file types play once.

“Close DaVinci Resolve” quits it (it has no window close button YoChat can press). Resolve still asks about unsaved work.

### Shared-app screen map

When capture is bound to one app, YoChat keeps its numbered Accessibility controls in memory. On an unchanged frame it can reuse the last table for up to three seconds. A changed frame, a change in capture geometry or an Accessibility notification requires a new read on the next permitted frame. If observation is unavailable, YoChat reads the table on every frame. Live target queries still use a fresh lookup.

To check this without voice, share one app and leave its window still. Compare the frame count with the client’s `elementReads` samples. With notifications available, idle frames should outnumber table reads. Open a menu, change focus, then move the window. Check that the next table reflects each change. Stop sharing and verify that old numbered references no longer work.

### Visual motion and action checks

ScreenCaptureKit omits the pointer from screenshots. Its position is still available in client state. The existing dense brightness grid continues to report changed rectangles for input safety. For each changed frame the Mac also compares brightness and Sobel edges on a 96 × 54 overview in 48 tiles. Four consecutive changes confined to sustained motion in at most half the tiles can mark a frame with the optional `motion_only` hint. A new change elsewhere, a pause or a change in geometry breaks that classification.

The planner keeps these frames but ignores the hint-marked changes when waiting for a reaction to an action. This is a heuristic. A change inside the same moving tile may be missed, and full-screen video remains eligible as a reaction. To check it, play a small looping animation beside a static form. After the animation has run for several seconds, compare clicking an inert area with typing into the form away from the animation. Only the edit should count as a visible reaction.

### Conditional checks in Live actions

A Live action batch can include the following lines. Each check reads the current app through Accessibility. The default timeout is five seconds. Supply a final number of milliseconds from 1 to 10000 to override it.

```
wait_window "Finder"
wait_for "Download"
wait_enabled "Continue" 8000
wait_gone "Uploading"
wait_text "Export complete"
wait_change "Progress"
```

Window checks use the application name and require a visible window. Text checks allow a substring. Control checks use exact names ignoring case and repeated spaces. Disappearance requires two complete nonempty observations of the same app. Put a change check immediately after an action to compare a unique control against its state before dispatch. A standalone change check compares against the first observation.

A failed check stops subsequent lines. Completed actions remain in the result and are never automatically replayed. These checks require Accessible controls. They do not invoke OCR or a model. They are Live action lines, not standalone push-to-talk commands.

### Compact planning in a shared app

For an explicit request such as “Press Search then press Finish”, the planner can send a text-only request to the configured provider for each step. It accepts up to four named presses joined by “then”. Each request contains the current label and up to eight relevant control IDs, roles and visible names. It excludes field values, coordinates and screenshots. Control labels still go to the configured provider.

A unique enabled match on a complete, current Accessibility table is required. The planner buffers the full reply and accepts only a single press of that ID. The ordinary safety gate and client checks run before execution. The next step uses the new screen after the app responds. If the action was acknowledged but no visible response followed, the planner reports an unverified result.

This applies to planner turns. Native shortcuts can handle some requests earlier. Ambiguous, unsupported and visual tasks keep the normal screenshot path. Action safety and outcome verification can still use images independently. For testing, use a shared app with two screens and different button labels. Check the turn log for `compact=true` on each press and check that an ambiguous label uses the regular planner.

### Local icon and spatial targets

The Live resolver accepts descriptions such as “the gear icon next to my profile picture”, “the plus icon to the right of Library” and “Settings below Account”. Anchors must have one matching Accessibility label. The resolver reads named controls first. For a missing gear, magnifying glass or plus, it can match a monochrome silhouette in the current session image. Detected boxes are cached for that image only. No separate screenshot, network request or model download is needed by the detector.

Keep the target visible and still. The initial templates cover high-contrast glyphs 14–80 frame pixels across. Complex photos, low contrast, custom shapes and equally close candidates can produce a miss. These explicit lookups stop on uncertainty. Try a more specific named control. The Live conversation itself still uses its configured provider.

For combined testing, put two settings icons near different named controls. Try “Find the gear next to Profile”, then move the window before using the returned reference. The old coordinates should be refused. Check the Live resolver counters for `ax_spatial` or `icon`.

### Targeted vision in Live

The Live tools `find` and `check` accept an optional `region`. Use a screen half or corner such as `left` or `bottom right`, or `around Library` for a padded crop around a unique Accessibility label. The target description “badge in the top right corner” also selects a region. For example, find a badge around Library, then use the returned reference in the next action.

An exact named target or explicit enabled state can resolve locally. Other scoped requests use a crop of the existing session JPEG. The grounder returns coordinates relative to that crop. YoChat checks the bounds and translates them before the normal action checks. A missing or ambiguous anchor fails without a full-screen retry. A repeat on the same frame can reuse the last successful location or verification answer.

Check resolver counters for `region_ax`, `region_ax_check`, `region_cache`, `region_check_cache`, `region_images` and `pixels_avoided`. The last two describe prepared crops and their area savings. They do not measure provider costs. Global questions and the ongoing Live video stream keep their existing behaviour. Region selection is an inference optimisation and does not change screen-sharing permissions.
