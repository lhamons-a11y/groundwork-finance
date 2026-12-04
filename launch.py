"""
Groundwork — Cross-platform launcher
"""

import sys
import os
import re
# Before anything can import numpy: OpenBLAS reserves memory per processor thread (620 MB measured on 20 threads) and
# Groundwork does no numpy maths. See core/engine.py (the 8 GB floor, ENGINE_REPLACEMENT.md s9).
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import threading
import time
import logging
from pathlib import Path


def _get_base_dir():
    """
    Return the directory containing our app files.
    - When frozen by PyInstaller: sys._MEIPASS (the temp bundle dir)
    - When running from source: the directory containing launch.py
    """
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return Path(sys._MEIPASS)
    return Path(__file__).parent.resolve()


# AppleScript literals need escaped backslashes and quotes. chr(92) is a
# backslash - written this way so the escaping is readable rather than a wall
# of doubled slashes.
_BS = chr(92)


def _applescript_str(s):
    """Quote a Python string as an AppleScript literal, newlines included.

    AppleScript has no backslash-n escape, so multi-line text has to be joined
    with `return` between one literal per line.
    """
    def lit(x):
        return '"' + x.replace(_BS, _BS + _BS).replace('"', _BS + '"') + '"'
    return ' & return & '.join(lit(line) for line in s.splitlines() or [''])


def _show_error_dialog(title, msg):
    """Show a native error box using nothing but the standard library.

    This runs when startup has already failed - sometimes *because* an import
    failed - so it must not depend on anything that could be the broken thing.
    tkinter was the previous answer, and it cost roughly 8MB of tcl/tk in every
    bundle to draw three dialogs. ctypes and osascript cost nothing and are
    always present on their platforms.

    stderr always gets the message. The dialog is a bonus for a user who
    double-clicked an icon and has no console to read.
    """
    print(msg, file=sys.stderr)
    try:
        if sys.platform == 'win32':
            import ctypes
            MB_OK, MB_ICONERROR, MB_SETFOREGROUND = 0x0, 0x10, 0x10000
            ctypes.windll.user32.MessageBoxW(
                None, str(msg), str(title), MB_OK | MB_ICONERROR | MB_SETFOREGROUND)
        elif sys.platform == 'darwin':
            import subprocess
            subprocess.run(
                ['osascript', '-e',
                 'display dialog %s with title %s buttons {"OK"} '
                 'default button "OK" with icon stop'
                 % (_applescript_str(msg), _applescript_str(title))],
                check=False, timeout=300)
        else:
            import shutil
            import subprocess
            for tool, args in (
                ('zenity', ['--error', '--title', title, '--text', msg]),
                ('kdialog', ['--error', msg, '--title', title]),
            ):
                if shutil.which(tool):
                    subprocess.run([tool] + args, check=False, timeout=300)
                    break
    except Exception:
        pass    # stderr already carries it; never fail inside the failure path


def _folder_dialog_type():
    """FOLDER_DIALOG is deprecated in pywebview 6, and FileDialog.FOLDER does
    not exist in the 4.4 minimum this project declares. Accept either."""
    import webview
    fd = getattr(webview, 'FileDialog', None)
    if fd is not None and hasattr(fd, 'FOLDER'):
        return fd.FOLDER
    return webview.FOLDER_DIALOG



def _check_dependencies():
    errors = []
    try:
        import webview  # noqa
    except ImportError:
        errors.append("pywebview is not installed.\n  Fix: pip install pywebview")

    if errors:
        msg = "Groundwork cannot start:\n\n" + "\n\n".join(errors)
        print(msg, file=sys.stderr)
        _show_error_dialog("Groundwork - Missing dependencies", msg)
        sys.exit(1)


def _use_bundled_certificates():
    """Point HTTPS at the certificate list shipped in the app (Mac check 2026-10-31, issue 6).

    A frozen Python cannot find the Mac's own list, so every check failed with CERTIFICATE_VERIFY_FAILED - the update
    check, airfare, geocoding, prices - from at least 20 October. Setting SSL_CERT_FILE before anything opens a
    connection makes every ssl.create_default_context(), and so every urlopen, load certifi's list. Verification
    stays on; nothing falls back to an unchecked connection.
    """
    if os.environ.get('SSL_CERT_FILE'):
        return
    try:
        import certifi
        os.environ['SSL_CERT_FILE'] = certifi.where()
    except ImportError:
        logging.warning('certifi is not in this build - HTTPS checks will fail')


def _wait_for_flask(host='127.0.0.1', port=8765, timeout=30):
    """
    Confirms Groundwork's own Flask server is actually answering — not just
    that something is listening on the port. A bare TCP connect (the old
    check) succeeds instantly against a stale/zombie process left over from
    a previous crash, or any other app that happens to hold this port; the
    real Flask thread then fails in the background with "address already in
    use" while the webview opens against dead code, with no error ever
    surfaced. Hitting /api/health confirms it's genuinely our server.
    """
    import urllib.request
    import urllib.error
    deadline = time.time() + timeout
    url = f'http://{host}:{port}/api/health'
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(0.2)
    return False


