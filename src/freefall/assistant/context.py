"""Bounded Mac context. Store action identifiers, never search or dictated text."""
from collections import deque
import re
from urllib.parse import quote_plus

from ..instant import Intent

BROWSERS = {
    "firefox": "org.mozilla.firefox", "safari": "com.apple.Safari",
    "google chrome": "com.google.Chrome", "brave browser": "com.brave.Browser",
    "microsoft edge": "com.microsoft.edgemac",
}
EDITORS = {"com.apple.TextEdit", "com.apple.Notes", "com.microsoft.VSCode", "com.apple.iWork.Pages"}
EDIT_KEYS = {
    "paste": ("cmd", "v"), "copy": ("cmd", "c"), "select_all": ("cmd", "a"), "undo": ("cmd", "z"),
    "redo": ("cmd", "shift", "z"), "find": ("cmd", "f"),
}
EDIT_PATTERNS = {
    "paste": r"paste(?: (?:that|it|here|the clipboard))?",
    "copy": r"copy(?: (?:it|that|this|the selection|the selected text|the highlighted text))?",
    "select_all": r"(?:select|highlight) (?:all(?: the text)?|everything)",
    "undo": r"undo(?: (?:that|it|this|the last change))?",
    "redo": r"redo(?: (?:that|it|this|the last change))?",
    "find": r"(?:open (?:the )?find bar|find(?: in (?:this|the) (?:document|file|note))?)",
}
KEYS = {
    "copy": ("cmd", "c"), "top": ("home",), "bottom": ("end",), "next_page": ("pagedown",), "previous_page": ("pageup",),
    "new_tab": ("cmd", "t"), "reopen_tab": ("cmd", "shift", "t"),
    "next_tab": ("control", "tab"), "previous_tab": ("control", "shift", "tab"),
    "back": ("cmd", "["), "forward": ("cmd", "]"), "reload": ("cmd", "r"),
    "find": ("cmd", "f"), "address_bar": ("cmd", "l"),
    "zoom_in": ("cmd", "="), "zoom_out": ("cmd", "-"), "reset_zoom": ("cmd", "0"),
}
PATTERNS = {
    "top": r"(?:go|scroll|jump) to (?:the )?top(?: of (?:this|the) page)?",
    "bottom": r"(?:go|scroll|jump) to (?:the )?bottom(?: of (?:this|the) page)?",
    "next_page": r"(?:(?:go to|show) (?:the )?)?next page|page down",
    "previous_page": r"(?:(?:go to|show) (?:the )?)?previous page|page up",
    "new_tab": r"(?:(?:open(?: up)?|make|create|give me|start|add|pull up|bring up) )?(?:a |one )?(?:new|fresh|blank|another)(?: browser)? tab",
    "reopen_tab": r"(?:reopen|restore|bring back|undo closing) (?:the |my |that )?(?:(?:last|recently) )?(?:closed )?tab",
    "next_tab": r"(?:(?:switch|go|move) to )?(?:the )?next tab",
    "previous_tab": r"(?:(?:switch|go|move) to )?(?:the )?(?:previous|prev) tab",
    "back": r"(?:go |take me )?back(?: a page)?",
    "forward": r"go forward(?: a page)?",
    "reload": r"(?:refresh|reload)(?: (?:the |this )?(?:page|tab))?",
    "find": r"find(?: (?:on|in) (?:this |the )?page)?|(?:show|open) (?:the )?find bar",
    "address_bar": r"(?:select|focus|go to|highlight) (?:the )?(?:address bar|url)",
    "zoom_in": "zoom in|make (?:the page|this page|it) (?:larger|bigger)",
    "zoom_out": "zoom out|make (?:the page|this page|it) smaller",
    "reset_zoom": "reset zoom|reset (?:the )?page size",
}


def browser(app):
    if not isinstance(app, str):
        return None
    return BROWSERS.get(app.casefold()) or (app if app in BROWSERS.values() else None)


