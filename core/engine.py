"""Groundwork's local AI engine: the model runs inside this process (ENGINE_REPLACEMENT.md, item 31).

Rob, 2026-10-02: Ollama is gone from both lines. llama-cpp-python and the exact tested quantized phi3.5 file are the
one engine. The model ships inside Groundwork, loads at launch only when AI is enabled (R-a), and is released when
Groundwork closes. CPU always; a graphics chip only when fitting chose it (item 95, core/engine_fit.py). A machine that cannot run the model gets
AI unavailable, said honestly - never a fallback service, never a crash of the rest of the app.

    Groundwork -> local engine -> model          (no port, no second process, no network)

What this module guarantees:
  - nothing is loaded until start() is called, and start() is only called by the launcher (or a toggle in the running
    app) when the user's AI setting is on; tests never load the model unless they ask to
  - the processor is checked BEFORE llama_cpp is imported: the CPU build uses AVX2/FMA unconditionally, and an
    illegal-instruction fault inside this process would take the whole app down, not just AI
  - the model file's SHA-256 must match the file that was tested, or it is not loaded
  - one call at a time (a lock); Ollama used to queue calls for us
  - stop() releases the model; the launcher calls it when the window closes
"""
import json
import gc
import hashlib
import logging
import os

# numpy (imported by llama_cpp) brings OpenBLAS, which reserves a buffer per processor thread: measured 620 MB on a
# 20-thread machine. Groundwork does no numpy maths - the model runs in llama.cpp's own kernels - so one thread
# changes nothing the model writes (verified: identical text) and frees that memory. Must be set before numpy loads;
# launch.py sets it first thing too. setdefault: a developer's own setting wins.
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import platform
import sys
import threading
import time
from pathlib import Path

MODEL_FILE = 'phi3.5-mini-instruct-q4.gguf'
# The exact artifact tested (MODEL_PLACEMENT.md: the runtime spike and the voice A/B ran on it). Pinned; the licence
# and provenance check on this file is a release gate (ruling 8).
MODEL_SHA256 = 'b5374915da534cb93df39f03bd4f2cd5a0c533df0d5e21957dc9556c260be9eb'
# Context window and cache: the configuration the voice was validated on, chosen by measurement (2026-10-02,
# llama-cpp-python 0.3.35, CPU, ENGINE_REPLACEMENT.md s7):
#   memory (process private, model loaded)   4096 f16 cache 4.53 GB | 2048 f16 3.63 GB | 4096 q8_0 + flash 3.61 GB
#   voice A/B, 20 seeds x 6 real cases        f16 cache: gate pass 38/120, R8 violations 0   (as recorded then)
#                                             q8_0 + flash: gate pass 30/120, R8 violations 2   <- disqualified
# R8 (a figure not in the findings) is the cardinal rule, so the 8-bit cache is out even though it saves ~0.9 GB.
# Item 97 U5 (RUNAWAY_ANSWERS.md, 2026-10-18): the 0/120 above does not reproduce. Re-measured on the processor, the
# voice_discipline_test.py harness (20 seeds x 6 cases, 512 tokens, temperature 0.3, this configuration): gate pass
# 39/120 with R8 4/120 before the item 97 stops, 40/120 with R8 1/120 after them. Context, batch and both wheels give
# the same 120 answers, so the 2026-10-02 run differed in something unrecorded. The reference for any A/B is the
# processor measured beside it, on the same harness, never this comment.
# The largest measured prompt + answer is ~1,720 tokens (STREAMING.md s3), so 4096 keeps headroom; 2048 gives the
# same output for anything that fits, at 3.63 GB, and is the measured fallback the real 8 GB test may choose (R-d).
# The runtime library itself is ~0.64 GB once imported - never, with AI off.
#
# Tuned for the 8 GB floor (Rob, 2026-10-02: "make the 8 GB configuration work"), memory only - never the model's
# arithmetic. Process private memory with the model loaded, measured 2026-10-02:
#   4096 ctx, f16 cache                         4.53 GB   (the first build)
#   2048 ctx, f16 cache                         3.63 GB
#   2048 ctx, f16, OpenBLAS at one thread       3.02 GB
#   2048 ctx, f16, OpenBLAS 1, batch 256        2.90 GB
#   ... and the file READ, not memory-mapped    2.83 GB resident (mapped: 4.60 GB resident)   <- shipped
#     The CPU build copies the weights into its own faster layout; a memory-mapped file then stays resident as well
#     (~1.8 GB of clean file pages). Read in once instead, only the copy remains: the free memory Groundwork takes
#     with the model loaded fell from 4.55 GB to 2.77 GB, same speed, load 1.44 s.
#   (2048 ctx, q8_0 cache: 3.19 GB before the OpenBLAS fix - still R8-disqualified, 2 violations in 120)
# The shipped configuration writes WORD FOR WORD the same text as the validated 4096 one: 12 of 12 voice cases over
# two seeds identical (and item 97 measured 4096 and 2048 as the same 120 answers). 2048 holds the largest measured prompt
# plus answer (~1,720 tokens, STREAMING.md s3); a longer request is refused plainly ('too_long'), never cut silently.
N_CTX = 2048
N_BATCH = 256          # prompt-processing batch: smaller compute buffers; measured not to change the output
USE_MMAP = False       # read the file in rather than map it: no second resident copy (identical text, 12 of 12)
FLASH_ATTN = False
KV_CACHE_TYPE = 'GGML_TYPE_F16'