def _flash_taskbar(w):
    """Windows only: flash the main window's taskbar button until it is clicked, if it could not take the front."""
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = int(w.native.Handle.ToInt64())

        class FLASHWINFO(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.UINT), ('hwnd', wintypes.HWND), ('dwFlags', wintypes.DWORD),
                        ('uCount', wintypes.UINT), ('dwTimeout', wintypes.DWORD)]
        if ctypes.windll.user32.GetForegroundWindow() == hwnd:
            return
        FLASHW_ALL, FLASHW_TIMERNOFG = 0x3, 0xC
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, FLASHW_ALL | FLASHW_TIMERNOFG, 0, 0)
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
    except Exception as e:
        logging.info('flash_taskbar: %s', e)


def _person_says_yes(url, words=None):
    """The person's Yes to an address, in the window's own dialog. No window or no answer is a no."""
    try:
        import link_guard
        import webview
        windows = getattr(webview, 'windows', None) or []
        return bool(windows) and windows[0].create_confirmation_dialog(*(words or link_guard.ask_words)(url)) is True
    except Exception:
        logging.exception('could not ask about an address')
        return False


class GroundworkAPI:
    def open_external(self, url: str):
        # Item 104: a crisis or help line's "Call" / "Text" button is tel: or sms: with digits only - the Mac hands it
        # to FaceTime or Messages (an iPhone nearby places it); nothing else but a web link opens.
        # Security audit 2026-11-05: an address can carry data out, so link_guard decides here, where the page's own
        # script cannot reach - Groundwork's known sites open, anything else waits for the person's Yes.
        import link_guard
        verdict = link_guard.decide(url)
        if verdict == link_guard.REFUSE or (verdict == link_guard.ASK and not _person_says_yes(url)):
            logging.info('open_external: an address was not opened')      # never the address: it may be the data
            return
        try:
            if sys.platform == 'win32':
                os.startfile(url)
            elif sys.platform == 'darwin':
                import subprocess
                subprocess.run(['open', url], check=False)
            else:
                import subprocess
                subprocess.run(['xdg-open', url], check=False)
        except Exception as e:
            logging.warning('open_external failed: %s', e)

    def bring_to_front(self):
        """Item 19 choice 5 (BANK_BROWSER.md section 9; Rob 2026-10-19: "B, user may also need to download another
        file"): when an import offer appears, Groundwork's main window comes forward over the bank window. The bank
        window stays open for the next download (savings, a card...), and nothing is sent to it. Where the system
        will not let a window take the front (Windows can refuse), the taskbar button flashes instead."""
        try:
            import webview
            windows = getattr(webview, 'windows', None) or []
            if not windows:
                return False
            w = windows[0]
            try:
                w.restore()                             # un-minimise; harmless when it isn't
            except Exception:
                pass
            w.show()
            w.on_top = True                             # raise over the bank window...
            w.on_top = False                            # ...without staying on top of everything after
            if sys.platform == 'win32':
                _flash_taskbar(w)
            return True
        except Exception as e:
            logging.warning('bring_to_front failed: %s', e)
            return False

    def pick_folder(self):
        """Folder picker via pywebview, the window layer the app already has.

        Previously tkinter, which meant shipping tcl/tk in every bundle to draw
        one dialog. pywebview is already present - it draws the whole UI.
        """
        try:
            import webview
            windows = getattr(webview, 'windows', None) or []
            if not windows:
                logging.warning('pick_folder: no webview window available')
                return None
            result = windows[0].create_file_dialog(_folder_dialog_type())
            if not result:
                return None
            return result[0] if isinstance(result, (list, tuple)) else str(result)
        except Exception as e:
            logging.warning('pick_folder failed: %s', e)
            return None


# ── Downloads folder watcher (auto-import) ────────────────────────────────────
# Watches the Downloads folder for bank files (.qfx/.ofx/.qbo/.qif/.csv) and
# statements (.pdf) and posts them to Flask's /api/auto-import/queue; the
# frontend polls /pending and OFFERS each one - nothing is previewed, parsed,
# extracted or sent to a model until the user says yes (BANK_BROWSER.md F7):
#   noticed -> offered -> chosen -> staged (the existing review) -> committed.
# A PDF is noticed by name only: its bytes are not read here at all.
# "The Downloads folder" is bank_window.downloads_dir(), the folder the bank
# window's Save dialog starts in (F6) - not Path.home()/'Downloads', which is a
# different folder when the user has moved it or runs a localised desktop. We watch RENAME (moved) events, not create: browsers download to a
# temp name (.crdownload/.part) and rename on completion, so the moved event
# fires exactly once, when the file is whole. Files Groundwork itself writes
# to Downloads (groundwork_export_*) are skipped.

