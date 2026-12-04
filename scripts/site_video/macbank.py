"""The bank window on a Mac, for the website's walkthrough videos (bank.mjs uses it when the maker runs on macOS).

On Windows the bank window is WebView2 and bank.mjs drives it over its debugging port. On a Mac it is WebKit, which
has no such port, so this drives the window the way an assistive app does: it reads the page through macOS
Accessibility (each control's id, class, role and words, and the page's address) and presses and types with real
mouse and keyboard events, as a person's hand would. Nothing in Groundwork changes, and nothing is run inside the page.

It needs, for the program running it (Claude Code, Terminal...): Privacy & Security -> Accessibility, and Screen
Recording for the screenshots. While it films, the mouse moves by itself.

It is a small server on stdin/stdout, one JSON request per line, one JSON answer per line:
    {"op": "find", "host": "groundworkfinance.app"}       -> {"ok": true, "value": {"pid", "wid", "title", "url"} | null}
    {"op": "has", "sel": "#username", "text": ""}         -> is there such an element
    {"op": "rect", "sel": ".card", "text": "", "scroll": true}  -> {x, y, w, h} in the page's own pixels, or null
    {"op": "click", "sel": "button", "text": "Sign in"}
    {"op": "type", "sel": "#username", "text": "morgan"}  -> pressed into, typed, and checked
    {"op": "text", "sel": ".code"}                        -> the words inside it
    {"op": "url"} / {"op": "size"} / {"op": "title"}
    {"op": "shot", "path": "/tmp/x.png"}                  -> the page (no title bar), written as a PNG

The selectors are the few the scene files use: tag, #id, .class, tag.class, and "a b" (only the last part is
matched). The page's own shadow parts (Groundwork's bar, id "b") show up like any other element.

Run it with a Python that has pyobjc's ApplicationServices, Quartz and Cocoa frameworks:
    python3 -m venv ~/gw-video-venv && ~/gw-video-venv/bin/pip install pyobjc-framework-ApplicationServices \
        pyobjc-framework-Quartz pyobjc-framework-Cocoa
    GW_MAC_PY=~/gw-video-venv/bin/python node scripts/site_video/make.mjs fetch
"""
import json
import re
import subprocess
import sys
import tempfile
import time

import ApplicationServices as AS
import Quartz
import CoreFoundation
from AppKit import NSRunningApplication, NSApplicationActivateIgnoringOtherApps

ROLES = {'button': {'AXButton'}, 'a': {'AXLink'}, 'input': {'AXTextField', 'AXCheckBox', 'AXRadioButton', 'AXButton'},
         'select': {'AXPopUpButton', 'AXComboBox'}, 'h1': {'AXHeading'}, 'h2': {'AXHeading'}, 'label': None,
         'main': None, 'div': None, 'span': None, 'p': None, 'form': None, 'table': {'AXTable'}, '*': None}


def get(e, attr):
    err, v = AS.AXUIElementCopyAttributeValue(e, attr, None)
    return v if err == 0 else None


def point(v):
    ok, p = AS.AXValueGetValue(v, AS.kAXValueCGPointType, None)
    return (p.x, p.y)


def size_of(v):
    ok, s = AS.AXValueGetValue(v, AS.kAXValueCGSizeType, None)
    return (s.width, s.height)


def frame(e):
    p, s = get(e, 'AXPosition'), get(e, 'AXSize')
    if p is None or s is None:
        return None
    (x, y), (w, h) = point(p), size_of(s)
    return x, y, w, h


