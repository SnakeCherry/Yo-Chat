<p align="center">
  <img src="assets/yo-chat.svg" width="100%" alt="LostMe · Yo Chat">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#voice-commands">Voice commands</a> ·
  <a href="ASSISTANT.md">User guide</a> ·
  <a href="VOICE_COMMANDS.md">Customise commands</a>
</p>

**Yo Chat** is a voice assistant for Apple silicon Macs. Hold the talk keys or say “Yo Chat” to open apps, dictate text and control your Mac. Speech recognition and everyday commands run locally. Out of the box, it can be pretty basic, so customise it to fit your wishes.

## Quick start

You’ll need macOS 14 or later, Swift 6 Command Line Tools (`xcode-select --install`) and [uv](https://docs.astral.sh/uv/). Allow several GB of disk space and an internet connection for the first install.

```sh
git clone https://github.com/SnakeCherry/Yo-Chat.git
cd Yo-Chat
./scripts/install.sh --open
```

The installer sets up Python, downloads and verifies the models, builds whisper.cpp and opens `local/YoChat.app`. Keep the checkout in place. The app uses the models and virtual environment from this folder.

1. Grant Microphone access for voice input. Follow the macOS prompts for Accessibility and Screen Recording.
2. Choose **Dry Run** to preview commands or **Drive** to let Yo Chat act on your Mac.
3. Hold **Control-Space**, say **“Open Safari”**, then release. If macOS reserves that shortcut for switching input sources, try **Control-Shift-Space**.

With microphone permission, Hands-free starts once at launch when local speech is ready. Disable **Settings → Voice → Start Hands-free when YoChat opens** to opt out. To activate it manually, turn on **Hands-free** in the menu bar (or press Ctrl + Option + H) and say **“Yo Chat, open the browser.”** Change the wake phrase and follow-up window in **Settings → Voice**.

## Voice commands

Set the optional `preferred_name` field in `local/config/settings.json` for “What’s my name?” in local voice mode. The name stays in the local configuration across restarts. Remove the field to forget it. Anyone speaking into the active owner session can hear the answer.

See [what Yo Chat can verify and what still needs work](ACTION_VERIFICATION.md).

| Say | What to expect |
| --- | --- |
| “Open Notes” | Opens the built-in Notes app. |
| “Show my downloads” | Opens your Downloads folder in Finder. |
| “Type hello world” | Types into the focused text field using local Whisper. |
| “Turn the volume down” | Lowers the system volume. |
| “Open the browser” | Opens Firefox if detected at setup, otherwise Safari. |
| “Open Gmail” | Opens Gmail in a browser. You need internet access and may need to sign in. |
| “Click the Settings button” | Looks for a matching accessible control or visible text. The result depends on what’s on screen. |
| “Take a photo” | Uses Photo Booth and its countdown. Allow camera access when prompted. |

**Other examples need something on your Mac.** “Pull up GPT” and “Open DaVinci” use included nicknames for ChatGPT and DaVinci Resolve. Install the corresponding app first. “Play The Cure” needs a matching track in your music folder or a song alias pointing to an existing file.

### Where commands come from

Git ignores `local/` because it holds generated files and your personal settings. On first install, Yo Chat copies the [default apps, aliases and settings](scripts/assistant-defaults/) and [command vocabulary](src/freefall/assistant/vocabulary/) into `local/config/`. Setup preserves existing customisations.

To teach a new shortcut, say **“Chat, when I say uni, I mean Blackboard”** and choose **Save**. “Open uni” will then open the included Durham Blackboard link. Your saved aliases and music files stay on your Mac.

Use **Settings → Voice → Open command vocabulary** to edit phrases, or change `local/config/aliases.json` directly. See the [command guide](VOICE_COMMANDS.md) for examples.

### Confirmations and privacy

When **Say yes or no** appears, you can answer for up to 10 seconds without holding the talk keys, even when hands-free is off. Anyone nearby can respond. Turn off **Settings → Voice → Listen for confirmation replies** to use the buttons instead. Use push-to-talk for sensitive work.

## Optional Spark planning

It also has the ability to connect with a DGX Spark if you have one. This is for the use cases which are more complicated. Tasks such as “Work out why this window is stuck” require a configured Spark planner, which receives the request and screen context. If it is not connected, then Yo Chat just says "Unable to figure that out right now".

See the [Spark setup instructions](ASSISTANT.md#manage-from-the-freefall-folder) and [hands-free guide](ASSISTANT.md#hands-free).

## Credits

Yo Chat is a fork of [Freefall](https://github.com/walidboulanouar/freefall) by Walid Boulanouar and the Freefall contributors. The [upstream guide](https://github.com/walidboulanouar/freefall/blob/4ddb9ab5ba59b7576f63ae4d8a7423344bd25bee/README.md) covers the original app, command grammar and safety controls.

[Security](SECURITY.md) · [MIT licence](LICENSE)

## Local voice-to-voice

1. Connect Yo Chat to its bundled local brain. Use headphones to avoid feeding replies back into the microphone.
2. In the menu bar, turn on **Voice-to-voice · on this Mac**. This turns off Hands-free and starts [Hugging Face speech-to-speech](https://github.com/huggingface/speech-to-speech) on `127.0.0.1:18766` if needed. The first launch downloads dependencies and several GB of model weights. Wait for **Ready**. The microphone stays closed during startup.
3. Speak normally and pause for a spoken reply. The menu shows **Hearing you**, **Thinking…**, then **Speaking**. Wait for **Ready** before speaking again. Yo Chat sends silence during playback to prevent speaker feedback. Switch off to end the conversation. Turn Hands-free back on separately if desired.

In Drive, focus a text field and say “Transcribe this”. Yo Chat releases its microphone and pauses spoken replies while OpenWhispr records. Use your configured OpenWhispr shortcut to finish. Yo Chat resumes when OpenWhispr stops listening. Turning voice chat off during dictation prevents automatic resume. OpenWhispr handles transcription and insertion using its own settings.

Choose **Settings → Voice → Voice-to-voice → Conversation voice** to select a Qwen speaker. If a conversation is active, switch Voice-to-voice off and back on. The separate Spoken replies picker controls ordinary commands.

With **Settings → Voice → Listen for confirmation replies** on, wait for **Say yes or no**, then say “yes”, “confirm yes”, or “no” before the countdown ends. The app routes that microphone audio to local Whisper for this prompt only. The Mac checks the prompt ID and deadline before accepting an answer. A late “yes” cannot revive an expired action. Anyone nearby can answer during this window. Use the on-screen buttons if voice confirmation is off.

Yo Chat keeps the server warm until you quit the app. Turning off the toggle during startup cancels listening and allows model downloads to finish. For startup problems check `local/logs/voice-startup.log`. You can also run `./scripts/local-voice` manually. Yo Chat reuses a running server and leaves it running when you quit.

This mode plays the server's voice even when ordinary spoken replies are disabled. For commands such as “Open Blackboard”, the bundled assistant checks the original microphone audio with local speech recognition and submits the command through the usual action and confirmation checks. Choose Drive to act or Dry Run to preview. The speech server receives no screen frames or Mac control tools. Use the default local models and only run a trusted server on that port.

### Screen commands

In Drive with Accessibility enabled, try “Find the gear icon”, “Click the second search result”, or “Wait until Settings is enabled then click Settings”. Yo Chat checks the current screen locally and stops when it cannot identify a unique target. A click acknowledgement confirms that the Mac accepted the input. To verify a result, add a condition such as “then wait until Preferences appears”.

### Follow up on a window

In Voice-to-voice, try “Open Safari”, then “Actually, close it”. Confirm the close in Yo Chat. You can also say “Minimize it”, “Bring it back”, or “Move that window to the left”.

Yo Chat remembers one verified Mac window for up to 90 seconds after a successful window action. It checks the window again before acting. A different foreground window never becomes the target of “it”. If the reference expires, name the app again. Closing the window, clearing recent context, or ending the conversation clears the reference. This memory stays in RAM and does not identify individual browser tabs or web pages.