_IMPORT_EXTENSIONS = {'.qfx', '.ofx', '.qbo', '.qif', '.csv'}
_STATEMENT_EXTENSIONS = {'.pdf'}
_MAX_IMPORT_BYTES  = 5 * 1024 * 1024  # 5MB — bank files are far smaller
_MAX_STATEMENT_BYTES = 25 * 1024 * 1024
_QUEUE_PORT = 8765                    # the app's own port; dev_server.py sets its own when it runs the watcher


def _queue_import_file(path: Path, seen: dict):
    name = path.name
    if name.lower().startswith('groundwork'):
        return  # our own export/backup — not a bank download
    suffix = path.suffix.lower()
    if suffix not in _IMPORT_EXTENSIONS and suffix not in _STATEMENT_EXTENSIONS:
        return  # everything else is ignored, never offered
    try:
        stat = path.stat()
    except OSError:
        return
    if seen.get(name) == stat.st_mtime_ns:
        return  # already queued this exact file version
    if suffix in _STATEMENT_EXTENSIONS:
        if 0 < stat.st_size <= _MAX_STATEMENT_BYTES:
            _post_queue_item({'filename': name, 'path': str(path), 'kind': 'statement'})
            seen[name] = stat.st_mtime_ns
        return
    if stat.st_size > _MAX_IMPORT_BYTES or stat.st_size == 0:
        return
    try:
        raw = path.read_bytes()
    except OSError as e:
        logging.warning('auto-import: could not read %s: %s', name, e)
        return
    # Bank exports are often Windows-1252/Latin-1 (curly quotes, accented
    # merchant names), not UTF-8. Try the two most likely encodings before
    # falling back to lossy replacement — errors='replace' as the FIRST
    # attempt would silently substitute U+FFFD for perfectly valid cp1252
    # bytes instead of decoding them correctly.
    try:
        content = raw.decode('utf-8')
    except UnicodeDecodeError:
        try:
            content = raw.decode('cp1252')
        except UnicodeDecodeError:
            content = raw.decode('utf-8', errors='replace')
            logging.warning('auto-import: %s has an unrecognized encoding — some characters may be corrupted', name)

    import hashlib
    # The hash of the RAW bytes on disk (H1), not of the decoded text the page
    # rebuilds a File from - only the raw bytes identify what was downloaded.
    sha256 = hashlib.sha256(raw).hexdigest()
    if _post_queue_item({'filename': name, 'content': content, 'path': str(path), 'sha256': sha256}):
        seen[name] = stat.st_mtime_ns


def _post_queue_item(item):
    """POST one noticed file to the queue. True if it was accepted."""
    name = item.get('filename', '')
    try:
        import json as _json
        import urllib.request
        import server as _server  # same process — share the session token
        req = urllib.request.Request(
            f'http://127.0.0.1:{_QUEUE_PORT}/api/auto-import/queue',
            data=_json.dumps(item).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'X-GW-Token':   _server._GW_TOKEN,
            },
            method='POST',
        )
        urllib.request.urlopen(req, timeout=5)
        logging.info('auto-import: queued %s', name)
        return True
    except Exception as e:
        logging.warning('auto-import: queue failed for %s: %s', name, e)
        return False


def _start_downloads_watcher():
    """Start the watchdog observer. Silently unavailable if watchdog missing."""
    try:
        from watchdog.observers import Observer
        from watchdog.events import FileSystemEventHandler
    except ImportError:
        logging.info('auto-import: watchdog not installed — watcher disabled')
        return None

    from bank_window import downloads_dir
    downloads = downloads_dir()
    if not downloads.is_dir():
        logging.info('auto-import: no Downloads folder found — watcher disabled')
        return None
    # Read the folder once before watching it (Mac check 2026-10-31, issue 1). On macOS a build with a new signature
    # is asked again for Downloads, and the watch call waits for that answer holding Python's lock, so every thread in
    # the app stopped with it. os.listdir lets go of the lock while it waits, and a refusal is an answer, not a hang.
    try:
        os.listdir(downloads)
    except OSError as e:
        logging.info('auto-import: Downloads cannot be read (%s) — watcher disabled', e)
        return None

    seen = {}

    class _Handler(FileSystemEventHandler):
        def on_moved(self, event):
            # Browser finished a download: temp name → final name
            if not event.is_directory:
                _queue_import_file(Path(event.dest_path), seen)

    observer = Observer()
    observer.schedule(_Handler(), str(downloads), recursive=False)
    observer.daemon = True
    observer.start()
    logging.info('auto-import: watching %s', downloads)
    return observer


def _start_engine():
    """Load the local AI model if the user's AI setting is on (ENGINE_REPLACEMENT.md R-a).

    The engine runs inside this process (core/engine.py): no separate AI program, no second process, no port. Loading happens on
    the engine's own background thread after the CPU check and the model's SHA-256 check, so the window never waits
    for it. With AI off nothing is loaded at all - not even the runtime library.
    """
    try:
        import server
        server.engine_launch()
    except Exception:
        logging.exception('local AI engine did not start (AI will be unavailable; everything else works)')