# The 8 GB test kit compares configurations on the real machine in one visit (ENGINE_REPLACEMENT.md s9). These are
# read ONLY from the test's own variables; nothing in Groundwork sets them, and the shipped values above apply
# otherwise.
_T = os.environ.get
N_CTX = int(_T('GROUNDWORK_TEST_ENGINE_CTX', N_CTX))
N_BATCH = int(_T('GROUNDWORK_TEST_ENGINE_BATCH', N_BATCH))
KV_CACHE_TYPE = _T('GROUNDWORK_TEST_ENGINE_KV', KV_CACHE_TYPE)
FLASH_ATTN = _T('GROUNDWORK_TEST_ENGINE_FLASH', '1' if FLASH_ATTN else '') == '1'
USE_MMAP = _T('GROUNDWORK_TEST_ENGINE_MMAP', '1' if USE_MMAP else '') == '1'
LOADING_WAIT_SECONDS = 60       # a call made while the model is still loading waits this long for it

# Item 97 U1 (RUNAWAY_ANSWERS.md; Rob 2026-10-18): an answer that doesn't end. The model sometimes finishes and keeps
# writing - a made-up new instruction, a second copy, new "Computed facts:" - and nearly every invented figure in item
# 95's A/B was in that tail, on every device. It never writes its end of turn there: it writes three or more newlines
# and carries on in plain text (once, a <|user|> token instead). So every call stops at a run of three newlines, and
# at the model's role tokens. Measured (20 seeds x 6 cases, 512 tokens): R8 4 -> 1 of 120 on the processor, 2 -> 0 on
# NVIDIA, 4 -> 0 on Intel; only tails were cut, every other answer word for word the same. A cut answer reports
# 'stop', not 'length', so item 12's R10 and K3 are unaffected. U2: every call into the model passes STOP, and every
# model is given the role-token stops by install_stops() - s237 scans for both.
STOP = ['\n\n\n']
ROLE_TOKENS = ('<|end|>', '<|user|>', '<|system|>', '<|assistant|>')


def install_stops(model):
    """Item 97 U1: make the model's role tokens end an answer, alongside its own end of turn. The chat template is the
    model file's own, so the prompt is unchanged (measured: 1 answer in 360 differed - the one that ran into <|user|>).
    Returns the stop token ids."""
    from llama_cpp.llama_chat_format import Jinja2ChatFormatter
    ids = [model.token_eos()]
    for t in ROLE_TOKENS:
        toks = model.tokenize(t.encode(), add_bos=False, special=True)
        if len(toks) == 1 and toks[0] not in ids:
            ids.append(toks[0])
    inner = model._model
    model.chat_handler = Jinja2ChatFormatter(
        template=model.metadata['tokenizer.chat_template'],
        eos_token=inner.token_get_text(model.token_eos()), bos_token=inner.token_get_text(model.token_bos()),
        stop_token_ids=ids).to_chat_handler()
    return ids

