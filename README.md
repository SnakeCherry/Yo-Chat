<p align="center">
  <img src="assets/yo-chat.svg" width="100%" alt="LostMe · Yo Chat">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#voice-commands">Voice commands</a> ·
  <a href="ASSISTANT.md">User guide</a> ·
  <a href="VOICE_COMMANDS.md">Customise commands</a>
</p>

**Yo Chat** is a voice assistant for Apple silicon Macs. Hold the talk keys or say “Yo Chat” to open apps, dictate text and control your Mac. Speech recognition and everyday commands run locally. You can use them without OpenWhispr, a DGX Spark or an API key.

## Quick start

You’ll need macOS 14 or later, Swift 6 Command Line Tools (`xcode-select --install`) and [uv](https://docs.astral.sh/uv/). Allow several GB of disk space and an internet connection for the first install.

```sh
git clone https://github.com/SnakeCherry/Yo-Chat.git
cd Yo-Chat
./scripts/install.sh --open
```

To try the photo feature before it reaches `main`, run `git switch feat/take-a-photo` after `cd Yo-Chat` and before the install command.

The installer sets up Python, downloads and verifies the models, builds whisper.cpp and opens `local/YoChat.app`. Keep the checkout in place. The app uses the models and virtual environment from this folder.

1. Grant Microphone access for voice input. Follow the macOS prompts for Accessibility and Screen Recording.
2. Choose **Dry Run** to preview commands or **Drive** to let Yo Chat act on your Mac.
3. Hold **Control-Space**, say **“Open Safari”**, then release. If macOS reserves that shortcut for switching input sources, try **Control-Shift-Space**.

For voice activation, turn on **Hands-free** in the menu bar and say **“Yo Chat, open the browser.”** Change the wake phrase and follow-up window in **Settings → Voice**.

## Voice commands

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

Fresh installs start with Spark disabled. Yo Chat checks local shortcuts first and can use Qwen3-4B on your Mac to interpret paraphrases. Tasks such as “Work out why this window is stuck” require a configured Spark planner, which receives the request and screen context. If it’s unavailable, Yo Chat shows “Unable to figure that out right now” and keeps local commands available.

See the [Spark setup instructions](ASSISTANT.md#manage-from-the-freefall-folder) and [hands-free guide](ASSISTANT.md#hands-free).

## Credits

Yo Chat is a fork of [Freefall](https://github.com/walidboulanouar/freefall) by Walid Boulanouar and the Freefall contributors. The [upstream guide](https://github.com/walidboulanouar/freefall/blob/4ddb9ab5ba59b7576f63ae4d8a7423344bd25bee/README.md) covers the original app, command grammar and safety controls.

[Security](SECURITY.md) · [MIT licence](LICENSE)