def _stop_engine():
    """Release the model when Groundwork closes (R-a) - explicitly, not left to process teardown."""
    try:
        from core import engine
        engine.stop()
        logging.info('local AI engine released')
    except Exception:
        logging.exception('local AI engine did not stop cleanly')


_SIGTERM_GRACE_S = 15            # how long a closing window may take before the engine is released and the process exits


def _close_on_sigterm(window):
    """SIGTERM closes Groundwork the way its close button does (item 33 Q6, ENGINE_OTHER_PLATFORMS.md section 7).

    A desktop sends SIGTERM at log-out; by default it ends the process at once, so the model was left to process
    teardown and the atexit hooks never ran (R-a: released explicitly). The window is closed instead, webview.start()
    returns, and main() releases the engine as on any close. Windows closes with a window message, not a signal.
    On Linux PyGObject wakes the GTK loop on a signal, so the Python handler runs. The Cocoa loop on macOS runs no
    Python handler while idle; the signal still reaches the wakeup socket, and a thread reading it closes the window.
    """
    if sys.platform == 'win32':
        return
    import signal
    import socket
    closing = threading.Event()

    def close():
        if closing.is_set():
            return
        closing.set()
        if not window.events.shown.is_set():         # no window yet to close: release the engine and leave
            logging.info('SIGTERM before the window was shown: releasing the engine and exiting')
            _stop_engine()
            os._exit(0)
            return
        logging.info('SIGTERM: closing the window, as its close button does')

        def stuck():                                  # a window that never closes must not make SIGTERM a no-op
            logging.warning('the window did not close within %s s of SIGTERM: releasing the engine and exiting',
                            _SIGTERM_GRACE_S)
            _stop_engine()
            os._exit(0)
        timer = threading.Timer(_SIGTERM_GRACE_S, stuck)
        timer.daemon = True
        timer.start()
        try:
            window.destroy()
        except Exception:
            logging.exception('the window did not close on SIGTERM')
            _stop_engine()
            os._exit(0)

    signal.signal(signal.SIGTERM, lambda _signum, _frame: close())
    reader, writer = socket.socketpair()
    writer.setblocking(False)
    # Both ends kept for the life of the process: as locals they were closed when this returned, leaving the wakeup fd
    # pointing at a closed (and on Linux reusable) descriptor - found by s61 driving the macOS path.
    _close_on_sigterm.sockets = (reader, writer)
    signal.set_wakeup_fd(writer.fileno())

    def watch():
        while True:
            got = reader.recv(16)
            if not got:
                return
            if int(signal.SIGTERM) in got:
                close()
    threading.Thread(target=watch, daemon=True, name='groundwork-sigterm').start()


def _tighten_data_files():
    """The database, its backups and the logs, readable by this user only (Mac check 2026-10-31, issue 12).

    main() sets the umask, so what Groundwork writes from now on is made that way; this catches what an earlier
    build left at 644. The data folder itself was already 700. Not encryption: FileVault is what protects the disk.
    """
    if os.name != 'posix':
        return
    try:
        from core.database import DATA_DIR
        for f in [*DATA_DIR.glob('*'), *DATA_DIR.glob('backups/*')]:
            if f.is_file() and f.stat().st_mode & 0o077:
                f.chmod(0o600)
    except OSError as e:
        logging.warning('could not tighten the data files: %s', e)


# ── Quiet updates (gw 2.0/UPDATES_AND_WATCH.md, U1-U5 ruled 2026-11-19) ────────────────────────────────────────────
# A patch downloaded while Groundwork was open is applied here, at the next start, before the server is imported.
# This file and core/updater.py are the bootstrap: they change only with a full release.
_PATCH = {'dir': None, 'data': None}


def _data_dir():
    """Groundwork's data folder - core/database.py's rule, worked out here so nothing of core is imported first."""
    override = os.environ.get('GROUNDWORK_DATA_DIR')
    if override:
        return Path(override)
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local')) / 'Groundwork'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'Groundwork'
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')) / 'Groundwork'


def _apply_quiet_update():
    try:
        from core import updater
        dd = _data_dir()
        dd.mkdir(parents=True, exist_ok=True)
        applied = updater.apply_staged(dd)
        if applied:
            logging.info('quiet update: applied %s', applied)
        p = updater.active_patch(dd)
        if p:
            updater.install_import_hook(p)
            logging.info('quiet update: running %s', p.name)
        _PATCH.update(dir=p, data=dd)
    except Exception:                                   # noqa: BLE001 - an update never stops Groundwork starting
        logging.exception('quiet update: could not be applied; running the build as installed')


def _roll_back_and_restart(why):
    """The patched server didn't start: back to what ran before, and start again (U: rolls back by itself)."""
    from core import updater
    bad = updater.roll_back(_PATCH['data'], why)
    logging.error('quiet update: %s failed to start (%s); rolled back', bad, why)
    os.execv(sys.executable, [sys.executable] + sys.argv[1:] if getattr(sys, 'frozen', False)
             else [sys.executable] + sys.argv)


_shut_down_once = threading.Lock()
_shut_down_done = False