MESSAGES = {
    'off':         'Local AI is not running. Turn on AI features in Settings to start it.',
    'loading':     'The local AI model is still loading. Try again in a moment.',
    'fitting':     ("Groundwork is fitting the local AI to this computer - it does this once, and it takes a few "
                    "minutes. Try again shortly."),
    'cpu':         ("This computer's processor doesn't have the instructions Groundwork's local AI needs (AVX2), so AI "
                    "features are unavailable here. Everything else in Groundwork works normally."),
    'missing':     ("Groundwork's local AI model file is missing from this installation. Reinstalling Groundwork "
                    "restores it. Everything else works normally."),
    'checksum':    ("Groundwork's local AI model file doesn't match the file Groundwork was tested with, so it was not "
                    "loaded. Reinstalling Groundwork restores it. Everything else works normally."),
    'runtime':     ("Groundwork's local AI runtime could not be started on this computer, so AI features are "
                    "unavailable. Everything else works normally."),
    'load_failed': ("The local AI model could not be loaded on this computer, so AI features are unavailable. "
                    "Everything else works normally."),
    'too_long':    'That request is longer than the local AI model can read at once.',
}

_lock = threading.RLock()          # guards _model and every call into it: one call at a time
_ready = threading.Event()         # set when a load attempt has finished, whatever its outcome
_model = None
_state = {'state': 'off', 'reason': '', 'detail': '', 'load_seconds': None, 'verify_seconds': None,
          'device': None}
_generation = 0                    # bumped by stop(), so a load that finishes after a stop is discarded
_allow_load = False                # only the launcher (and opt-in tests) may load the real model


def allow_load(on=True):
    """The launcher calls this once; until then start() does nothing. Keeps the gate from loading 2.2 GB."""
    global _allow_load
    _allow_load = bool(on)


def _base_dirs():
    dirs = []
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).resolve().parent
        dirs += [exe_dir, exe_dir.parent]
        # A macOS .app keeps bundled data in Contents/Resources (the executable is in Contents/MacOS) - item 33 Q4.
        if (exe_dir.parent / 'Resources').is_dir():
            dirs.append(exe_dir.parent / 'Resources')
        if getattr(sys, '_MEIPASS', None):
            dirs.append(Path(sys._MEIPASS))
    dirs.append(Path(__file__).resolve().parent.parent)
    return dirs


def model_path():
    """Where the model file is: GROUNDWORK_MODEL_PATH (tests, dev), the install's models folder, or the dev copy."""
    env = os.environ.get('GROUNDWORK_MODEL_PATH')
    if env:
        return Path(env)
    for base in _base_dirs():
        p = base / 'models' / MODEL_FILE
        if p.exists():
            return p
    for base in _base_dirs():      # a source checkout: the file staged under vendor/, named by its own hash
        p = base / 'vendor' / 'phi3.5_model' / 'blobs' / f'sha256-{MODEL_SHA256}'
        if p.exists():
            return p
    return _base_dirs()[0] / 'models' / MODEL_FILE


def cpu_supported():
    """(True, '') when this processor can run the CPU build; checked without importing llama_cpp."""
    machine = platform.machine().lower()
    if machine in ('arm64', 'aarch64'):
        return True, ''
    try:
        if sys.platform == 'win32':
            import ctypes
            k = ctypes.windll.kernel32
            # PF_AVX_INSTRUCTIONS_AVAILABLE = 39, PF_AVX2_INSTRUCTIONS_AVAILABLE = 40 (Windows 10+). Every x86 CPU
            # with AVX2 also has the FMA3 and F16C the build uses.
            ok = bool(k.IsProcessorFeaturePresent(39)) and bool(k.IsProcessorFeaturePresent(40))
            return ok, '' if ok else 'no AVX2'
        if sys.platform.startswith('linux'):
            flags = Path('/proc/cpuinfo').read_text(errors='ignore')
            ok = ' avx2' in flags
            return ok, '' if ok else 'no AVX2'
        if sys.platform == 'darwin':
            import subprocess
            out = subprocess.run(['sysctl', '-n', 'machdep.cpu.leaf7_features'], capture_output=True, text=True,
                                 timeout=5).stdout.upper()
            ok = 'AVX2' in out
            return ok, '' if ok else 'no AVX2'
    except Exception as e:
        return False, f'could not read the processor features: {e}'
    return False, 'unknown processor'


def verify(path, expected=MODEL_SHA256):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(8 << 20), b''):
            h.update(block)
    return h.hexdigest() == expected


def status():
    """The engine's state for the UI. Deliberately lock-free: a generation holds the lock for seconds."""
    out = dict(_state)
    out['message'] = MESSAGES.get(out['reason'] or out['state'], '') if out['state'] != 'ready' else ''
    out['model_file'] = MODEL_FILE
    return out