def action(name, bundle):
    return Intent("browser", text=bundle, keys=KEYS[name])


class History:
    def __init__(self):
        self.actions = deque(maxlen=5)

    def remember(self, intent, now):
        for step in intent.steps or (intent,):
            if step.kind in ("browser", "window", "edit", "media"):
                self.actions.append((now, step))
            elif step.kind != "find_text":
                # Drop arguments such as search queries, file paths and dictated text.
                self.actions.append((now, Intent(step.kind)))

    def last(self, now, bundle):
        while self.actions and now - self.actions[0][0] >= 60:
            self.actions.popleft()
        if self.actions and self.actions[-1][1].kind != "browser":
            return None
        if self.actions and self.actions[-1][1].text == bundle:
            return self.actions[-1][1]
        self.actions.clear()


WINDOWS = {
    "minimise": (r"minimi[sz]e", ("cmd", "m")),
    "maximise": (r"maximi[sz]e|fill", ("fn", "control", "up")),
    "move_left": (r"(?:move|tile|snap)(?: (?:this|the|my) window)? (?:to (?:the )?)?left", ("fn", "control", "left")),
    "move_right": (r"(?:move|tile|snap)(?: (?:this|the|my) window)? (?:to (?:the )?)?right", ("fn", "control", "right")),
    "fullscreen": (r"(?:toggle |go |enter )?full ?screen", ("control", "cmd", "f")),
    "next_window": (r"(?:(?:go|switch) to (?:the )?)?next window", ("cmd", "grave")),
}
MEDIA = {
    "play": r"(?:resume|play)(?: (?:the )?(?:music|video|playback|it))?",
    "next": r"(?:skip|next|skip to the next)(?: (?:song|track))?",
    "previous": r"(?:previous|go to the previous) (?:song|track)",
}


def scoped_action(request, bundle, role):
    text = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?", "", request.casefold()).rstrip(" .!?")
    for name, (pattern, keys) in WINDOWS.items():
        if re.fullmatch("(?:" + pattern + r")(?: (?:this|the|my) window)?", text):
            if not bundle:
                return Intent("clarify", text="Bring the window you want to change to the front.")
            return Intent("window", text=bundle, keys=keys)
    for name, pattern in MEDIA.items():
        if re.fullmatch(pattern, text):
            if bundle not in {"com.apple.Music", "com.apple.QuickTimePlayerX", "com.spotify.client", "org.videolan.vlc",
                              "com.colliderli.iina", "org.mozilla.firefox", "com.apple.Safari", "com.google.Chrome"}:
                return Intent("clarify", text="Bring the player you want to control to the front.")
            return Intent("media", text=bundle, keys={"play": ("space",), "next": ("cmd", "right"), "previous": ("cmd", "left")}[name])
    for name, pattern in EDIT_PATTERNS.items():
        if not re.fullmatch(pattern, text):
            continue
        if name == "find" and bundle in BROWSERS.values():
            return None
        if bundle not in EDITORS and bundle not in BROWSERS.values():
            return Intent("clarify", text="Bring the document or browser you want to edit to the front.")
        if name in ("undo", "redo", "paste") and role not in ("AXTextArea", "AXTextField", "AXComboBox"):
            return Intent("clarify", text="Focus the text you want to edit first.")
        return Intent("edit", text=bundle, keys=EDIT_KEYS[name])


def browser_choices(text, bundle):
    if not bundle:
        return {}
    for pattern, names in (
        (r"\btabs?\b", ("new_tab", "reopen_tab", "previous_tab", "next_tab")),
        (r"\b(?:zoom|magnification|larger|smaller|bigger)\b", ("zoom_in", "zoom_out", "reset_zoom")),
        (r"\b(?:refresh|reload|backwards?|forwards?|history)\b", ("back", "forward", "reload")),
        (r"\b(?:address bar|location bar|url bar)\b", ("address_bar",)),
    ):
        if re.search(pattern, text, re.I):
            return {name: action(name, bundle) for name in names}
    return {}