def _shut_down():
    """What Groundwork does as it closes, once, whichever way it closes: the engine released, then a full release
    installed. Called after webview.start() returns (the window was closed) and, on macOS, from the app's
    will-terminate notification (Quit / Cmd+Q), where webview.start() never returns."""
    global _shut_down_done
    with _shut_down_once:
        if _shut_down_done:
            return
        _shut_down_done = True
    _stop_engine()
    _install_release_on_quit()             # a full release goes in now, once the window is closed


def _close_on_app_quit():
    """Quit / Cmd+Q on macOS releases the engine before the process exits (crash reports 2026-11-15..21).

    Quit goes through -[NSApplication terminate:], which calls exit() from inside the Cocoa loop: webview.start()
    never returns, so the release after it never ran and Python's atexit hooks never ran either. The model's Metal
    buffers were still held when ggml-metal's static destructor freed the device, and ggml aborted
    (ggml_metal_rsets_free -> ggml_abort, SIGABRT) - 'Groundwork quit unexpectedly' on every Quit. AppKit posts
    NSApplicationWillTerminateNotification on the main thread just before exit(); the same shutdown runs there.
    """
    if sys.platform != 'darwin':
        return
    try:
        import AppKit
        import Foundation

        def will_terminate(_note):
            logging.info('Quit: releasing the engine before the app exits')
            _shut_down()
            try:
                from bank_window import close_all_bank_windows    # atexit does not run on this path
                close_all_bank_windows()
            except Exception:
                logging.exception('bank windows did not close at Quit')

        center = Foundation.NSNotificationCenter.defaultCenter()
        # Kept for the life of the process: the observer token must outlive this function.
        _close_on_app_quit.token = center.addObserverForName_object_queue_usingBlock_(
            AppKit.NSApplicationWillTerminateNotification, None, None, will_terminate)
    except Exception:
        logging.exception('Quit will not release the engine early (the will-terminate observer was not installed)')


def _install_release_on_quit():
    try:
        from core import updater
        plat = 'macos' if sys.platform == 'darwin' else 'windows' if os.name == 'nt' else 'linux'
        app = None
        if plat == 'macos' and getattr(sys, 'frozen', False):
            app = str(Path(sys.executable).resolve().parents[2])          # .../Groundwork.app/Contents/MacOS/x
        r = updater.install_on_quit(_data_dir(), plat, app)
        if r:
            logging.info('quiet update: at quit, %s', r)
    except Exception:                                   # noqa: BLE001
        logging.exception('quiet update: the release could not be installed at quit')


def _start_server(base_dir: Path):
    try:
        # ── Path setup ────────────────────────────────────────────────────────
        # Add base_dir to sys.path so server.py and core/ are importable
        base_str = str(base_dir)
        if base_str not in sys.path:
            sys.path.insert(0, base_str)

        # Also add core/ explicitly so 'from core.database import ...' works
        core_str = str(base_dir / 'core')
        if core_str not in sys.path:
            sys.path.insert(0, core_str)

        static_folder = str(base_dir / 'static')
        if _PATCH['dir'] is not None and (_PATCH['dir'] / 'static').is_dir():
            static_folder = str(_PATCH['dir'] / 'static')       # quiet update: the patch's pages

        # ── Import and start Flask ────────────────────────────────────────────
        from server import create_app, serve
        flask_app = create_app(static_folder=static_folder)
        _tighten_data_files()
        logging.getLogger('werkzeug').setLevel(logging.WARNING)

        # One serving path for every entry point (server.serve). The packaged
        # app used to run Flask's development server, which is what made a
        # loopback request cost 250ms as often as 45ms.
        serve(flask_app, host='127.0.0.1', port=8765)

    except Exception as e:
        # Log the real error so we can diagnose it
        logging.exception('Flask failed to start: %s', e)
        # Write to a log file in the user's data dir so we can read it
        try:
            import traceback
            log_dir = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Groundwork'
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / 'startup_error.log', 'w') as f:
                # Rob 2026-11-27: a failed database protection is named first, so the error dialog (which shows the
                # log's first 800 characters) leads with it.
                if type(e).__name__ == 'DatabaseProtectionError':
                    f.write(f"{e}\n\n")
                f.write(f"Flask startup error:\n{traceback.format_exc()}\n")
                f.write(f"\nsys.path: {sys.path}\n")
                f.write(f"base_dir: {base_dir}\n")
                f.write(f"base_dir exists: {base_dir.exists()}\n")
                f.write(f"static exists: {(base_dir / 'static').exists()}\n")
                f.write(f"server.py exists: {(base_dir / 'server.py').exists()}\n")
        except Exception:
            pass


MAIN_PAGE = 'http://127.0.0.1:8765/'


def microphone_answer(kind_is_microphone, uri, allowed_at):
    """Whether the window answers a permission request itself: only the microphone, only for Groundwork's own page,
    and only once the person's yes is on record (server.MICROPHONE_SETTING). Anything else is left to the window's own
    question. Kept apart from the window code so s272 can hold it without a window."""
    return bool(kind_is_microphone and str(uri or '').startswith(MAIN_PAGE) and allowed_at)