def _set(state, reason='', detail=''):
    _state.update(state=state, reason=reason, detail=detail)


def _release_on_app_quit():
    """macOS Quit / Cmd+Q releases the model before the process exits (crash reports 2026-11-15..21).

    Quit goes through -[NSApplication terminate:], which calls exit() from inside the Cocoa loop: the launcher's
    stop() after webview.start() never ran, the model's Metal buffers were still held when ggml-metal's static
    destructor freed the device, and ggml aborted (ggml_metal_rsets_free -> ggml_abort): 'Groundwork quit
    unexpectedly' on every Quit. AppKit posts NSApplicationWillTerminateNotification on the main thread just before
    exit(); stop() runs there. Installed here, not only in launch.py, so a quiet update (which carries core/ but not
    the frozen launcher) fixes builds already out. Once per process; stop() is safe to run twice.
    """
    if sys.platform != 'darwin' or getattr(_release_on_app_quit, 'token', None) is not None:
        return
    try:
        import AppKit
        import Foundation

        def will_terminate(_note):
            logging.info('Quit: releasing the local AI engine before the app exits')
            cancel()                               # a reply being written stops, so stop() isn't kept waiting
            stop()

        # The token is kept for the life of the process: the observer lasts as long as it does.
        _release_on_app_quit.token = Foundation.NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            AppKit.NSApplicationWillTerminateNotification, None, None, will_terminate)
    except Exception:
        logging.exception('Quit will not release the engine early (the will-terminate observer was not installed)')


def start():
    """Begin loading in the background if allowed and not already loaded or loading. Never blocks."""
    if not _allow_load:
        return False
    _release_on_app_quit()
    with _lock:
        if _state['state'] in ('loading', 'fitting', 'ready'):
            return True
        _ready.clear()
        _set('loading')
        gen = _generation
    threading.Thread(target=_load, args=(gen,), daemon=True, name='groundwork-engine-load').start()
    return True


def _load(gen):
    global _model
    try:
        ok, why = cpu_supported()
        if not ok:
            return _finish(gen, None, 'cpu', why)
        path = model_path()
        if not path.exists():
            return _finish(gen, None, 'missing', str(path))
        t0 = time.time()
        if not verify(path):
            return _finish(gen, None, 'checksum', str(path))
        _state['verify_seconds'] = round(time.time() - t0, 2)
        try:
            import llama_cpp
            from llama_cpp import Llama
            kv = getattr(llama_cpp, KV_CACHE_TYPE)
        except Exception as e:                  # the native library failed to import
            return _finish(gen, None, 'runtime', repr(e))
        choice, rec = _fitted_choice(gen)
        if gen != _generation:                  # AI switched off while fitting (G8): nothing more is loaded
            return _finish(gen, None)
        t1 = time.time()
        model = None
        if choice['device'] != 'cpu':
            model = _load_on_graphics(path, kv, choice, rec)
        elif sys.platform == 'darwin':
            model = _load_on_metal(path, kv)
        if model is None:
            try:
                from core import engine_fit
                engine_fit.load_backends(graphics=False)
            except Exception:
                logging.exception('engine: loading the processor backend')
            try:
                model = Llama(model_path=str(path), n_ctx=N_CTX, n_batch=N_BATCH, n_ubatch=N_BATCH,
                              use_mmap=USE_MMAP, flash_attn=FLASH_ATTN, type_k=kv, type_v=kv, verbose=False)
                install_stops(model)
            except Exception as e:
                return _finish(gen, None, 'load_failed', repr(e))
        _state['load_seconds'] = round(time.time() - t1, 2)
        _finish(gen, model)
    except Exception as e:
        logging.exception('engine load failed')
        _finish(gen, None, 'load_failed', repr(e))


