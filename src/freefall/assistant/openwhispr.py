"""Control only OpenWhispr's explicit tray actions, without toggling a global hotkey."""

import asyncio
import sys

BUNDLE = "com.gizmolabs.openwhispr"
START = "Start listening"
STOP = "Stop listening"


class Unavailable(Exception):
    pass


def application():
    if sys.platform != "darwin":
        return None
    from AppKit import NSWorkspace

    url = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(BUNDLE)
    return url.path() if url else None


def menu_item(pid=None):
    """Resolve again each time: Electron replaces the menu on recording state changes."""
    import ApplicationServices as ax
    from AppKit import NSRunningApplication

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE)
    if len(apps) != 1:
        return None
    current = apps[0].processIdentifier()
    if pid is not None and current != pid:
        return None

    def get(node, key):
        if node is not None:
            return ax.AXUIElementCopyAttributeValue(node, "AX" + key, None)[1]

    root = ax.AXUIElementCreateApplication(current)
    ax.AXUIElementSetMessagingTimeout(root, 0.4)
    bar = get(root, "ExtrasMenuBar")
    for tray in get(bar, "Children") or []:
        for menu in get(tray, "Children") or []:
            items = get(menu, "Children")
            if not items:
                continue
            item = items[0]
            title = get(item, "Title")
            if title in (START, STOP) and get(item, "Role") == "AXMenuItem" and get(item, "Enabled"):
                return current, title, item
    return None


def press(item):
    import ApplicationServices as ax

    if ax.AXUIElementPerformAction(item, "AXPress") != 0:
        raise Unavailable("OpenWhispr didn't accept the menu action. Check Accessibility access.")


async def wait_item(pid=None, expected=None, seconds=4):
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        match = await asyncio.to_thread(menu_item, pid)
        if match and (expected is None or match[1] == expected):
            return match
        if asyncio.get_running_loop().time() >= deadline:
            raise Unavailable("I couldn't verify OpenWhispr's status. Check its menu bar icon.")
        await asyncio.sleep(0.15)


class Recorder:
    pid = None

    async def start(self, path, ready):
        if not await asyncio.to_thread(menu_item):
            process = await asyncio.create_subprocess_exec("/usr/bin/open", "-g", path)
            if await process.wait():
                raise Unavailable("I couldn't launch OpenWhispr.")
        pid, state, item = await wait_item(seconds=10)
        if state == STOP:
            raise Unavailable("OpenWhispr is already listening. Use its menu to stop it.")
        if not ready():
            raise Unavailable("The active app changed. Please start dictation again.")
        press(item)
        self.pid = pid
        await wait_item(pid, STOP)

    async def stop(self):
        if self.pid is None:
            return
        pid = self.pid
        _, state, item = await wait_item(pid)
        if state == STOP:
            press(item)
            await wait_item(pid, START)
        self.pid = None