def _keep_window_home(window, api):
    """Security audit 2026-11-05, gap 3: the main window stays on Groundwork's own pages, and every other way out goes
    through open_external. The page's policy cannot do this: no CSP rule limits navigation.

    Two ways out. A new window (window.open, target=_blank): pywebview hands it to webbrowser.open, so that is sent to
    open_external, on its own thread because pywebview calls it on the window's thread and a dialog must not block
    that. The window itself going elsewhere (location=, a plain link): it is cancelled before anything is sent, on every
    platform (gw 2.0/SECURITY_AUDIT_2026_11.md). A Mac and Linux keep a way home too, in case the cancel could not be put
    in place: that one brings the window back when the page has loaded, after the request has gone."""
    import threading
    import webbrowser
    import link_guard
    port = 8765

    def outside(url, *_a, **_k):
        threading.Thread(target=api.open_external, args=(url,), daemon=True).start()
        return True
    webbrowser.open = outside

    # A bank window can carry an address out too: a link it has not opened before waits for the person's Yes (server's
    # _bank_link_approved). Set here, in the program that has a window to ask in; without one nothing is asked.
    import bank_window
    bank_window.ASK_PERSON = lambda url: _person_says_yes(url, link_guard.bank_ask_words)

    if sys.platform == 'darwin':
        _hold_window_mac(window, port)
        _no_webrtc_mac(window)
    elif sys.platform.startswith('linux'):
        _hold_window_gtk(window, port)

    hooked = []

    def on_loaded(*_):
        if sys.platform != 'win32':
            try:
                here = window.get_current_url()
                if here and not link_guard.stays_home(here, port):
                    window.load_url(f'http://127.0.0.1:{port}/')
            except Exception:
                logging.exception('could not bring the window home')
            return
        if hooked:
            return
        try:
            from System import Func, Type
            form = window.native
            core = form.browser.webview.CoreWebView2

            def on_navigating(_sender, args):
                try:
                    if not link_guard.stays_home(str(args.Uri), port):
                        args.Cancel = True
                        logging.warning('the window was stopped from leaving Groundwork')   # never the address
                except Exception:
                    args.Cancel = True          # a guard that cannot read the address says no
                    logging.exception('window navigation check')

            def add():
                core.NavigationStarting += on_navigating

            form.Invoke(Func[Type](add))
            hooked.append(True)
        except Exception:
            logging.exception('could not keep the window on its own pages')

    window.events.loaded += on_loaded


def _no_webrtc_mac(window):
    """WebRTC reaches any address over UDP and the page's policy does not stop it; Groundwork does not use it. Measured
    2026-11-06 on a real WKWebView: with the page's policy, and with webrtc 'block' added, packets reached an outside
    listener; with this switch RTCPeerConnection does not exist, in a fresh frame either, and none did. The switch is a
    private WebKit setting, so a macOS that drops it is logged and not fatal; s287 can hold only the wiring."""
    def off(*_):
        try:
            import WebKit
            from webview.platforms.cocoa import BrowserView
            prefs = BrowserView.instances[window.uid].webview.configuration().preferences()
            found = [f for f in WebKit.WKPreferences._features() if f.key() == 'PeerConnectionEnabled']
            for f in found:
                prefs._setEnabled_forFeature_(False, f)
            if not found:
                logging.warning('WebRTC could not be turned off: this macOS does not name the setting')
        except Exception:
            logging.exception('could not turn WebRTC off (macOS)')
    window.events.before_show += off


def _hold_window_mac(window, port):
    """WebKit asks the navigation delegate before it sends a request, for every frame and every redirect. Groundwork
    answers first, for its own window, and passes what may go on to pywebview's answer. WKNavigationActionPolicyCancel
    is 0. A check that cannot read the address says no; the address is never logged, because it may be the data."""
    try:
        import objc
        import link_guard
        from webview.platforms.cocoa import BrowserView
        sel = b'webView:decidePolicyForNavigationAction:decisionHandler:'
        delegate = BrowserView.BrowserDelegate
        pywebview_answer = delegate.webView_decidePolicyForNavigationAction_decisionHandler_.callable
        objc.registerMetaDataForSelector(b'NSObject', sel, {'arguments': {4: {'callable': {
            'retval': {'type': b'v'}, 'arguments': {0: {'type': b'^v'}, 1: {'type': b'q'}}}}}})

        def answer(self, webview, action, handler):
            try:
                ours = BrowserView.get_instance('webview', webview).pywebview_window is window
                may_go = not ours or link_guard.window_may_go(
                    str(action.request().URL().absoluteString()), port, action.targetFrame() is None)
            except Exception:
                may_go = False
                logging.exception('window navigation check')
            if not may_go:
                logging.warning('the window was stopped from leaving Groundwork')   # never the address
                handler(0)
                return
            pywebview_answer(self, webview, action, handler)
        objc.classAddMethods(delegate, [objc.selector(answer, selector=sel, signature=b'v@:@@@?')])
    except Exception:
        logging.exception('could not keep the window on its own pages (macOS)')