def _fitted_choice(gen):
    """Item 95: the device to load on - fitting first when needed (G5 (a): visible, as the 'fitting' state). The
    processor whenever this build has no graphics backend, and for this launch only when the chosen graphics chip
    failed to start at the last one (G6). Returns (choice, the fit record or None)."""
    cpu = {'device': 'cpu', 'name': "this computer's processor", 'kind': 'cpu', 'layers': 0}
    try:
        from core import engine_fit as ef
        if not ef.has_graphics_backend():
            _state['device'] = {'running': 'cpu', **ef.describe(None)}
            return cpu, None
        rec = ef.read_fit()
        if rec and rec.get('pending_launch'):   # the last launch died starting the graphics chip
            rec.update(pending_launch=False, refit=True)
            ef.write_fit(rec)
            _state['device'] = {'running': 'cpu', **ef.describe(rec, running='cpu')}
            return cpu, rec
        fp = ef.fingerprint()
        if ef.needs_fit(rec, fp):
            _set('fitting')
            rec = ef.fit(should_stop=lambda: gen != _generation)
            if gen != _generation:
                return cpu, None
            rec['fingerprint'] = fp
            ef.write_fit(rec)
            _set('loading')
        _state['device'] = {'running': rec['choice']['device'], **ef.describe(rec)}
        return rec['choice'], rec
    except Exception:
        logging.exception('engine fit failed; the processor is used')
        return cpu, None


def _load_on_graphics(path, kv, choice, rec):
    """Load on the fitted graphics chip, or None (the caller loads on the processor). The record is marked before
    the load and cleared after it, so a launch that dies inside the driver is caught by the next one (G6)."""
    from core import engine_fit as ef
    from llama_cpp import Llama
    os.environ['GGML_VK_VISIBLE_DEVICES'] = str(int(choice['device']))
    try:
        rec.update(pending_launch=True)
        ef.write_fit(rec)
        devs = ef.load_backends(graphics=True)
        gpu = [d for d in devs if d['name'].lower().startswith('vulkan')]
        if not gpu or gpu[0]['description'] != choice['name']:
            raise RuntimeError(f'the fitted graphics chip is not the one found: {gpu[:1]}')
        model = Llama(model_path=str(path), n_ctx=N_CTX, n_batch=N_BATCH, n_ubatch=N_BATCH, use_mmap=USE_MMAP,
                      flash_attn=FLASH_ATTN, type_k=kv, type_v=kv, verbose=False,
                      n_gpu_layers=int(choice.get('layers', -1)))
        install_stops(model)
        rec.update(pending_launch=False)
        ef.write_fit(rec)
        return model
    except Exception:
        logging.exception('engine: the fitted graphics chip did not start; the processor is used')
        rec.update(pending_launch=False, refit=True)
        ef.write_fit(rec)
        _state['device'] = {'running': 'cpu', **ef.describe(rec, running='cpu')}
        return None


def _load_on_metal(path, kv):
    """The Mac: every layer on Apple's graphics through Metal, always (Rob 2026-10-19: "always use metal"), with no
    fitting. Without this the Mac build initialises Metal and gives it nothing (n_gpu_layers 0). None (the caller
    loads on the processor) when this build has no Metal or the load raises."""
    from llama_cpp import Llama, llama_supports_gpu_offload
    if not llama_supports_gpu_offload():
        return None
    try:
        model = Llama(model_path=str(path), n_ctx=N_CTX, n_batch=N_BATCH, n_ubatch=N_BATCH, use_mmap=USE_MMAP,
                      flash_attn=FLASH_ATTN, type_k=kv, type_v=kv, verbose=False, n_gpu_layers=-1)
        install_stops(model)
    except Exception:
        logging.exception('engine: Metal did not start; the processor is used')
        return None
    _state['device'] = {'running': 'metal', 'line': "AI runs on this Mac's graphics (Metal).", 'tried': []}
    return model


def _finish(gen, model, reason='', detail=''):
    global _model
    with _lock:
        if gen != _generation:                  # stopped while loading: discard what was loaded
            _close(model)
            _ready.set()
            return
        _model = model
        if model is not None:
            _set('ready')
            logging.info('engine ready (verify %ss, load %ss)', _state['verify_seconds'], _state['load_seconds'])
        else:
            _set('unavailable', reason, detail)
            logging.warning('engine unavailable: %s %s', reason, detail)
        _ready.set()


def _close(model):
    if model is None:
        return
    try:
        close = getattr(model, 'close', None)
        if close:
            close()
    except Exception:
        logging.exception('engine close failed')


def stop():
    """Release the model (AI switched off, or Groundwork closing). Safe to call at any time."""
    global _model, _generation
    with _lock:
        _generation += 1
        model, _model = _model, None
        _set('off')
        _state.update(load_seconds=None, verify_seconds=None)
        _ready.set()
    _close(model)
    del model
    gc.collect()


def is_loaded():
    return _model is not None