class Window:
    def __init__(self):
        self.pid = self.wid = None
        self.app = None

    # ── finding the window ──────────────────────────────────────────────────
    def find(self, host):
        wins = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
        for w in wins:
            name = w.get('kCGWindowName') or ''
            if host in name and w.get('kCGWindowLayer', 0) == 0:
                pid, wid = int(w['kCGWindowOwnerPID']), int(w['kCGWindowNumber'])
                if pid != self.pid:
                    self.app = AS.AXUIElementCreateApplication(pid)
                    AS.AXUIElementSetAttributeValue(self.app, 'AXManualAccessibility', True)
                self.pid, self.wid = pid, wid
                area = self.area()
                for _ in range(25):                       # the page's tree is built on first asking
                    if area is not None and get(area, 'AXChildren'):
                        break
                    time.sleep(0.2)
                    area = self.area()
                return {'pid': pid, 'wid': wid, 'title': name, 'url': str(get(area, 'AXURL') or '') if area else ''}
        self.pid = self.wid = self.app = None
        return None

    def window(self):
        ws = get(self.app, 'AXWindows') or []
        return ws[0] if ws else None

    def area(self):
        """The page itself (AXWebArea)."""
        def walk(e, d=0):
            if get(e, 'AXRole') == 'AXWebArea':
                return e
            if d > 6:
                return None
            for ch in get(e, 'AXChildren') or []:
                r = walk(ch, d + 1)
                if r is not None:
                    return r
            return None
        w = self.window()
        return walk(w) if w is not None else None

    # ── reading the page ────────────────────────────────────────────────────
    @staticmethod
    def words(e, depth=0):
        out = []
        for a in ('AXTitle', 'AXValue', 'AXDescription'):
            v = get(e, a)
            if isinstance(v, str) and v:
                out.append(v)
        if depth < 8:
            for ch in get(e, 'AXChildren') or []:
                out.append(Window.words(ch, depth + 1))
        return ' '.join(x for x in out if x)

    @staticmethod
    def matches(e, part):
        m = re.fullmatch(r'([a-z0-9*]*)((?:[#.][\w-]+)*)', part.strip())
        if not m:
            return False
        tag, rest = m.group(1) or '*', m.group(2)
        roles = ROLES.get(tag, None)
        if roles and get(e, 'AXRole') not in roles:
            return False
        for kind, name in re.findall(r'([#.])([\w-]+)', rest):
            if kind == '#' and (get(e, 'AXDOMIdentifier') or '') != name:
                return False
            if kind == '.' and name not in list(get(e, 'AXDOMClassList') or []):
                return False
        return True

    def all(self, sel, text=''):
        area = self.area()
        if area is None:
            return []
        part = sel.split(',')[0].split()[-1]
        found = []

        def walk(e, d=0):
            if self.matches(e, part) and (not text or text in self.words(e)):
                found.append(e)
            if d < 30:
                for ch in get(e, 'AXChildren') or []:
                    walk(ch, d + 1)
        for ch in get(area, 'AXChildren') or []:
            walk(ch)
        if text and part.startswith('*'):              # by its words alone: the innermost element holding them
            found = [e for e in found if not any(o is not e and self._inside(o, e) for o in found)]
        return found

    @staticmethod
    def _inside(inner, outer):
        p = get(inner, 'AXParent')
        for _ in range(30):
            if p is None:
                return False
            if CoreFoundation.CFEqual(p, outer):
                return True
            p = get(p, 'AXParent')
        return False

    def rect(self, sel, text='', scroll=False):
        """The element's box in the page's own pixels (0,0 = the page's top left, as getBoundingClientRect)."""
        els = [e for e in self.all(sel, text) if (frame(e) or (0, 0, 0, 0))[2] > 0]
        if not els and sel.split()[-1] == '.card':
            return self.card_rect(scroll)
        if not els:
            return None
        e = els[0]
        if scroll:
            ax, ay, aw, ah = frame(self.area())
            x, y, w, h = frame(e)
            if y < ay + 60 or y + h > ay + ah - 100:
                AS.AXUIElementPerformAction(e, 'AXScrollToVisible')
                time.sleep(0.5)
        ax, ay, aw, ah = frame(self.area())
        x, y, w, h = frame(e)
        return {'x': x - ax, 'y': y - ay, 'w': w, 'h': h, 'sx': x, 'sy': y}

    def card_rect(self, scroll=False):
        """The demo's white card: a plain <div>, which WebKit leaves out of the tree. It is the box around everything in
        <main>, plus the card's own padding (22 px)."""
        area = self.area()
        main = next((e for e in get(area, 'AXChildren') or [] if get(e, 'AXSubrole') == 'AXLandmarkMain'), None)
        kids = [frame(e) for e in (get(main, 'AXChildren') or [])] if main is not None else []
        kids = [f for f in kids if f and f[2] > 0]
        if not kids:
            return None
        if scroll:
            AS.AXUIElementPerformAction((get(main, 'AXChildren') or [])[0], 'AXScrollToVisible')
            time.sleep(0.4)
            kids = [f for f in (frame(e) for e in get(main, 'AXChildren') or []) if f and f[2] > 0]
        ax, ay, aw, ah = frame(area)
        l = min(f[0] for f in kids) - 22
        t = min(f[1] for f in kids) - 22
        r = max(f[0] + f[2] for f in kids) + 22
        b = max(f[1] + f[3] for f in kids) + 22
        return {'x': l - ax, 'y': t - ay, 'w': r - l, 'h': b - t, 'sx': l, 'sy': t}

    # ── acting, as a hand would ──────────────────────────────────────────────
    def front(self):
        """The window in front and its app active, waited for: a first click into an app that isn't active only
        activates it."""
        from AppKit import NSWorkspace
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(self.pid)
        for _ in range(20):
            if app is not None:
                app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
            w = self.window()
            if w is not None:
                AS.AXUIElementPerformAction(w, 'AXRaise')
            front = NSWorkspace.sharedWorkspace().frontmostApplication()
            if front is not None and front.processIdentifier() == self.pid:
                break
            time.sleep(0.15)
        time.sleep(0.2)

    def _press(self, x, y):
        at = Quartz.CGPointMake(x, y)
        for kind in (Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
            ev = Quartz.CGEventCreateMouseEvent(None, kind, at, Quartz.kCGMouseButtonLeft)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
            time.sleep(0.06)

    def click(self, sel, text=''):
        r = None
        for _ in range(25):                               # a page that is still loading: up to 5 seconds
            r = self.rect(sel, text, scroll=True)
            if r is not None:
                break
            time.sleep(0.2)
        if r is None:
            raise RuntimeError(f'nothing to click for {sel} "{text}"')
        self.front()
        r = self.rect(sel, text)
        x, y = r['sx'] + r['w'] / 2, r['sy'] + r['h'] / 2
        els = self.all(sel, text)
        field = bool(els) and get(els[0], 'AXRole') == 'AXTextField'
        if field:
            x = r['sx'] + min(24, r['w'] / 2)           # a text field: press near its start
        for _ in range(3):
            self._press(x, y)
            if not field:
                break
            time.sleep(0.25)
            if get(self.all(sel, text)[0], 'AXFocused'):
                break
        return True

    def type(self, text):
        self.front()
        for ch in text:
            for down in (True, False):
                ev = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                Quartz.CGEventKeyboardSetUnicodeString(ev, len(ch), ch)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
            time.sleep(0.05)
        return True

    def fill(self, sel, text):
        """Press into the field and type, then check the words arrived (a window that has only just opened can miss
        the first keys); once more if they didn't."""
        for _ in range(3):
            self.click(sel)
            self.type(text)
            time.sleep(0.3)
            els = self.all(sel)
            got = str(get(els[0], 'AXValue') or '') if els else ''
            if len(got) >= len(text):
                return True
            self.click(sel)
            for down in (True, False):                   # select all, so the retry replaces what landed
                ev = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                Quartz.CGEventSetFlags(ev, Quartz.kCGEventFlagMaskCommand)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
            time.sleep(0.2)
        raise RuntimeError(f'could not type into {sel}')

    def shot(self, path):
        """The page alone: the window captured, then cut to the page's box (the window's title bar left out)."""
        tmp = tempfile.mktemp(suffix='.png')
        subprocess.run(['screencapture', '-x', '-o', '-l', str(self.wid), tmp], check=True)
        wx, wy, ww, wh = frame(self.window())
        ax, ay, aw, ah = frame(self.area())
        url = Quartz.CFURLCreateWithFileSystemPath(None, tmp, Quartz.kCFURLPOSIXPathStyle, False)
        src = Quartz.CGImageSourceCreateWithURL(url, None)
        img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
        k = Quartz.CGImageGetWidth(img) / ww                      # 2 on a Retina screen
        cut = Quartz.CGImageCreateWithImageInRect(img, Quartz.CGRectMake((ax - wx) * k, (ay - wy) * k, aw * k, ah * k))
        out = Quartz.CFURLCreateWithFileSystemPath(None, path, Quartz.kCFURLPOSIXPathStyle, False)
        dest = Quartz.CGImageDestinationCreateWithURL(out, 'public.png', 1, None)
        Quartz.CGImageDestinationAddImage(dest, cut, None)
        Quartz.CGImageDestinationFinalize(dest)
        return {'w': Quartz.CGImageGetWidth(cut), 'h': Quartz.CGImageGetHeight(cut)}


def serve():
    win = Window()
    for line in sys.stdin:
        try:
            q = json.loads(line)
            op = q['op']
            if op == 'find':
                v = win.find(q.get('host', 'groundworkfinance.app'))
            elif win.app is None:
                raise RuntimeError('no bank window')
            elif op == 'has':
                v = bool(win.all(q['sel'], q.get('text', '')))
            elif op == 'rect':
                v = win.rect(q['sel'], q.get('text', ''), q.get('scroll', False))
            elif op == 'click':
                v = win.click(q['sel'], q.get('text', ''))
            elif op == 'type':
                v = win.fill(q['sel'], q['text']) if q.get('sel') else win.type(q['text'])
            elif op == 'text':
                els = win.all(q['sel'])
                v = Window.words(els[0]) if els else ''
            elif op == 'url':
                v = str(get(win.area(), 'AXURL') or '')
            elif op == 'size':
                f = frame(win.area())
                v = {'w': f[2], 'h': f[3]}
            elif op == 'title':
                v = str(get(win.window(), 'AXTitle') or '')
            elif op == 'shot':
                v = win.shot(q['path'])
            else:
                raise RuntimeError('unknown op ' + op)
            out = {'ok': True, 'value': v}
        except Exception as e:                       # noqa: BLE001 - the answer says what went wrong
            out = {'ok': False, 'error': f'{type(e).__name__}: {e}'}
        sys.stdout.write(json.dumps(out) + '\n')
        sys.stdout.flush()


if __name__ == '__main__':
    if not AS.AXIsProcessTrusted():
        sys.stderr.write('macbank: this program needs Accessibility permission (System Settings -> Privacy & Security)\n')
    serve()