def _hold_window_gtk(window, port):
    """WebKitGTK sends 'decide-policy' before it sends a request, for every frame, and pywebview answers it in
    BrowserView.on_navigation. Groundwork answers first, for its own window, and passes what may go on to pywebview. This
    goes on the class before the window exists, so no page runs ahead of it. A check that cannot read the address says
    no; the address is never logged, because it may be the data."""
    try:
        import gi
        gi.require_version('WebKit2', '4.1')
        from gi.repository import WebKit2
        import link_guard
        from webview.platforms.gtk import BrowserView
        pywebview_answer = BrowserView.on_navigation

        def answer(self, webview, decision, decision_type):
            if type(decision) is WebKit2.NavigationPolicyDecision:
                try:
                    act = decision.get_navigation_action()
                    may_go = self.pywebview_window is not window or link_guard.window_may_go(
                        act.get_request().get_uri(), port, act.get_frame_name() == '_blank')
                except Exception:
                    may_go = False
                    logging.exception('window navigation check')
                if not may_go:
                    logging.warning('the window was stopped from leaving Groundwork')   # never the address
                    decision.ignore()
                    return True
            return pywebview_answer(self, webview, decision, decision_type)
        BrowserView.on_navigation = answer
    except Exception:
        logging.exception('could not keep the window on its own pages (Linux)')


def _keep_microphone_answer(window):
    """Rob 2026-10-31: the microphone's yes is recorded and kept. The window opens private (pywebview's default), so
    WebView2 forgets its own answer when Groundwork closes; the yes the page recorded answers the next request instead.
    Windows here; macOS and Linux below (item 116 V18). Any failure leaves the question as it was."""
    if sys.platform == 'darwin':
        return _keep_microphone_answer_mac(window)
    if sys.platform.startswith('linux'):
        return _keep_microphone_answer_gtk(window)
    if sys.platform != 'win32':
        return
    hooked = []

    def on_loaded(*_):
        if hooked:
            return
        try:
            from System import Func, Type
            from Microsoft.Web.WebView2.Core import CoreWebView2PermissionKind, CoreWebView2PermissionState
            form = window.native
            core = form.browser.webview.CoreWebView2

            def on_permission(_sender, args):
                try:
                    from server import microphone_allowed
                    if microphone_answer(args.PermissionKind == CoreWebView2PermissionKind.Microphone, args.Uri,
                                         microphone_allowed()):
                        args.State = CoreWebView2PermissionState.Allow
                except Exception:
                    logging.exception('microphone answer')       # the window's own question still shows

            def add():
                core.PermissionRequested += on_permission

            form.Invoke(Func[Type](add))
            hooked.append(True)
        except Exception:
            logging.exception('could not keep the microphone answer')

    window.events.loaded += on_loaded


# Item 116 V18 (Rob 2026-10-31: "if the assistant worked in Windows and the code is the same why would it work
# differently on a Mac?"): the same kept yes, answered through each system's own window. pywebview answers neither.
# WRITTEN WITHOUT THE HARDWARE - proven only on a Mac and a Linux machine with a microphone (VOICE_ASSISTANT.md V18).

def _keep_microphone_answer_mac(window):
    """WKWebView asks its UI delegate (WKUIDelegate, macOS 12+); pywebview's BrowserDelegate has no answer, so WebKit
    asks the person every launch. Groundwork adds the one method: grant the microphone (WKMediaCaptureTypeMicrophone, 1)
    for its own page when the yes is on record, else WKPermissionDecisionPrompt (0) - the window's own question."""
    try:
        import objc
        from webview.platforms.cocoa import BrowserView
        sel = b'webView:requestMediaCapturePermissionForOrigin:initiatedByFrame:type:decisionHandler:'
        # the decision handler is a block taking one NSInteger (WKPermissionDecision); indices count self and _cmd
        objc.registerMetaDataForSelector(b'NSObject', sel, {'arguments': {6: {'callable': {
            'retval': {'type': b'v'}, 'arguments': {0: {'type': b'^v'}, 1: {'type': b'q'}}}}}})

        def answer(self, webview, origin, frame, kind, handler):
            decision = 0
            try:
                from server import microphone_allowed
                uri = '%s://%s:%s/' % (origin.protocol(), origin.host(), origin.port())
                decision = 1 if microphone_answer(kind == 1, uri, microphone_allowed()) else 0
            except Exception:
                logging.exception('microphone answer')
            handler(decision)
        objc.classAddMethods(BrowserView.BrowserDelegate,
                             [objc.selector(answer, selector=sel, signature=b'v@:@@@q@?')])
    except Exception:
        logging.exception('could not keep the microphone answer (macOS)')