def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(b.get('text', '') for b in content if isinstance(b, dict) and b.get('text'))
    return str(content or '')


_cancel = threading.Event()


def cancel():
    """Item 10 S6: end the generation in progress (the user pressed Stop). The stream reports 'stopped'."""
    _cancel.set()


def chat_stream(system, messages, max_tokens=1000, temperature=0.3):
    """Item 10 S3 (NARRATION_STREAMING.md): one completion, as it is written.

    Yields ('text', piece) as the model writes, then exactly one closing event: ('done', finish) with the engine's own
    finish reason ('stop' or 'length' - item 12's R10 reads it), ('stopped', None) when cancel() ended it, or
    ('error', {'reason', 'message'}). The engine's lock is held for the whole generation - one at a time, as chat() -
    and released when the generator finishes or is closed (a dropped connection closes it).
    """
    if _state['state'] in ('loading', 'fitting'):
        _ready.wait(LOADING_WAIT_SECONDS)
    with _lock:
        if _model is None:
            st = _state['state']
            reason = _state['reason'] if st == 'unavailable' else st
            yield ('error', {'reason': reason, 'message': MESSAGES.get(reason, MESSAGES['off'])})
            return
        _cancel.clear()
        msgs = ([{'role': 'system', 'content': system}] if system else []) + [
            {'role': m.get('role', 'user'), 'content': _text_of(m.get('content'))} for m in (messages or [])]
        finish = None
        try:
            pieces = _model.create_chat_completion(messages=msgs, max_tokens=int(max_tokens),
                                                   temperature=float(temperature), stream=True, stop=STOP)
            # The loop is inside the try: with stream=True the context-window refusal comes on the first chunk, not
            # from the call (Mac check 2026-10-31, issue 11; logged twice on 25 October).
            for chunk in pieces:
                if _cancel.is_set():
                    yield ('stopped', None)
                    return
                choice = (chunk.get('choices') or [{}])[0]
                piece = (choice.get('delta') or {}).get('content') or ''
                if piece:
                    yield ('text', piece)
                if choice.get('finish_reason'):
                    finish = choice['finish_reason']
        except ValueError as e:
            if 'context' in str(e).lower() or 'exceed' in str(e).lower():
                yield ('error', {'reason': 'too_long', 'message': MESSAGES['too_long']})
                return
            raise
        yield ('done', finish)


def choice_grammar(options):
    """Item 72 stage 3 (ASK_WHY.md C2): a GBNF grammar whose only sentences are the given option names. Each name is
    lowercase letters and underscores, so nothing in it needs escaping."""
    import re as _re
    names = [o for o in options if _re.fullmatch(r'[a-z_]{2,40}', o)]
    if len(names) != len(options) or not names:
        raise ValueError('options must be lowercase names')
    return 'root ::= ' + ' | '.join(f'"{n}"' for n in names)


def choose(system, question, options):
    """Item 72 stage 3 (C2): one of `options`, picked by the model under a grammar that cannot write anything else.
    {'ok': True, 'choice', 'raw'} or {'ok': False, 'reason', 'message'}. A raw answer outside the options - which the
    grammar should make impossible - is refused, never salvaged (capable is not admissible)."""
    from llama_cpp import LlamaGrammar
    grammar = LlamaGrammar.from_string(choice_grammar(options), verbose=False)
    if _state['state'] in ('loading', 'fitting'):
        _ready.wait(LOADING_WAIT_SECONDS)
    with _lock:
        if _model is None:
            st = _state['state']
            reason = _state['reason'] if st == 'unavailable' else st
            return {'ok': False, 'reason': reason, 'message': MESSAGES.get(reason, MESSAGES['off'])}
        msgs = ([{'role': 'system', 'content': system}] if system else []) + [{'role': 'user', 'content': question}]
        out = _model.create_chat_completion(messages=msgs, max_tokens=16, temperature=0.0, grammar=grammar,
                                            stop=STOP)
    raw = (((out.get('choices') or [{}])[0].get('message') or {}).get('content') or '').strip()
    if raw not in options:
        return {'ok': False, 'reason': 'refused', 'message': 'The answer was not one of the choices.', 'raw': raw}
    return {'ok': True, 'choice': raw, 'raw': raw}