def match(request, bundle, recent=None):
    text = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?", "", request, flags=re.I)
    text = re.sub(r"(?:,? please)?[.!?]*$", "", text, flags=re.I)
    if bundle and (m := re.fullmatch(r"find (?:the (?:word|phrase|text) (.+?)|(.+?) (?:on|in) (?:the|this) page)", text, re.I)):
        query = (m[1] or m[2]).strip(" “”\"")
        if query and len(query) <= 100 and not re.search(r"\b(?:and then|and click|button|password|passcode|secret|token)\b", query, re.I):
            return Intent("sequence", steps=(action("find", bundle), Intent("find_text", text=query)))
    # Speech recognition can punctuate a pause after "search" or "up".
    search = re.fullmatch(
        r"(?:(?:open|give me|bring up|get) (?:a new|another|a fresh) tab(?: going)? and )?"
        r"(google|look up|search(?:[,:]? +(?:up(?: +for)?|(?:google|the web)(?: +for)?|for))?)"
        r"[,:]? +(.{1,100})", text, re.I,
    )
    if search:
        verb, query = search.groups()
        query = re.sub(r"(?:,? for me| on google|,? please){1,3}$", "", query, flags=re.I).strip()
        if not query or query.casefold() in ("up", "for", "up for"):
            return Intent("clarify", text="What should I search for?")
        # Leave scoped searches to their own handlers.
        if (verb.casefold() == "search up" and re.match(r"(?:this |the )?song\b", query, re.I)
                or verb.casefold() == "search" and re.match(r"(?:you ?tube|(?:this|the) page)\b", query, re.I)
                or re.search(r"\b(?:on|in|into) you ?tube\b", query, re.I)):
            return None
        if verb.casefold() == "search" and re.match(
                r"(?:my|this|these|the current|in|on|through|files|mail|email|messages|history|contacts)\b", query, re.I):
            return None
        if re.search(r"\b(?:passwords?|passcodes?|secrets?|tokens?|api keys?)\b", query, re.I):
            return Intent("clarify", text="Please leave private information out of web searches.")
        if not re.search(r"\b(?:and then|then|and (?:open|play|send|click|type|download))\b", query, re.I):
            return Intent("search", text="https://www.google.com/search?q=" + quote_plus(query))
    text = text.casefold()
    if text in ("open another one", "give me another one", "another one", "one more", "do that again", "another", "same again"):
        if recent and recent.text == bundle and recent.keys in (KEYS["new_tab"], KEYS["next_tab"], KEYS["previous_tab"], KEYS["zoom_in"], KEYS["zoom_out"]):
            return recent
        return Intent("clarify", text="Which action should I repeat?")
    if text in ("open it", "open that", "go there"):
        return Intent("clarify", text="What should I open?")
    if text in ("open a tab", "open new browser tab"):
        text = "open a new tab"
    firefox = text.endswith(" in firefox")
    text = text.removesuffix(" in firefox")
    count = 1
    if repeat := re.fullmatch(r"(go back|go forward|zoom in|zoom out) (twice|two|three|four|[2-4])(?: pages?| times?)?", text):
        text = repeat[1]
        count = {"twice": 2, "two": 2, "three": 3, "four": 4}.get(repeat[2]) or int(repeat[2])
    for name, pattern in PATTERNS.items():
        if not re.fullmatch(pattern, text):
            continue
        if name == "new_tab" and (not bundle or firefox and bundle != BROWSERS["firefox"]):
            return Intent("sequence", steps=(Intent("open", text="Firefox"), action(name, BROWSERS["firefox"])))
        if not bundle or firefox and bundle != BROWSERS["firefox"]:
            return Intent("clarify", text="Bring the browser you want to control to the front.")
        step = action(name, bundle)
        return Intent("sequence", steps=(step,) * count) if count > 1 else step