def _keep_microphone_answer_gtk(window):
    """WebKitGTK sends 'permission-request'; pywebview handles none, so the default applies. Groundwork allows a
    microphone-only request for its own page when the yes is on record, and leaves every other request alone."""
    def on_shown(*_):
        try:
            from gi.repository import GLib, WebKit2
            from webview.platforms.gtk import BrowserView
            view = BrowserView.instances[window.uid].webview

            def on_permission(webview, request):
                try:
                    from server import microphone_allowed
                    mic_only = (isinstance(request, WebKit2.UserMediaPermissionRequest)
                                and WebKit2.user_media_permission_is_for_audio_device(request)
                                and not WebKit2.user_media_permission_is_for_video_device(request))
                    if microphone_answer(mic_only, webview.get_uri(), microphone_allowed()):
                        request.allow()
                        return True
                except Exception:
                    logging.exception('microphone answer')
                return False                                 # the window's own handling

            GLib.idle_add(lambda: view.connect('permission-request', on_permission) and False)
        except Exception:
            logging.exception('could not keep the microphone answer (Linux)')

    window.events.shown += on_shown


def main():
    # The bank window (BANK_BROWSER.md F1) is this same executable started with
    # --bank-window. It is dispatched before ANYTHING else - no Flask, no
    # watcher, no AI engine, no database, no token - so a bank process can never
    # become a second Groundwork. It takes the URL on stdin and nothing else.
    if '--bank-window' in sys.argv[1:]:
        from bank_window import child_main
        sys.exit(child_main())
    # The bank agent's window (BANK_AGENT.md, item 57): the same kind of process, dispatched just as early, with its
    # mode on the command line and the account's link on stdin. Everything it may do to a page is in bank_agent_window.py.
    # The engine's fitting test (GPU_ENGINE.md G3, item 95): one device, in its own process, so a graphics driver
    # that crashes ends only that test. Dispatched as early as the bank windows: no Flask, no window, no database.
    if '--engine-probe' in sys.argv[1:]:
        from core.engine_fit import probe_main
        sys.exit(probe_main(sys.argv[sys.argv.index('--engine-probe') + 1:]))
    if '--bank-agent' in sys.argv[1:]:
        from bank_agent_window import child_main as agent_main
        args = sys.argv[sys.argv.index('--bank-agent') + 1:]
        sys.exit(agent_main(args[0] if args else ''))

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )

    _check_dependencies()
    if os.name == 'posix':
        os.umask(0o077)             # issue 12: every file Groundwork writes is this user's alone
    _use_bundled_certificates()

    import webview

    base_dir = _get_base_dir()
    _apply_quiet_update()                  # before the server is imported: a staged patch takes effect now

    # Start Flask
    server_thread = threading.Thread(
        target=_start_server,
        args=(base_dir,),
        daemon=True,
        name='groundwork-flask',
    )
    server_thread.start()

    # Wait for Flask to be ready
    flask_ready = _wait_for_flask(timeout=30)

    if not flask_ready and _PATCH['dir'] is not None:
        _roll_back_and_restart('the server did not start within 30 seconds')
    if flask_ready and _PATCH['dir'] is not None:
        from core import updater
        updater.started_ok(_PATCH['data'])

    if not flask_ready:
        # Read the error log if it was written
        error_detail = ''
        try:
            log_path = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Groundwork' / 'startup_error.log'
            if log_path.exists():
                error_detail = '\n\nError details:\n' + log_path.read_text()[:800]
        except Exception:
            pass

        _show_error_dialog(
            "Groundwork - Startup Error",
            "Groundwork's server did not start.\n\n"
            "A log file has been written to:\n"
            r"%LOCALAPPDATA%\Groundwork\startup_error.log"
            "\n\nPlease send that file to support@groundworkfinance.app"
            + error_detail)
        sys.exit(1)

    _start_engine()

    api    = GroundworkAPI()

    import server as _server
    window = webview.create_window(
        title='Groundwork',
        # The page key opens the page once and is traded for a cookie only this window holds (issue 2).
        url=f'http://127.0.0.1:8765/?k={_server._GW_PAGE_KEY}',
        js_api=api,
        width=1280,
        height=820,
        min_size=(900, 600),
    )

    _keep_microphone_answer(window)
    _keep_window_home(window, api)
    _close_on_sigterm(window)

    # Groundwork exiting closes every bank window it opened (F2).
    import atexit
    from bank_window import close_all_bank_windows
    atexit.register(close_all_bank_windows)

    # The Downloads auto-import watcher starts once the window is up, on its own thread: a macOS permission
    # question about Downloads must never stand between the user and the window (issue 1).
    def _watch_after_shown():
        window.events.shown.wait(30)
        _start_downloads_watcher()
    threading.Thread(target=_watch_after_shown, daemon=True, name='groundwork-downloads').start()

    # Quiet updates: check, download and keep new versions in the background - never applied while open (U1)
    threading.Thread(target=_server.quiet_update_loop, daemon=True, name='groundwork-updates').start()

    _close_on_app_quit()
    webview.start(debug=False)
    _shut_down()


if __name__ == '__main__':
    main()