def label_grammar(labels):
    """Item 115 P8: a GBNF grammar whose only sentences are the given labels - the record's own names, so each is
    written as a quoted literal with its backslashes and quotes escaped."""
    lits = ['"' + str(x).replace('\\', '\\\\').replace('"', '\\"') + '"' for x in labels if str(x).strip()]
    if not lits or any('\n' in str(x) for x in labels):
        raise ValueError('labels must be one line each')
    return 'root ::= ' + ' | '.join(lits)


def pick_label(system, question, labels):
    """Item 115 P7/P8, phi's helpers: one of `labels`, or None when the model is not ready or the answer is not one of
    them. The grammar makes any other answer impossible; the check refuses one anyway (grammar first, check second)."""
    from llama_cpp import LlamaGrammar
    labels = list(dict.fromkeys(str(x) for x in labels))
    grammar = LlamaGrammar.from_string(label_grammar(labels), verbose=False)
    if _state['state'] in ('loading', 'fitting'):
        _ready.wait(LOADING_WAIT_SECONDS)
    with _lock:
        if _model is None:
            return None
        listed = '\n'.join(f'- {x}' for x in labels)
        msgs = [{'role': 'system', 'content': system}, {'role': 'user', 'content': f'{question}\nChoices:\n{listed}'}]
        try:
            out = _model.create_chat_completion(messages=msgs, max_tokens=24, temperature=0.0, grammar=grammar,
                                                stop=STOP)
        except ValueError:
            return None
    raw = (((out.get('choices') or [{}])[0].get('message') or {}).get('content') or '').strip()
    return raw if raw in labels else None


_json_grammars = {}


def complete_json(system, user, schema, max_tokens=300):
    """Item 114 H12: one answer as JSON, forced into `schema` by a grammar - the model cannot ask for a lookup that is
    not on the list, or write a field the schema does not have. No tools are passed (provision 2): the grammar only
    shapes the text. {'ok': True, 'text'} or {'ok': False, 'reason', 'message'}."""
    from llama_cpp import LlamaGrammar
    key = json.dumps(schema, sort_keys=True)
    if key not in _json_grammars:
        _json_grammars[key] = LlamaGrammar.from_json_schema(key, verbose=False)
    if _state['state'] in ('loading', 'fitting'):
        _ready.wait(LOADING_WAIT_SECONDS)
    with _lock:
        if _model is None:
            st = _state['state']
            reason = _state['reason'] if st == 'unavailable' else st
            return {'ok': False, 'reason': reason, 'message': MESSAGES.get(reason, MESSAGES['off'])}
        msgs = [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]
        try:
            out = _model.create_chat_completion(messages=msgs, max_tokens=int(max_tokens), temperature=0.0,
                                                grammar=_json_grammars[key], stop=STOP)
        except ValueError as e:                 # the prompt does not fit the context window
            if 'context' in str(e).lower() or 'exceed' in str(e).lower():
                return {'ok': False, 'reason': 'too_long', 'message': MESSAGES['too_long']}
            raise
    raw = (((out.get('choices') or [{}])[0].get('message') or {}).get('content') or '').strip()
    return {'ok': True, 'text': raw}


def chat(system, messages, max_tokens=1000, temperature=0.3):
    """One completion. {'ok': True, 'text', 'finish', 'tokens'} or {'ok': False, 'reason', 'message'}."""
    if _state['state'] in ('loading', 'fitting'):
        _ready.wait(LOADING_WAIT_SECONDS)
    with _lock:
        if _model is None:
            st = _state['state']
            reason = _state['reason'] if st == 'unavailable' else st
            return {'ok': False, 'reason': reason, 'message': MESSAGES.get(reason, MESSAGES['off'])}
        msgs = ([{'role': 'system', 'content': system}] if system else []) + [
            {'role': m.get('role', 'user'), 'content': _text_of(m.get('content'))} for m in (messages or [])]
        try:
            out = _model.create_chat_completion(messages=msgs, max_tokens=int(max_tokens),
                                                temperature=float(temperature), stop=STOP)
        except ValueError as e:                 # the prompt does not fit the context window
            if 'context' in str(e).lower() or 'exceed' in str(e).lower():
                return {'ok': False, 'reason': 'too_long', 'message': MESSAGES['too_long']}
            raise
    choice = (out.get('choices') or [{}])[0]
    return {'ok': True, 'text': ((choice.get('message') or {}).get('content') or '').strip(),
            'finish': choice.get('finish_reason'), 'tokens': (out.get('usage') or {}).get('completion_tokens')}
