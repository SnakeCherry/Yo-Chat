<p align="center">
  <img src="assets/yo-chat.svg" width="100%" alt="LostMe · Yo Chat — Your very own Jarvis">
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/SnakeCherry/Yo-Chat/tree/main">Assistant source</a> &nbsp; · &nbsp;
  <a href="https://github.com/SnakeCherry/Yo-Chat/blob/main/ASSISTANT.md">User guide</a> &nbsp; · &nbsp;
  <a href="LICENSE">MIT license</a>
</p>

**Yo Chat** is my very own JARVIS. I shout Yo Chat + instruction, and it does it for me. It's optimised for Apple Silicon Macs, and speech recognition and local commands run offline.

> **“Yo Chat, open the browser.”**<br>
> Firefox opens, or Safari on a fresh install without Firefox.<br>
> **“Open Gmail.”**<br>
> Your inbox opens in the browser.<br>
> **Yo Chat, play "The Cure"**<br>
> Olivia Rodrigo starts playing


## How it works

| What you say | What handles it | Where it runs |
| --- | --- | --- |
| “Open DaVinci.” | A saved nickname launches DaVinci Resolve. | macOS |
| “Pull up GPT.” | Qwen3-4B can match a paraphrase to a registered app. | Mac · Metal |
| “Click the Settings button.” | Freefall checks for a unique accessible button in the shared app. If needed, Holo4 examines the screen. | Mac or Spark |
| “Work out why this window is stuck.” | Holo4 plans a sequence of actions using screen context. | DGX Spark |

It goes macOS -> Qwen (small) -> Qwen (large on Spark), depending on how complicated the instruction is. The aim is to optimise the initial layer so much that very few instructions use the Spark since it is slower.

## Quick start

The assistant is a **source preview** on `main`. The upstream Freefall release has a different feature set.

Use an Apple silicon Mac with macOS 14 or later, Swift 6 Command Line Tools (`xcode-select --install`) and [uv](https://docs.astral.sh/uv/). Allow several GB for the models and build files. The first install needs internet access. You don’t need OpenWhispr, Spark, an API key or a separate Python or CMake installation.

```sh
git clone --branch main https://github.com/SnakeCherry/Yo-Chat.git
cd Yo-Chat
./scripts/install.sh --open
```

The installer downloads and verifies the models, builds whisper.cpp and creates `local/YoChat.app`. Keep the checkout in place because the app uses its virtual environment and models. Grant microphone access for voice input and follow the macOS prompts for Accessibility and Screen Recording. Try **Control-Space** and say **“Open Safari”**. Say **“Type hello world”** to dictate into a focused text field.

Fresh installs run locally. For optional visual planning, follow the [Spark setup notes](ASSISTANT.md#manage-from-the-freefall-folder). Apps you ask Yo Chat to open must be installed. Web services require internet access. Start in **Dry Run** to see what the assistant would do. Choose **Drive** when you want it to control the foreground app.

## Teach it your vocabulary

See the [everyday command examples and JSON guide](VOICE_COMMANDS.md). Open **Settings → Voice → Open command vocabulary** to customise phrases on your Mac.

Say **“Chat, when I say uni, I mean Blackboard”** and choose **Save** in the menu. Next time, say **“open uni.”** You can also edit `local/config/aliases.json` directly. The [example configuration](https://github.com/SnakeCherry/Yo-Chat/blob/main/scripts/assistant-defaults/aliases.json) includes app nicknames, folders and websites.

When a prompt says **Say yes or no**, say **yes**, **yeah**, **yep**, **sure** or **go ahead** to approve the displayed action. Say **no**, **nah**, **nope** or **cancel** to decline. Use the phrase on its own. Outside a prompt, **cancel** still stops the current task. With microphone permission, Yo Chat listens locally for up to 10 seconds, even when hands-free is off. You can answer without the wake phrase or talk keys. The menu bar shows **Mic · Yes or no**. Anyone nearby can answer. Disable **Settings → Voice → Listen for confirmation replies** to use the buttons, talk keys or your usual hands-free window instead. For a task switch, **yes** interrupts the current task and **no** keeps it running. Choose **Do next** in the app to queue instead.

In **Settings → Voice**, choose “Yo Chat” or “Hey Chat”, change the follow-up window or select apps that turn off hands-free listening. Anyone within earshot can trigger a voice command. Use push-to-talk for sensitive work.

## Built on Freefall

Yo Chat is a fork of [Freefall](https://github.com/walidboulanouar/freefall) by Walid Boulanouar and the Freefall contributors. The original [Freefall guide](https://github.com/walidboulanouar/freefall/blob/4ddb9ab5ba59b7576f63ae4d8a7423344bd25bee/README.md) covers the upstream app, command grammar and safety controls.

[Security](SECURITY.md) · [MIT license](LICENSE)
