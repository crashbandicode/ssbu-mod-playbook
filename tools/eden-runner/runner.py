#!/usr/bin/env python3
"""Shared Eden test runner: plays recorded macro segments row by row, with capped gates and a receipt per row.

A test run writes only a row list (rows.json) and, at Up, an instances file. This tool does the rest:

  runner.py dry-run <rows.json>                      offline: files, hashes, gates, row chain; lists missing segments
  runner.py run <rows.json> --instances <inst.json> [--capture-fixtures]
                                                     play the rows on the live instances
  runner.py replay <rows.json> --fixture <dir>       replay the row's gates and step hooks on a captured fixture
  runner.py self-test <rows.json> --instances <inst.json>
                                                     check declared start states and recovery from each screen class
  runner.py capture-fixture <rows.json> --instances <inst.json> [--rows <id>]
                                                     run the selected rows and save a fixture from each pass
  runner.py record-start|record-stop <rows.json> --instances <inst.json> --segment <name> [--start-gate <gate>]
                                                     record while exploring by hand; the segment lands in rows.json

rows.json (paths are relative to its folder):
  {
    "game_id": "01006A800016E000",
    "start": "main-menu",                      # screen the first row starts on
    "segments": {"to-training": {"file": "segments/to-training.edenmacro.json", "sha256": "...", "cap": 60,
                                 "recipe": [{"buttons": "a", "hold": 150, "gap": 0.6}, {"stick": [0, -1, 250]}]}},
    "gates": {"training": {"kind": "image", "reference": "refs/training.png", "sha256": "...",
                           "roi": [x0, y0, x1, y1], "tolerance": 0, "cap": 30},
              "pause-log": {"kind": "log", "source": "console_log", "pattern": "paused=1", "cap": 10},
              "sdi-saved": {"kind": "json", "source": "settings", "expect": {"menu.sdi_state": 1}, "cap": 5},
              "css": {"kind": "hook", "module": "checks/css_check.py", "function": "check", "cap": 20}},
    "rows": [{"id": "t1", "start": "main-menu", "end": "training",
              "steps": [{"play": "to-training"}, {"gate": "training"}, {"shot": "training"}],
              "evidence": ["training screenshot"]}]
  }

instances.json (written by tools/eden-lifecycle at Up): {"a": {"socket": ".../control.sock", "console_log": ".../console.log",
  "settings": ".../TrainingRooms/settings.json"}}. Steps run on "on": "<key>", default the first key. Standard file keys:
  console_log, control_log, diag_log, events_log, tile_log, detector_log, settings; a gate's "source" may drop the
  "_log" suffix ("diag" finds diag_log), so library gates work with any run's instances file.

Every play needs a start check: a gate step on the same instance since its last play, a "start_gate" on the segment
(checked before each play), or "unchecked": true on the step. The dry run refuses a play without one.

Steps: play <segment> (macro.play, wait for finished, input.reset; a segment whose file is missing but has a recipe is
recorded instead: macro.record, the recipe's inputs, input.reset, macro.stop, then its sha256 is written back to rows.json),
gate <gate>, shot <name> (screenshot into the row folder), mark <name> (screenshot a "before" for a change gate),
copy <instance key> [as <name>] (copy that instance file into the row folder), json_diff {source, before, allowed,
must_change, must_keep} (compare the file now with an earlier copy), wait_ms <ms> (only where no gate exists),
library <name> (play a shared-library segment by its index name), gif {name, preset, steps, out?} (record the nested
steps for a GIF image; use "preview" for gameplay and "preview-menu" for menus. "docs" and "evidence" remain
for existing plans. See docs/GIFS.md for source-rate MP4 documentation clips). A step has one kind. New kinds register on
Runner.step_handlers instead of another branch in the row loop.

Shared library: a segment or gate written as {"library": "<name>"} comes from library/index.json next to this file
(proven segments and references, with sha256 and start/end screens), so common routes aren't recorded again per run.

Known detours: a gate with "recover": "<segment>" plays that segment and checks again when it fails (at most
"recover_times", default 1). Use it for the attract-mode intro the game falls into when left idle, or a stray pop-up.

Recipe actions: {"buttons": "a", "hold": 150, "gap": 0.6}, {"buttons": "b", "with_stick": [0, -1]} (stick held
through the press, e.g. Down+B), {"stick": [x, y, ms]}. Add "frames": N (and "gap_frames": N) to hold for N game frames
of the recording instead of wall time; use it for any stick hold whose length matters (cursor acceleration on the CSS).
Eden's control API accepts lease_ms of 1..10000 only (CLIControl.md "Controller input"; edenctl.py copies lease_ms
onto input.button and input.stick). A new press replaces the previous expiry, so a hold longer than one lease —
including a frame hold, whose wall time is the game's — is renewed with another lease of at most 10000 ms. The
runner never asks for 10000 plus a margin. A recording that fails deletes the partial macro and writes no sha256.
Playing a segment file that has no sha256 fails that row with a clear error.

Reference images not taken yet: an image gate with "acquire": true and no reference file captures one the first time
the run reaches it (once the region stops changing), writes its sha256 into rows.json, and the runner stops after that
row with status REVIEW (exit 4). A model looks at the new references once, then runs again.

Project step hooks (the plugin's own menus and checks, kept in the plugin's repo): {"run": "eden/steps.py:open_defaults",
"args": {...}, "check": true|false}. The function gets a StepContext (call, press, stick, play, gate, ui, shot,
wait_log, log, instance, row_dir) and runs inside the row: STOP files, the pace cap and actions.jsonl still apply.
"check": true means the hook verifies the screen it leaves, so it counts as the start check for the next play.

Eden's own frontend (menus, dialogs, the multiplayer room window): step {"ui": "trigger"|"click"|"set"|"key"|"select"|
"items"|"context"|"close", "target": "<unique objectName>" or {"class": "QPushButton", "text": "^Host Room$"}, ...extra
params such as "property"/"value"}. A dict target is polled in ui.tree until exactly one widget matches (or "index").
Gate {"kind": "ui", "match": {...}, "cap": 30} waits for a matching widget. Online pairs set up their room this way,
BEFORE the game loads (Eden refuses room setup while a game runs): eden-lifecycle "defer_load": true leaves the
frontend ready, then a row does {"call": "game.load", "params": {"path": "@game"}, "job_cap": 180} and a gate
{"kind": "status", "expect": {"running": true, "loading_complete": true}, "max_frame_age_ms": 1500, "cap": 180}.
"call" takes only game.load/pause/resume, status, settings.get/set/save and the tracing methods (trace.arm/read/
counters/list/disarm, modules.list, symbols.load, tracepoint.*); "@key" reads instances.json. With eden-lifecycle's
per-instance "trace", instances.json has "trace_jsonl": a log gate on it waits for a traced function, e.g.
{"kind": "log", "source": "trace_jsonl", "pattern": "\"point_id\":\"2\".*\"event\":\"return\"", "cap": 30}.

More gates:
  {"kind": "change", "mark": "hud-before", "roi": [...], "min_diff": 8, "stable": true, "cap": 10}
      the region differs from the row's mark and has stopped moving (HUD portrait swapped, menu value changed)
  {"kind": "image", "scale": "fit", "frame": [1280, 720]}
      opt-in, on the gate or the plan. Scale the live frame to the reference size when the aspect ratio matches,
      then compare. The ROI stays in reference coordinates. A reference that is already the ROI has no frame of
      its own: "frame" is the size those coordinates were captured at, and the live frame is scaled to that
      before the crop. If the mean difference is still over the tolerance, both crops are compared again at
      half their size, so a 1280-wide shot of a 0.5x render (upscaled and blurrier) can match. Off unless set.
      The receipt records the scaling. Tolerances are unchanged. A pass that came only from hook gates
      returning True gets a receipt warning and
      still passes; return a line, a count or a small dict from the hook when that pass should count as evidence.
  {"kind": "log", "source": "detector_log", "pattern": "sync_end .*frame=(\\d+) .*desync_seen=(\\d+)",
   "on_all": ["a", "b"], "equal": true, "expect_groups": {"2": "0"}, "cap": 120}
      every listed instance logged a match this row, with the same captured values and desync_seen=0

Run rules (playbook docs/MACROS.md, "Test runs"): rows run back to back while their gates pass. On a failure the runner
writes the row's receipt as FAILED with evidence (a screenshot, the tails of the logs that row's gates read, and
trace.counters plus trace.read when that instance is tracing). It then follows on_failure: "continue" or "stop".
The default is continue when the next row has a start gate and a recover list, and stop otherwise, so a rows.json
with no recover still stops at the first failure (STOP-INPUT) as before. continue plays that next row's recover
(or the plan's recover list) and checks its start gate; the list may hold segments, a library route, a run hook,
or a ui or call step. If recovery fails but the game is still running, that row is FAILED without running its steps;
the runner then tries to recover the next row. If status says the game is not running (running false, or a crash),
it writes STOP-INPUT and stops.
The runner never reboots Eden.
Each failure is tagged harness-suspect (the screen never changed, recovery or the start
state failed, or evidence is missing), product-suspect (a screen gate passed and a later
effect, card file, or trace assertion failed), or unknown. out/summary.json groups them
by kind and cause. After early_stop failures of one cause (default 3; false disables it)
the run stops with "probable shared cause" instead of repeating that failure.
A passing row can be saved with --capture-fixtures and replayed offline. self-test, before
plugin rows, checks each declared start gate and the declared recovery from each
screen class back to that gate. Screen classes and their routes are plan data.
on_failure may be set on the plan, overridden per row, or passed as --on-failure. A plan or row may also set
failure_evidence and on_failure_hook (a project hook that adds evidence). out/summary.json lists every row as
pass, fail, skipped or not run, with each failure's reason and evidence paths. The exit code is nonzero if any
row failed. --rows failed reruns only rows whose receipt is FAILED. A STOP file in the output folder stops the
runner before its next input. If no row has finished --pace-minutes after the first run started, it writes
STOP-INPUT. Every control call goes to out/actions.jsonl; each row writes out/<row>.json and its media under
out/<row>/. Rerunning skips rows whose receipt passed and resumes at the next.
A passed row explicitly named in --rows runs again; unnamed passed rows are skipped.
"""
import argparse
import copy
import hashlib
import importlib.util
import itertools
import json
import math
import numbers
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import closed_loop  # noqa: E402
import harness  # noqa: E402
import judge_queue  # noqa: E402
import macro_gate  # noqa: E402
import still_fresh  # noqa: E402
import external_target  # noqa: E402
import packet_gate  # noqa: E402
import parity_admission  # noqa: E402
import trace_text  # noqa: E402
import subprocess  # noqa: E402

_SSH_LIFECYCLE = None
_SSH_OPTIONS_FOR_TESTS = None


def _ssh_lifecycle():
    global _SSH_LIFECYCLE
    if _SSH_LIFECYCLE is None:
        path = _HERE.parent / 'eden-lifecycle' / 'lifecycle.py'
        spec = importlib.util.spec_from_file_location('eden_runner_ssh_lifecycle', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _SSH_LIFECYCLE = module
    return _SSH_LIFECYCLE


EDENCTL_DIR = str(Path.home() / 'Applications' / 'Eden-GIF' / 'current' / 'tools')
GATE_KINDS = ('image', 'log', 'json', 'hook', 'change', 'ui', 'status', 'state', 'text')
# Control methods a row may call directly with a {"call": ...} step. Input stays in recorded segments.
CALL_METHODS = ('game.load', 'game.pause', 'game.resume', 'status', 'settings.get', 'settings.set', 'settings.save',
                # Guest tracing (Eden persistent-tracing builds, docs/GUEST_TRACEPOINT.md); never input.
                'trace.arm', 'trace.read', 'trace.counters', 'trace.list', 'trace.disarm', 'modules.list',
                'symbols.load', 'tracepoint.arm', 'tracepoint.status', 'tracepoint.cancel')
# One verb per step. Runner.step_handlers maps each of these to a method; add a kind there, not a new if-chain.
STEP_KINDS = ('play', 'gate', 'shot', 'mark', 'copy', 'json_diff', 'ui', 'run', 'call', 'wait_ms', 'gif', 'library',
              'state_baseline')
UI_OPS = ('trigger', 'click', 'set', 'key', 'select', 'items', 'context', 'close')
# Shared step-hook modules next to runner.py, named without ".py" in a run step: {"run": "routes:to_main"}.
SHARED_HOOKS = ('routes', 'routes_online', 'fixtures', 'film')
# Eden recording.start accepts fps 1..30, width 160..1280, duration_ms 100..120000.
# Use GIF previews where the surface requires an image. Documentation/tutorial videos are source-rate MP4s.
GIF_PREVIEW_FPS = {'preview': 12, 'preview-menu': 10}
BUILTIN_GIF_PRESETS = {
    **{name: {'width': 1280, 'fps': fps, 'max_duration_s': 10} for name, fps in GIF_PREVIEW_FPS.items()},
    'docs': {'width': 1280, 'fps': 12, 'max_duration_s': 10},
    'evidence': {'width': 640, 'fps': 10, 'max_duration_s': 10, 'max_bytes': 10 * 1024 * 1024},
}
EVIDENCE_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_FAILURE_EVIDENCE = {'screenshot': True, 'log_tails': True, 'trace': 'auto', 'tail_lines': 80}
# Mean absolute difference per colour byte (0-255) an image gate accepts. Exact matches (0) fail on animated screens
# (the title's attract mode, menu shimmer, a blinking cursor); 2026-11-03 pkg4 lost two row-1 attempts to one.
DEFAULT_TOLERANCE = 8
STILL_PUBLICATION_CAP = 5.0
GATE_CANDIDATE_PREFIX = '.gate-candidate-'
# Eden control API (Eden-GIF docs/CLIControl.md, "Controller input"): a held input's lease_ms is 1..10000.
# edenctl.py copies lease_ms onto input.button, input.stick and the other held-input commands. A new press
# replaces the previous expiry, so a longer hold is renewed with another lease; it is not one request past the cap.
# Renew this long before expiry. Eden checks expiry on a 20 ms GUI timer.
LEASE_MAX_MS = 10000
LEASE_MIN_MS = 1
LEASE_RENEW_MARGIN_MS = 250


def lease_parts(total_ms, cap=LEASE_MAX_MS):
    """Split a hold into consecutive leases of 1..cap ms. Eden rejects a single lease outside that range."""
    total = int(total_ms)
    if total < LEASE_MIN_MS:
        raise ValueError(f'lease_ms {total} is below {LEASE_MIN_MS}')
    parts = []
    left = total
    while left > cap:
        parts.append(cap)
        left -= cap
    parts.append(left)
    return parts


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def acquisition_intent(reference):
    reference = Path(reference)
    return reference.with_name(reference.name + '.acquiring')


def gate_candidate(path):
    return path.name.startswith(GATE_CANDIDATE_PREFIX) or path.resolve().name.startswith(GATE_CANDIDATE_PREFIX)


def published_path(path):
    if gate_candidate(path):
        raise ValueError(f'reserved gate candidate is not a published input: {path.name}')
    return path


def reference_approved(base, gate, manifest=None, name=None):
    reference = Path(base) / gate['reference']
    intent = acquisition_intent(reference)
    try:
        if gate_candidate(reference) or intent.exists() or not reference.is_file() or not gate.get('sha256'):
            return False
        if manifest is not None and name is not None and (gate.get('acquire') or gate.get('acquired')):
            raw = json.loads(published_path(Path(manifest)).read_text())
            recorded = expand_library(raw).get('gates', {}).get(name)
            if (not recorded or (Path(base) / recorded['reference']).resolve() != reference.resolve()
                    or recorded.get('sha256') != gate['sha256']):
                return False
        return digest(reference) == gate['sha256'] and not intent.exists()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def dotted(document, key):
    value = document
    for part in key.split('.'):
        value = value[part]
    return value


def row_role(row):
    if 'role' in row:
        return row['role']
    return 'setup' if row['start'] != row['end'] else 'test'


def load_hook(base, gate):
    path = published_path(base / gate['module'])
    spec = importlib.util.spec_from_file_location('gate_hook_' + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, gate['function'])


LIBRARY = Path(__file__).resolve().parent / 'library'


def expand_library(plan):
    """Fill in segments and gates that name a shared library entry ({"library": "title-main"}).

    The library (library/index.json) holds proven segments and gate references for the game, each with its sha256 and
    start/end screens. Paths become absolute, so they resolve from any rows.json folder. Fields set in rows.json win.
    """
    index_path = LIBRARY / 'index.json'
    index = json.loads(index_path.read_text()) if index_path.is_file() else {'segments': {}, 'gates': {}}
    for kind in ('segments', 'gates'):
        for name, item in plan.get(kind, {}).items():
            if 'library' not in item:
                continue
            entry = index.get(kind, {}).get(item['library'])
            if entry is None:
                raise KeyError(f'{kind[:-1]} {name}: no library entry {item["library"]!r} in {index_path}')
            merged = dict(entry)
            for field in ('file', 'reference', 'module'):
                if field in merged:
                    merged[field] = str(LIBRARY / merged[field])
            merged.update({k: v for k, v in item.items() if k not in ('file', 'reference', 'module', 'sha256')})
            plan[kind][name] = merged
    return plan


def plan_identity(plan):
    canonical = copy.deepcopy(plan)
    for segment in (canonical.get('segments') or {}).values():
        segment.pop('sha256', None)
        segment.pop('recorded', None)
    for gate in (canonical.get('gates') or {}).values():
        gate.pop('sha256', None)
        gate.pop('acquired', None)
    data = json.dumps(canonical, sort_keys=True, separators=(',', ':'), default=str).encode()
    return hashlib.sha256(data).hexdigest()


class GifRefused(RuntimeError):
    """The captured GIF breaks its preset. detail is stored on the row receipt."""

    def __init__(self, message, detail):
        super().__init__(message)
        self.detail = detail


def step_kind(step):
    """The one verb in a step. Unknown shapes raise; the dry run still ignores a step with no known verb,
    and the run reports it, which is how an unrecognized future kind fails today."""
    if not isinstance(step, dict):
        raise RuntimeError(f'unknown step {step}')
    known = list(STEP_KINDS)
    extra = getattr(step_kind, 'extra', ())
    for key in extra:
        if key not in known:
            known.append(key)
    found = [key for key in known if key in step]
    if len(found) != 1:
        raise RuntimeError(f'unknown step {step}')
    return found[0]


def project_root(base):
    """Repo root when rows.json lives in a checkout; otherwise the rows folder. A plan "root" wins."""
    here = base.resolve()
    for parent in (here, *here.parents):
        if (parent / '.git').exists():
            return parent
    return here


def inside_root(root, rel):
    """A relative path that stays inside root. Absolute paths and escapes raise ValueError."""
    if not isinstance(rel, str) or not rel.strip():
        raise ValueError('empty path')
    path = Path(rel)
    if path.is_absolute() or '..' in path.parts:
        # ".." is checked after resolve as well: "a/../../x" must not leave root.
        raise ValueError(f'path {rel!r} must stay inside {root}')
    resolved = (root / path).resolve()
    root_resolved = root.resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise ValueError(f'path {rel!r} leaves {root_resolved}')
    return resolved


def library_index():
    index_path = LIBRARY / 'index.json'
    if not index_path.is_file():
        return {'segments': {}, 'gates': {}}
    return json.loads(index_path.read_text())


def merged_gif_presets(plan, row=None):
    """Builtin presets, then the plan's gif_presets, then the row's. Later fields replace earlier ones."""
    presets = {name: dict(spec) for name, spec in BUILTIN_GIF_PRESETS.items()}
    for source in (plan.get('gif_presets') or {}, (row or {}).get('gif_presets') or {}):
        if not isinstance(source, dict):
            raise ValueError('gif_presets must be an object')
        for name, spec in source.items():
            if not isinstance(spec, dict):
                raise ValueError(f'gif preset {name!r} must be an object')
            base = dict(presets.get(name, {}))
            base.update(spec)
            presets[name] = base
    return presets


def _gif_number(spec, *keys):
    for key in keys:
        if key in spec and spec[key] is not None:
            return spec[key]
    return None


def resolve_gif_spec(plan, row, gif):
    """Preset plus the step's width/fps/length/size overrides. Does not decide whether a reason is required."""
    if not isinstance(gif, dict):
        raise ValueError('gif step needs an object')
    if not gif.get('name') or not isinstance(gif['name'], str):
        raise ValueError('gif step needs a name')
    if not gif.get('preset'):
        raise ValueError('gif step needs a preset')
    presets = merged_gif_presets(plan, row)
    if gif['preset'] not in presets:
        raise ValueError(f'unknown gif preset {gif["preset"]!r}')
    spec = dict(presets[gif['preset']])
    if 'width' in gif:
        spec['width'] = gif['width']
    if 'fps' in gif:
        spec['fps'] = gif['fps']
    length = _gif_number(gif, 'length', 'max_duration_s', 'duration_s')
    if length is not None:
        spec['max_duration_s'] = length
    if 'duration_ms' in gif:
        spec['max_duration_s'] = gif['duration_ms'] / 1000
    if 'max_bytes' in gif:
        spec['max_bytes'] = gif['max_bytes']
    elif 'size' in gif:
        spec['max_bytes'] = gif['size']
    elif 'max_mb' in gif:
        spec['max_bytes'] = int(float(gif['max_mb']) * 1024 * 1024)
    if 'width' not in spec or 'fps' not in spec or 'max_duration_s' not in spec:
        raise ValueError(f'gif preset {gif["preset"]!r} needs width, fps and a duration')
    spec['width'] = int(spec['width'])
    spec['fps'] = int(spec['fps'])
    spec['max_duration_s'] = float(spec['max_duration_s'])
    if spec.get('max_bytes') is not None:
        spec['max_bytes'] = int(spec['max_bytes'])
    spec['preset'] = gif['preset']
    spec['out'] = gif.get('out')
    spec['scene'] = gif.get('scene', spec.get('scene', 'menu' if gif['preset'] == 'preview-menu' else 'gameplay'))
    if spec['scene'] not in ('gameplay', 'menu'):
        raise ValueError('GIF scene must be gameplay or menu')
    spec['reason'] = gif.get('reason') or spec.get('reason')
    return spec


def gif_api_error(spec):
    """None when recording.start would accept the numbers. A reason cannot widen Eden's own limits."""
    if not 1 <= spec['fps'] <= 30:
        return f'fps {spec["fps"]} is outside Eden\'s 1..30'
    if not 160 <= spec['width'] <= 1280:
        return f'width {spec["width"]} is outside Eden\'s 160..1280'
    duration_ms = spec['max_duration_s'] * 1000
    if not 100 <= duration_ms <= 120000:
        return f'duration {duration_ms:g} ms is outside Eden\'s 100..120000'
    return None


def gif_preview_minimum(spec):
    if spec.get('preset') == 'evidence' and not spec.get('out'):
        return None
    return 10 if spec.get('scene', 'menu' if spec.get('preset') == 'preview-menu' else 'gameplay') == 'menu' else 12


def gif_preview_error(spec):
    minimum = gif_preview_minimum(spec)
    if minimum is not None and spec['fps'] < minimum:
        return f'GIF {spec["preset"]} needs at least {minimum} fps'
    return None


def eden_source_fps(status):
    """Fresh game telemetry, independent of the GIF recorder's requested rate."""
    if not isinstance(status, dict) or not status.get('running') or not status.get('loading_complete'):
        return None
    rate, age = status.get('game_fps'), status.get('stats_age_ms')
    if (isinstance(rate, (int, float)) and math.isfinite(rate) and rate > 0
            and isinstance(age, (int, float)) and 0 <= age <= 1000):
        return rate
    return None


def gif_policy_error(spec):
    """Validate existing capture envelopes and the minimum rates for new GIF previews."""
    error = gif_api_error(spec) or gif_preview_error(spec)
    if error or spec.get('reason'):
        return error
    width, fps, duration = spec['width'], spec['fps'], spec['max_duration_s']
    size = spec.get('max_bytes')
    full_frame = width == 1280 and duration <= 10
    evidence = (width == 640 and fps <= 15 and duration <= 120 and size is not None and size <= EVIDENCE_MAX_BYTES)
    if not (full_frame or evidence):
        return 'override outside the GIF capture defaults needs a "reason"'
    return None


def gif_dest_path(root, row_dir, gif):
    if gif.get('out'):
        return inside_root(root, gif['out'])
    name = gif['name']
    if Path(name).is_absolute() or '..' in Path(name).parts:
        raise ValueError(f'gif name {name!r} must stay inside the row folder')
    if not name.endswith('.gif'):
        name += '.gif'
    return inside_root(row_dir, name)


def recover_steps_of(plan, row):
    """The row's recover list, else the plan's. None when neither is declared (old rows.json)."""
    if isinstance(row, dict) and 'recover' in row:
        return row['recover']
    if isinstance(plan.get('recover'), list):
        return plan['recover']
    return None


def start_gate_of(plan, row):
    """The gate that proves the row's start screen: an explicit start_gate, or start when that name is a gate."""
    if row.get('start_gate'):
        return row['start_gate']
    if row.get('start') in plan.get('gates', {}):
        return row['start']
    return None


def failure_policy_of(plan, row, successor, cli=None):
    """cli, then the row, then the plan, else continue only when the next row can be recovered."""
    if cli:
        return cli
    if row.get('on_failure'):
        return row['on_failure']
    if plan.get('on_failure'):
        return plan['on_failure']
    if successor is not None and start_gate_of(plan, successor) and recover_steps_of(plan, successor) is not None:
        return 'continue'
    return 'stop'


def evidence_config_of(plan, row):
    raw = row.get('failure_evidence', plan.get('failure_evidence', DEFAULT_FAILURE_EVIDENCE))
    cfg = dict(DEFAULT_FAILURE_EVIDENCE)
    if isinstance(raw, list):
        cfg['screenshot'] = 'screenshot' in raw
        cfg['log_tails'] = 'log_tails' in raw or 'logs' in raw
        cfg['trace'] = True if 'trace' in raw else False
    elif isinstance(raw, dict):
        cfg.update(raw)
    else:
        raise ValueError('failure_evidence must be a list or an object')
    return cfg


def tracing_enabled(plan, instances):
    if plan.get('trace'):
        return True
    return any(isinstance(inst, dict) and (inst.get('trace_jsonl') or inst.get('trace')) for inst in instances.values())


def _check_known_step(plan, base, step, where, errors):
    """References a recover step or a gif's nested step points at. Play start-checks are the caller's job."""
    try:
        kind = step_kind(step)
    except RuntimeError:
        errors.append(f'{where}: unknown step {step!r}')
        return
    if kind == 'play' and step['play'] not in plan.get('segments', {}):
        errors.append(f'{where}: unknown segment {step["play"]}')
    elif kind == 'library':
        name = step['library']
        in_plan = any(seg_name == name or seg.get('library') == name for seg_name, seg in plan.get('segments', {}).items())
        if not in_plan and name not in library_index().get('segments', {}):
            errors.append(f'{where}: unknown library segment {name!r}')
    elif kind == 'gate' and step['gate'] not in plan.get('gates', {}):
        errors.append(f'{where}: unknown gate {step["gate"]}')
    elif kind == 'run':
        try:
            load_step(base, step['run'])
        except Exception as error:  # noqa: BLE001
            errors.append(f'{where}: step hook {step["run"]!r}: {error!r}')
    elif kind == 'call' and step['call'] not in CALL_METHODS:
        errors.append(f'{where}: call {step["call"]!r} is not one of {", ".join(CALL_METHODS)}')
    elif kind == 'ui' and step['ui'] not in UI_OPS:
        errors.append(f'{where}: ui op {step["ui"]!r} is not one of {", ".join(UI_OPS)}')
    elif kind == 'gif':
        _check_gif(plan, base, None, step, where, errors)
    elif kind == 'wait_ms' and not isinstance(step['wait_ms'], (int, float)):
        errors.append(f'{where}: wait_ms needs a number')


def _check_gif(plan, base, row, step, where, errors):
    gif = step.get('gif')
    try:
        spec = resolve_gif_spec(plan, row or {}, gif)
    except ValueError as error:
        errors.append(f'{where}: {error}')
        return
    if 'crop' in gif:
        errors.append(f'{where}: gif records the full frame and does not crop')
    error = gif_policy_error(spec)
    if error:
        errors.append(f'{where}: gif {gif.get("name")}: {error}')
    if gif.get('out'):
        root = Path(plan['root']) if plan.get('root') else project_root(base)
        try:
            inside_root(root, gif['out'])
        except ValueError as error:
            errors.append(f'{where}: gif out: {error}')
    try:
        if Path(gif.get('name', '')).is_absolute() or '..' in Path(gif.get('name', '')).parts:
            errors.append(f'{where}: gif name {gif.get("name")!r} must stay inside the row folder')
    except TypeError:
        errors.append(f'{where}: gif name must be a string')
    for nested in gif.get('steps') or []:
        _check_known_step(plan, base, nested, f'{where} gif {gif.get("name")}', errors)


def check_plan_policies(plan, base, errors):
    """Presets, recover lists and failure hooks. Old plans that omit them pass through."""
    try:
        presets = merged_gif_presets(plan)
    except ValueError as error:
        errors.append(str(error))
        presets = {}
    for name, spec in (plan.get('gif_presets') or {}).items() if isinstance(plan.get('gif_presets'), dict) else []:
        merged = presets.get(name, spec)
        try:
            probe = resolve_gif_spec({'gif_presets': {name: merged}}, None, {'name': name, 'preset': name})
        except ValueError as error:
            errors.append(f'gif preset {name}: {error}')
            continue
        error = gif_policy_error(probe)
        if error:
            errors.append(f'gif preset {name}: {error}')
    if 'recover' in plan and not isinstance(plan['recover'], list):
        errors.append('plan recover must be a list of steps (a gate\'s recover stays a segment name)')
    if isinstance(plan.get('recover'), list):
        for step in plan['recover']:
            _check_known_step(plan, base, step, 'plan recover', errors)
    if 'session_recording' in plan:
        cfg = plan['session_recording']
        if not isinstance(cfg, dict):
            errors.append('session_recording must be an object')
        else:
            unknown = [m for m in cfg.get('marks', []) if m not in Runner.SESSION_EVENTS]
            if unknown:
                errors.append(f'session_recording marks {unknown} are not {list(Runner.SESSION_EVENTS)}')
            log = cfg.get('log', 'recording.jsonl')
            if not isinstance(log, str) or '/' in log or '\\' in log or log.startswith('.'):
                errors.append(f'session_recording log {log!r} must be a plain file name in the out folder')
            if 'chapters' in cfg and not isinstance(cfg['chapters'], bool):
                errors.append('session_recording chapters must be true or false')
            if 'per_row_files' in cfg and not isinstance(cfg['per_row_files'], bool):
                errors.append('session_recording per_row_files must be true or false')
            if cfg.get('per_row_files') and 'row-start' not in cfg.get('marks', Runner.SESSION_EVENTS):
                errors.append('session_recording per_row_files splits at the row-start mark: keep it in marks')
            cap = cfg.get('split_cap_s', 10)
            if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not 0 < cap <= 60:
                errors.append('session_recording split_cap_s must be a number of seconds in (0, 60]')
    if plan.get('on_failure') not in (None, 'continue', 'stop'):
        errors.append(f'plan on_failure {plan.get("on_failure")!r} must be "continue" or "stop"')
    hook = plan.get('on_failure_hook')
    if isinstance(hook, str):
        try:
            load_step(base, hook)
        except Exception as error:  # noqa: BLE001
            errors.append(f'on_failure_hook {hook!r}: {error!r}')
    elif isinstance(hook, dict) and hook.get('run'):
        try:
            load_step(base, hook['run'])
        except Exception as error:  # noqa: BLE001
            errors.append(f'on_failure_hook {hook["run"]!r}: {error!r}')
    try:
        if 'failure_evidence' in plan:
            evidence_config_of(plan, {})
    except ValueError as error:
        errors.append(str(error))
    harness.validate_declarations(plan, errors)


def publish_gif(raw_path, dest, spec, source_fps=None):
    """Trim to the preset duration, scale the full frame to its width, and palette-encode.

    Returns the encoded frame count, duration, size, SHA-256 and path. Raises GifRefused and deletes dest
    when the palette-reduced file exceeds its byte cap or a preview misses its minimum frame rate.
    """
    from PIL import Image, ImageSequence
    resample = getattr(getattr(Image, 'Resampling', Image), 'LANCZOS', Image.BICUBIC)
    limit = int(spec['max_duration_s'] * 1000)
    frames, durations, total = [], [], 0
    with Image.open(raw_path) as im:
        for frame in ImageSequence.Iterator(im):
            dur = int(frame.info.get('duration') or round(1000 / max(spec['fps'], 1)))
            if total >= limit:
                break
            # The first frame can already be longer than the cap (Eden, or Pillow merging identical
            # frames into one held frame). Shorten it; don't keep a clip past the preset.
            if total + dur > limit:
                dur = max(1, limit - total)
            frames.append(frame.convert('RGB'))
            durations.append(max(1, dur))
            total += durations[-1]
            if total >= limit:
                break
    if not frames:
        raise GifRefused(f'gif {spec.get("preset")} captured no frames', {'preset': spec.get('preset'), 'why': 'no frames'})
    width = spec['width']

    pictures = []
    for frame in frames:
        height = max(1, round(width * frame.height / max(frame.width, 1)))
        pictures.append(frame if frame.size == (width, height) else frame.resize((width, height), resample))

    height = pictures[0].height
    sample = [0, len(pictures) // 2, len(pictures) - 1]
    mosaic = Image.new('RGB', (width, height * 3))
    for index, which in enumerate(sample):
        mosaic.paste(pictures[which], (0, index * height))
    dest.parent.mkdir(parents=True, exist_ok=True)
    max_bytes = spec.get('max_bytes')
    for colors in (128, 64, 32, 16):
        palette = mosaic.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
        encoded = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in pictures]
        encoded[0].save(dest, save_all=True, append_images=encoded[1:], duration=durations, loop=0, disposal=1)
        size = dest.stat().st_size
        if not max_bytes or size <= max_bytes:
            break

    with Image.open(dest) as written:
        dimensions = written.size
        count = written.n_frames
        total_ms = sum(frame.info.get('duration', 0) for frame in ImageSequence.Iterator(written))
    duration_s = round(total_ms / 1000, 3)
    preview_minimum = gif_preview_minimum(spec)
    if preview_minimum is not None and source_fps is not None:
        preview_minimum = min(preview_minimum, source_fps)
    why = None
    if dimensions[0] != width:
        why = f'width is {dimensions[0]}, preset wants {width}'
    elif duration_s > spec['max_duration_s'] + 0.05:
        why = f'duration is {duration_s} s, preset allows {spec["max_duration_s"]} s'
    elif max_bytes and size > max_bytes:
        why = f'size is {size} bytes, preset allows {max_bytes}; trim or crop the source and retry'
    elif preview_minimum:
        # Eden's GifWriter emits one descriptor per successful sample, even for identical images.
        # Pillow may merge a sampled hold when re-encoding. Check raw cadence with one GIF tick of tolerance.
        if len(frames) * 1000 < preview_minimum * (total - 10):
            why = f'preview needs at least {preview_minimum:g} fps; sampled {len(frames)} frames in {total / 1000:g} s'
        elif count < 2:
            why = f'preview needs at least {preview_minimum:g} fps and more than one distinct image'
    if why:
        dest.unlink(missing_ok=True)
        raise GifRefused(f'gif breaks preset {spec.get("preset")}: {why}', {
            'preset': spec.get('preset'), 'why': why, 'frames': count, 'duration': duration_s, 'size': size})
    receipt = {'frames': count, 'duration': duration_s, 'size': size, 'sha256': digest(dest), 'path': str(dest),
               'width': dimensions[0], 'fps': spec['fps']}
    if preview_minimum:
        receipt.update(frames_sampled=len(frames), sampled_fps=round(len(frames) * 1000 / total, 3))
        if source_fps is not None:
            receipt['source_fps'] = source_fps
    return receipt


def review_class(plan, base, raw_plan=None):
    private = []
    reasons = {}
    segments = plan.get('segments', {})
    raw = plan if raw_plan is None else raw_plan
    raw_segments = raw.get('segments') if isinstance(raw.get('segments'), dict) else {}
    raw_gates = raw.get('gates') if isinstance(raw.get('gates'), dict) else {}
    raw_rows = raw.get('rows') if isinstance(raw.get('rows'), list) else []
    index = library_index()
    plan_keys = {'start', 'rows', 'segments', 'gates', 'setup', 'game_id', 'recover', 'on_failure', 'trace'}
    row_keys = {'id', 'start', 'end', 'steps', 'role', 'evidence', 'budget_min', 'on_failure', 'recover', 'start_gate'}
    step_keys = {'play': {'play', 'on'}, 'gate': {'gate', 'on'}, 'library': {'library', 'on'},
                 'run': {'run', 'args', 'check', 'on'}, 'call': {'call', 'params', 'on', 'job_cap'},
                 'shot': {'shot', 'on'}, 'mark': {'mark', 'on'}, 'copy': {'copy', 'on', 'as'},
                 'json_diff': {'json_diff', 'on'}, 'wait_ms': {'wait_ms', 'on'}}
    read_only = {'status', 'settings.get', 'trace.read', 'trace.counters', 'trace.list', 'modules.list',
                 'tracepoint.status'}

    def add(where, what):
        private.append({'where': where, 'what': what, 'reason': reasons.get(where)})

    def remember_reason(where, item):
        reason = item.get('reason') if isinstance(item, dict) else None
        if isinstance(reason, str) and reason.strip() and '\n' not in reason and '\r' not in reason:
            reasons[where] = reason

    def imported(kind, name, entries, where):
        entry = entries.get(name, {})
        if (not isinstance(entry, dict) or not isinstance(entry.get('library'), str) or
                entry['library'] not in index.get(kind + 's', {})):
            add(where, f'{kind} {name}')
        elif set(entry) != {'library'}:
            overrides = ', '.join(sorted(set(entry) - {'library'}))
            add(where, f'{kind} {name} overrides {overrides}')

    def library(name, where):
        if not isinstance(name, str):
            add(where, f'segment {name}')
            return
        for seg_name, entry in segments.items():
            if seg_name == name or entry.get('library') == name:
                imported('segment', seg_name, raw_segments, where)
                return
        if name not in index.get('segments', {}):
            add(where, f'segment {name}')

    def step(item, where):
        remember_reason(where, item)
        if not isinstance(item, dict):
            add(where, f'{where} invalid step')
            return
        verbs = [key for key in STEP_KINDS if key in item]
        if len(verbs) != 1:
            add(where, f'{where} needs exactly one known verb')
            return
        verb = verbs[0]
        if verb not in step_keys:
            add(where, f'{verb} {item[verb]}')
            return
        for key in sorted(set(item) - step_keys[verb] - {'reason'}):
            add(where, f'{where} key {key}')
        if verb == 'library':
            library(item['library'], where)
        if verb == 'run' and (not isinstance(item['run'], str)
                              or item['run'].partition(':')[0] not in SHARED_HOOKS):
            add(where, f'hook {item["run"]}')
        if verb == 'call' and (not isinstance(item['call'], str) or item['call'] not in read_only):
            add(where, f'call {item["call"]}')

    def composition_item(source, list_keys, dict_keys=()):
        item = {key: value for key, value in source.items()
                if not (key in list_keys and isinstance(value, list) and value)
                and not (key in dict_keys and isinstance(value, dict))}
        item['_keys'] = sorted(source)
        return item

    composition = [
        {'where': 'plan', 'item': composition_item(raw, ('rows', 'setup', 'recover'), ('segments', 'gates'))},
        {'where': 'imports', 'item': {
            kind: {name: entry['library'] if isinstance(entry, dict) and set(entry) == {'library'} else entry
                   for name, entry in entries.items()}
            for kind, entries in (('segments', raw_segments), ('gates', raw_gates))}}]
    setup = raw.get('setup')
    if isinstance(setup, list):
        composition.extend({'where': f'setup {i}', 'item': item} for i, item in enumerate(setup))
    for row in raw_rows:
        where = f'row {row["id"]}'
        composition.append({'where': where, 'item': composition_item(row, ('steps', 'recover'))})
        for key, label in (('steps', 'step'), ('recover', 'recover')):
            if isinstance(row.get(key), list):
                composition.extend({'where': f'{where} {label} {i}', 'item': item}
                                   for i, item in enumerate(row[key]))
    if isinstance(raw.get('recover'), list):
        composition.extend({'where': f'plan recover {i}', 'item': item}
                           for i, item in enumerate(raw['recover']))

    for key in sorted(set(raw) - plan_keys):
        add('plan', f'plan key {key}')
    if 'on_failure' in raw and raw['on_failure'] not in ('continue', 'stop'):
        add('plan', f'plan on_failure {raw["on_failure"]}')
    for kind, entries in (('segment', raw_segments), ('gate', raw_gates)):
        for name in entries:
            imported(kind, name, entries, f'{kind} {name}')
    for row in raw_rows:
        where = f'row {row["id"]}'
        for key in sorted(set(row) - row_keys):
            add(where, f'{where} key {key}')
        for i, item in enumerate(row.get('steps', []) if isinstance(row.get('steps', []), list) else []):
            step(item, f'{where} step {i}')
        for i, item in enumerate(row.get('recover', []) if isinstance(row.get('recover', []), list) else []):
            step(item, f'{where} recover {i}')
    for i, item in enumerate(raw.get('recover', []) if isinstance(raw.get('recover', []), list) else []):
        step(item, f'plan recover {i}')
    setup = raw.get('setup')
    if not isinstance(setup, list) or not setup:
        add('setup', 'no setup plan')
    else:
        for i, item in enumerate(setup):
            remember_reason(f'setup {i}', item)
            via = item.get('via') if isinstance(item, dict) else None
            ref = item.get('ref') if isinstance(item, dict) else None
            reviewed = item.get('reviewed') if isinstance(item, dict) else None
            valid = (via == 'fixture' and isinstance(reviewed, dict)
                     and isinstance(reviewed.get('path'), str) and bool(reviewed['path'])
                     and isinstance(reviewed.get('sha256'), str)
                     and re.fullmatch(r'[0-9a-fA-F]{64}', reviewed['sha256']))
            valid = valid or (via == 'hook' and isinstance(ref, str)
                              and any(ref.startswith(module + ':') for module in SHARED_HOOKS))
            valid = valid or (via == 'segment' and isinstance(ref, str) and ref.startswith('library:')
                              and ref[len('library:'):] in index.get('segments', {}))
            if not valid:
                add(f'setup {i}', f'{via or "unknown"} setup {ref or ""}'.strip())
    missing_reasons = list(dict.fromkeys(item['where'] for item in private if not item['reason']))
    return {'class': 'full' if private else 'library-only', 'private': private,
            'missing_reasons': missing_reasons, 'composition': composition}


def dry_run(manifest_path):
    """Offline only. Raises on a broken manifest; returns the report (missing segments are not an error)."""
    base = manifest_path.parent
    raw = json.loads(published_path(manifest_path).read_text())
    roles_defaulted = [row.get('id') for row in raw.get('rows', []) if 'role' not in row]
    try:
        plan = expand_library(copy.deepcopy(raw))
    except KeyError as error:
        return {'manifest': str(manifest_path), 'errors': [str(error)], 'result': 'BROKEN', 'rows': 0,
                'missing_segments': [], 'references_to_acquire': [], 'available_segments': [],
                'review': {'class': 'full', 'private': [], 'missing_reasons': [], 'composition': []},
                'roles_defaulted': roles_defaulted}
    errors, missing, available, to_acquire = [], [], [], []
    for name, seg in plan.get('segments', {}).items():
        path = base / seg['file']
        if gate_candidate(path):
            errors.append(f'segment {name}: reserved gate candidate is not a published input')
            continue
        if path.is_file():
            if not seg.get('sha256'):
                errors.append(f'segment {name}: no sha256')
                continue
            if seg['sha256'] != digest(path):
                errors.append(f'segment {name}: sha256 mismatch')
                continue
            macro = json.loads(path.read_text())
            if plan.get('game_id') and macro.get('game_id') != plan['game_id']:
                errors.append(f'segment {name}: game_id {macro.get("game_id")}')
            if not macro.get('events'):
                errors.append(f'segment {name}: no events')
            available.append(name)
        elif seg.get('recipe'):
            missing.append(name)
        else:
            errors.append(f'segment {name}: file missing and no recipe')
    if 'scale' in plan and plan.get('scale') not in (None, False, 'off', 'fit'):
        errors.append(f'plan scale {plan.get("scale")!r} is not "fit" or "off"')
    for name, gate in plan.get('gates', {}).items():
        kind = gate.get('kind')
        if kind not in GATE_KINDS:
            errors.append(f'gate {name}: kind {kind}')
            continue
        if not gate.get('cap', 0) > 0:
            errors.append(f'gate {name}: needs a cap > 0')
        if gate.get('recover') and gate['recover'] not in plan.get('segments', {}):
            errors.append(f'gate {name}: recover segment {gate["recover"]!r} is not in segments')
        try:
            if kind == 'image':
                scale = gate['scale'] if 'scale' in gate else plan.get('scale')
                if scale not in (None, False, 'off', 'fit'):
                    errors.append(f'gate {name}: scale {scale!r} is not "fit" or "off"')
                frame = gate.get('frame')
                if frame is not None and not (isinstance(frame, list) and len(frame) == 2
                                               and all(type(n) is int and n > 0 for n in frame)):
                    errors.append(f'gate {name}: frame must be [width, height]')
                elif gate.get('reference_is_roi') and scale == 'fit' and frame is None:
                    errors.append(f'gate {name}: an ROI reference with scale "fit" needs "frame": [width, height]')
                if gate_candidate(base / gate['reference']):
                    errors.append(f'gate {name}: reference uses a reserved candidate path')
                    continue
                approved = reference_approved(base, gate)
                if not approved and gate.get('acquire'):
                    to_acquire.append(name)  # captured the first time the run reaches the screen
                elif not approved:
                    errors.append(f'gate {name}: reference sha256 mismatch')
                if len(gate['roi']) != 4:
                    errors.append(f'gate {name}: roi needs 4 numbers')
                if gate.get('tolerance', DEFAULT_TOLERANCE) == 0 and not gate.get('static'):
                    errors.append(f'gate {name}: tolerance 0 needs "static": true (exact matches fail on animated screens)')
            elif kind == 'log':
                pattern = re.compile(gate['pattern'])
                for number in gate.get('expect_groups', {}):
                    if int(number) > pattern.groups:
                        errors.append(f'gate {name}: expect_groups {number} but the pattern has {pattern.groups} groups')
                if gate.get('equal') and pattern.groups == 0:
                    errors.append(f'gate {name}: "equal" needs capture groups in the pattern')
            elif kind == 'text':
                if not isinstance(gate.get('pane'), str) or not gate['pane']:
                    errors.append(f'gate {name}: text needs a non-empty "pane"')
                if 'point_id' in gate and not (isinstance(gate['point_id'], str) or type(gate['point_id']) is int):
                    errors.append(f'gate {name}: point_id must be a string or integer')
                if 'whole_file' in gate and type(gate['whole_file']) is not bool:
                    errors.append(f'gate {name}: whole_file must be a boolean')
                re.compile(gate['pattern'])
            elif kind == 'change':
                if len(gate['roi']) != 4 or not gate.get('mark'):
                    errors.append(f'gate {name}: change needs "mark" and a 4-number roi')
            elif kind == 'ui':
                if not isinstance(gate.get('match'), dict) or not gate['match']:
                    errors.append(f'gate {name}: ui needs a "match" object')
                else:
                    for key in ('text', 'title', 'tooltip'):
                        if key in gate['match']:
                            re.compile(gate['match'][key])
            elif kind == 'json':
                if not gate.get('expect'):
                    errors.append(f'gate {name}: empty expect')
            elif kind == 'state':
                # A plugin's state through the bridge (state_gate.py): a provider and the keys it must show.
                if not isinstance(gate.get('provider'), str) or not isinstance(gate.get('where', {}), dict):
                    errors.append(f'gate {name}: state needs "provider" and a "where" object')
                if gate.get('transition') not in (None, 'focus') or not (gate.get('where') or gate.get('transition')
                                                                         or gate.get('ack')):
                    errors.append(f'gate {name}: state needs "where", "transition": "focus" or "ack"')
                if 'poll_s' in gate and (type(gate['poll_s']) not in (int, float) or not 0.1 <= gate['poll_s'] <= 1.0):
                    errors.append(f'gate {name}: poll_s must be between 0.1 and 1.0')
            elif kind == 'hook':
                load_hook(base, gate)
        except Exception as error:  # report every broken gate, not just the first
            errors.append(f'gate {name}: {error!r}')
    check_plan_policies(plan, base, errors)
    state = plan['start']
    ids = set()
    rows = plan['rows']
    for index, row in enumerate(rows):
        if 'role' in row and row['role'] not in ('setup', 'test'):
            errors.append(f'row {row["id"]}: role {row["role"]!r} must be "setup" or "test"')
        if row['id'] in ids:
            errors.append(f'row {row["id"]}: duplicate id')
        ids.add(row['id'])
        if row['start'] != state:
            errors.append(f'row {row["id"]}: starts on {row["start"]} but the row before ends on {state}')
        if not row.get('steps'):
            errors.append(f'row {row["id"]}: no steps')
        marks, copies, checked = set(), set(), set()
        for step in row.get('steps', []):
            on = step.get('on', '*')
            if 'play' in step and step['play'] not in plan.get('segments', {}):
                errors.append(f'row {row["id"]}: unknown segment {step["play"]}')
            elif 'play' in step:
                # Never play or record onto a screen nobody checked (MACROS "Hybrid", rule 3). 2026-11-03 lr-03
                # recorded title->main while the game sat in the attract-mode intro movie.
                seg = plan['segments'][step['play']]
                if not (seg.get('start_gate') or on in checked or step.get('unchecked')):
                    errors.append(f'row {row["id"]}: play {step["play"]} on {on} has no start check '
                                  '(a gate step before it, a "start_gate" on the segment, or "unchecked": true)')
                if seg.get('start_gate') and seg['start_gate'] not in plan.get('gates', {}):
                    errors.append(f'segment {step["play"]}: unknown start_gate {seg["start_gate"]}')
                checked.discard(on)
            if 'gate' in step:
                checked.add(on)
            if 'gate' in step:
                gate = plan.get('gates', {}).get(step['gate'])
                if gate is None:
                    errors.append(f'row {row["id"]}: unknown gate {step["gate"]}')
                elif gate.get('kind') == 'change' and (on, gate.get('mark')) not in marks:
                    errors.append(f'row {row["id"]}: change gate {step["gate"]} before its mark {gate.get("mark")!r}')
            if 'run' in step:
                try:
                    load_step(base, step['run'])
                except Exception as error:  # noqa: BLE001 - report any hook that won't load
                    errors.append(f'row {row["id"]}: step hook {step["run"]!r}: {error!r}')
                if step.get('check'):
                    checked.add(on)  # the hook verifies the screen it leaves
                else:
                    checked.discard(on)  # a hook may move the game; check again before the next play
            if 'call' in step and step['call'] not in CALL_METHODS:
                errors.append(f'row {row["id"]}: call {step["call"]!r} is not one of {", ".join(CALL_METHODS)}')
            if 'ui' in step and step['ui'] not in UI_OPS:
                errors.append(f'row {row["id"]}: ui op {step["ui"]!r} is not one of {", ".join(UI_OPS)}')
            if 'mark' in step:
                marks.add((on, step['mark']))
            if 'copy' in step:
                copies.add((on, step.get('as', step['copy'])))
            if 'json_diff' in step and (on, step['json_diff'].get('before')) not in copies:
                errors.append(f'row {row["id"]}: json_diff before {step["json_diff"].get("before")!r} has no earlier copy')
            if isinstance(step.get('gif'), dict):
                _check_gif(plan, base, row, step, f'row {row["id"]}', errors)
                for nested in step['gif'].get('steps') or []:
                    if not isinstance(nested, dict):
                        errors.append(f'row {row["id"]}: gif step must be an object')
                        continue
                    non = nested.get('on', on)
                    if 'play' in nested and nested['play'] in plan.get('segments', {}):
                        seg = plan['segments'][nested['play']]
                        if not (seg.get('start_gate') or non in checked or nested.get('unchecked')):
                            errors.append(f'row {row["id"]}: play {nested["play"]} on {non} has no start check '
                                          '(a gate step before it, a "start_gate" on the segment, or "unchecked": true)')
                        checked.discard(non)
                    if 'gate' in nested:
                        checked.add(non)
                    if 'run' in nested:
                        checked.add(non) if nested.get('check') else checked.discard(non)
                    if 'library' in nested:
                        checked.discard(non)
            elif 'library' in step:
                _check_known_step(plan, base, step, f'row {row["id"]}', errors)
                checked.discard(on)
        if row.get('on_failure') not in (None, 'continue', 'stop'):
            errors.append(f'row {row["id"]}: on_failure {row.get("on_failure")!r} must be "continue" or "stop"')
        if row.get('start_gate') and row['start_gate'] not in plan.get('gates', {}):
            errors.append(f'row {row["id"]}: unknown start_gate {row["start_gate"]!r}')
        if 'recover' in row:
            if not isinstance(row['recover'], list):
                errors.append(f'row {row["id"]}: recover must be a list of steps')
            else:
                for recover_step in row['recover']:
                    _check_known_step(plan, base, recover_step, f'row {row["id"]} recover', errors)
        if 'gif_presets' in row:
            try:
                for name in merged_gif_presets(plan, row):
                    if name not in (row.get('gif_presets') or {}):
                        continue
                    probe = resolve_gif_spec(plan, row, {'name': name, 'preset': name,
                                                        **({'reason': row['gif_presets'][name].get('reason')}
                                                           if isinstance(row['gif_presets'][name], dict) else {})})
                    error = gif_policy_error(probe)
                    if error:
                        errors.append(f'row {row["id"]} gif preset {name}: {error}')
            except ValueError as error:
                errors.append(f'row {row["id"]}: {error}')
        hook = row.get('on_failure_hook')
        hook_spec = hook.get('run') if isinstance(hook, dict) else hook
        if isinstance(hook_spec, str):
            try:
                load_step(base, hook_spec)
            except Exception as error:  # noqa: BLE001
                errors.append(f'row {row["id"]}: on_failure_hook {hook_spec!r}: {error!r}')
        if 'failure_evidence' in row:
            try:
                evidence_config_of(plan, row)
            except ValueError as error:
                errors.append(f'row {row["id"]}: {error}')
        policy = row.get('on_failure') or plan.get('on_failure')
        if policy == 'continue' and index + 1 < len(rows):
            nxt = rows[index + 1]
            if not start_gate_of(plan, nxt):
                errors.append(f'row {row["id"]}: on_failure continue needs a start gate on {nxt["id"]}')
            if recover_steps_of(plan, nxt) is None:
                errors.append(f'row {row["id"]}: on_failure continue needs a recover list on {nxt["id"]} or the plan')
        state = row['end']
    packet = packet_gate.check(plan, base, raw)
    packet['plan_identity'] = plan_identity(plan)
    errors.extend(packet['errors'])
    effects = effect_report(plan, base, errors)
    report = {'manifest': str(manifest_path), 'manifest_sha256': digest(manifest_path), 'rows': len(plan['rows']),
              'available_segments': available, 'missing_segments': missing, 'references_to_acquire': to_acquire,
              'gates': len(plan.get('gates', {})), 'errors': errors, 'review': review_class(plan, base, raw),
              'roles_defaulted': roles_defaulted, 'packet_gate': packet,
              'result': 'BROKEN' if errors else ('READY_TO_RECORD' if missing or to_acquire else 'READY')}
    report.update(effects)
    return report


def up_check(manifest_path, config=None):
    report = dry_run(manifest_path)
    plan = json.loads(manifest_path.read_text())
    if 'target' not in plan:
        report['errors'].append('packet gate: rows.json has no "target" (the build the rows were checked against)')
        report['result'] = 'BROKEN'
    declared = plan.get('target')
    if isinstance(declared, dict) and declared.get('kind') == 'external-release':
        try:
            if config is None and manifest_path.parent.name == 'rows':
                config = json.loads((manifest_path.parent.parent / 'config.json').read_bytes())
            external_target.verify_config(declared, config)
            report['packet_gate']['target_label'] = external_target.label(declared)
        except (OSError, ValueError) as error:
            message = f'packet gate: external release: {error}'
            report['errors'].append(message)
            report['packet_gate']['errors'] = [*report['packet_gate'].get('errors', []), message]
            report['packet_gate']['result'] = report['result'] = 'BROKEN'
        return report
    target = declared.get('plugin') if isinstance(declared, dict) else {}
    target = target if isinstance(target, dict) else {}
    sha256 = target.get('nro_sha256')
    if config is not None and isinstance(sha256, str) and sha256:
        pins = [pin for item in config.get('instances', []) for pin in item.get('plugins', [])
                if isinstance(pin.get('sha256'), str) and pin['sha256'].lower() == sha256.lower()]
        if not pins:
            report['errors'].append(f'packet gate: target NRO {sha256[:12]}… is not a plugin pin of this run')
        for pin in pins:
            path = Path(pin['path'])
            commit = target.get('commit', '')
            commit = commit[:8] if isinstance(commit, str) else ''
            try:
                if commit.encode('ascii') not in path.read_bytes():
                    report['errors'].append(f'packet gate: target NRO {path.name} does not carry commit {commit}')
            except (OSError, UnicodeError) as error:
                report['errors'].append(f'packet gate: target NRO {path.name} cannot be read: {error}')
        if report['errors']:
            report['result'] = 'BROKEN'
    return report


def effect_report(plan, base, errors):
    """Dry-run facts of the checked-effect rules: rows with an effect gate, rows the judge sees (an "expected"
    line), the judge command, the stop rule. A missing judge script is a warning (its rows end RAN-UNVERIFIED)."""
    def walk(steps):
        for s in steps or []:
            if isinstance(s, dict) and isinstance(s.get('gif'), dict):
                yield from walk(s['gif'].get('steps'))
            elif isinstance(s, dict):
                yield s
    gates = plan.get('gates', {})
    rows = [r for r in plan.get('rows', []) if not str(r.get('id', '')).startswith('S-')]
    effect = [r['id'] for r in rows if any(s.get('gate') in gates and (s.get('effect') or gates[s['gate']].get('effect'))
                                           for s in walk(r.get('steps')))]
    for name, gate in gates.items():
        if gate.get('effect') and gate.get('kind') == 'change' and not gate.get('mark'):
            errors.append(f'effect gate {name}: a change gate needs "mark"')
    out = {'effect_rows': len(effect), 'rows_without_effect_gate': len(rows) - len(effect),
           'expected_rows': sum(1 for r in rows if r.get('expected')),
           'require_effect': bool(plan.get('require_effect')),
           'stop_after_consecutive_failures': plan.get('stop_after_consecutive_failures')}
    judge = plan.get('judge')
    if isinstance(judge, dict) and judge.get('cmd'):
        out['judge'] = {'cmd': judge['cmd'], 'present': (base / judge['cmd']).is_file()}
        if not out['judge']['present']:
            out.setdefault('warnings', []).append(f'judge {judge["cmd"]} not found: judged rows end RAN-UNVERIFIED')
    return out


class StopRun(Exception):
    pass


class GateEvidenceTimeout(RuntimeError):
    pass


class StepContext:
    """What a project step hook gets: the runner's own tools, bound to one instance and the current row.

    A hook is plain Python in the plugin's repo (rows.json: {"run": "eden/steps.py:open_defaults", "args": {...}}).
    It can call control methods (input included), take screenshots, play segments, check gates and operate the
    frontend. Everything goes through the runner, so STOP/STOP-INPUT, the pace cap and actions.jsonl still apply.
    """

    def __init__(self, runner, on):
        self.runner, self.on = runner, on
        self.instance = runner.instances[on]
        self.row_dir = runner.row_dir

    def call(self, method, params=None, job_cap=15):
        return self.runner.call(self.on, method, params, job_cap=job_cap)

    def ssh(self, host, command, timeout=60, input=None):
        self.check_stop()
        if getattr(self.runner, 'replaying', False):
            raise RuntimeError('ctx.ssh is not available in replay: a fixture has no remote host')
        if not isinstance(host, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]*', host):
            raise RuntimeError(f'ctx.ssh: unsafe host {host!r}')
        if isinstance(command, str):
            remote = [command] if command else []
        elif isinstance(command, list) and command and all(isinstance(arg, str) for arg in command):
            remote = command
        else:
            remote = []
        if not remote or any('\0' in arg for arg in remote):
            raise RuntimeError('ctx.ssh: command must be a non-empty string or list of strings without NUL')
        if isinstance(timeout, bool) or not isinstance(timeout, numbers.Real) or not 0 < timeout <= 900:
            raise RuntimeError('ctx.ssh: timeout must be a number in (0, 900]')
        options = _SSH_OPTIONS_FOR_TESTS
        if options is not None and host != '127.0.0.1':
            raise RuntimeError('ctx.ssh: test options are restricted to 127.0.0.1')
        life = _ssh_lifecycle()
        argv = None
        opened = False

        def stop(diagnosis, prefix=''):
            detail = life.ssh_diagnosis_with_receipt(diagnosis)
            self.log({'ssh': host, 'argv': argv, 'transport_failure': True,
                      'phase': diagnosis.get('phase', 'unknown'), 'cause': diagnosis.get('cause', 'unknown'),
                      'evidence': diagnosis.get('evidence', 'unavailable'), 'diagnosis': detail})
            raise RuntimeError(f'ctx.ssh {host}: {prefix}{detail}')

        try:
            with life.SshMux(host, ssh_options=options or (), evidence_dir=self.runner.out,
                             receipt_dir=self.runner.out, allow_master_retry=False) as mux:
                opened = True
                argv = ['ssh', '-T', *mux.rider_args, host, *remote]
                try:
                    self.check_stop()
                except StopRun as error:
                    self.log({'ssh': host, 'argv': argv, 'stopped': True, 'reason': str(error)})
                    raise
                started = time.monotonic()
                try:
                    done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, input=input)
                except subprocess.TimeoutExpired:
                    diagnosis = life.ssh_transport_failure(mux, 'ssh', None, '', timed_out=True)
                    diagnosis = life.ssh_record(diagnosis, 'ssh', 'ctx.ssh', self.runner.out)
                    stop(diagnosis, f'remote command exceeded {timeout} s; it may still be running on the host; ')
                except OSError as error:
                    diagnosis = life.ssh_transport_failure(mux, 'ssh', 255, str(error))
                    diagnosis = life.ssh_record(diagnosis, 'ssh', 'ctx.ssh', self.runner.out)
                    stop(diagnosis)
                elapsed = time.monotonic() - started
                diagnosis = life.ssh_transport_failure(mux, 'ssh', done.returncode, done.stderr)
                if diagnosis:
                    diagnosis = life.ssh_record(diagnosis, 'ssh', 'ctx.ssh', self.runner.out)
                    stop(diagnosis)
                self.log({'ssh': host, 'argv': argv, 'returncode': done.returncode, 'seconds': elapsed})
                return {'returncode': done.returncode, 'stdout': done.stdout, 'stderr': done.stderr,
                        'seconds': elapsed}
        except life.LedgerTransport as error:
            stop(error.diagnoses[-1])
        except (life.Refused, OSError) as error:
            if opened:
                raise
            diagnosis = {'line': f'ssh mux failed: {error}; attempt phase unknown; cause: local mux failure; retry: no',
                         'transient': False, 'phase': 'unknown', 'cause': 'local mux failure',
                         'evidence': 'unavailable'}
            diagnosis = life.ssh_record(diagnosis, 'ssh', 'ctx.ssh master', self.runner.out)
            stop(diagnosis)

    def shot(self, name):
        return self.runner.shot(self.on, name)

    def play(self, segment, *, among=None):
        """Play a plan segment. `among` declares the closed set of names this call may take, for a name computed at
        run time: the packet gate checks every declared name (G8), and a name outside the set stops before any input."""
        if among is not None and segment not in among:
            raise RuntimeError(f'{segment} is not among the names this step declares')
        if segment not in self.runner.play_names():
            raise RuntimeError(f'G8: ctx.play("{segment}") is a name the packet gate did not check for this plan; '
                               'nothing was sent')
        return self.runner.play(self.on, segment)

    def gate(self, name):
        return self.runner.gate(self.on, name)

    def ui(self, op, target=None, **params):
        return self.runner.ui(self.on, {'ui': op, **({'target': target} if target is not None else {}), **params})

    def press(self, button, ms=120):
        """A scripted press (a route step in code, not a model looking after each input)."""
        self.call('input.button', {'button': button, 'state': 'tap', 'duration_ms': ms, 'lease_ms': ms + 500})
        time.sleep(ms / 1000 + .05)

    def stick(self, x, y, ms=250):
        self.call('input.stick', {'stick': 'left', 'x': x, 'y': y, 'lease_ms': ms})
        time.sleep(ms / 1000)
        self.call('input.stick', {'stick': 'left', 'x': 0, 'y': 0, 'lease_ms': 100})

    def wait_log(self, source, pattern, cap=10):
        """Wait for a regex in an instance file (lines written during this row), like a log gate."""
        lines = self.runner.check_gate_spec(self.on, {'kind': 'log', 'source': source, 'pattern': pattern, 'cap': cap},
                                            'hook-log')
        return lines[self.on]  # the matched text

    def log(self, record):
        self.runner.log({'hook': True, 'on': self.on, **record})

    def check_stop(self):
        self.runner.check_stop()


def node_text(node, key):
    """A ui.tree widget's text/title/tooltip: top level for buttons and labels, but only under
    properties.<name>.value for some widgets (QMessageBox text, window titles), as pkg4 found on 2026-11-03."""
    value = node.get(key)
    if value in (None, ''):
        props = node.get('properties') or {}
        for name in {'title': ('windowTitle', 'title'), 'text': ('text',), 'tooltip': ('toolTip', 'tooltip')}[key]:
            entry = props.get(name)
            value = entry.get('value') if isinstance(entry, dict) else entry
            if value not in (None, ''):
                break
    return '' if value is None else str(value)


def load_step(base, spec):
    """'eden/steps.py:open_defaults' -> the function (path relative to the rows.json folder, or absolute)."""
    path, _, function = spec.partition(':')
    if not function:
        raise ValueError(f'step hook {spec!r} needs "<file>.py:<function>"')
    if path in SHARED_HOOKS:
        # The shared route blocks next to this file (docs/ROUTES.md): {"run": "routes:to_main"}.
        module_path = _HERE / f'{path}.py'
    else:
        module_path = Path(path) if Path(path).is_absolute() else base / path
    module_spec = importlib.util.spec_from_file_location('step_hook_' + module_path.stem, module_path)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return getattr(module, function)


class PipeClient:
    """Eden control over a Windows named pipe (the Ally: \\\\.\\pipe\\<name>), same JSON-lines protocol as edenctl's
    Unix-socket Client: one {"id", "method", "params"} line per connection, one reply line with the same id."""

    def __init__(self, path, timeout=10.0, opener=open):
        self.path, self.timeout, self.opener = path, timeout, opener

    def request(self, method, params=None):
        import uuid
        request_id = uuid.uuid4().hex
        payload = json.dumps({'id': request_id, 'method': method, 'params': params or {}},
                             allow_nan=False, separators=(',', ':')).encode() + b'\n'
        deadline = time.monotonic() + self.timeout
        while True:  # the pipe server may be between connections: retry the open until the deadline
            try:
                pipe = self.opener(self.path, 'r+b', buffering=0)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(.05)
        with pipe:
            pipe.write(payload)
            data = bytearray()
            while b'\n' not in data:
                if time.monotonic() > deadline:
                    raise TimeoutError('control request deadline exceeded')
                chunk = pipe.read(65536)
                if not chunk:
                    raise RuntimeError('Eden closed the pipe before replying')
                data.extend(chunk)
        response = json.loads(data.split(b'\n', 1)[0])
        if not isinstance(response, dict) or response.get('id') != request_id:
            raise RuntimeError('invalid response or mismatched request id')
        return response


SWITCH_SCHEMES = ('usb://', 'pi://', 'switch://', 'autopilot://')


def require_instance_targets(plan, instances):
    if any(seat.get('hardware') or str(seat.get('socket', '')).startswith(SWITCH_SCHEMES)
           for seat in instances.values()):
        parity_admission.require_switch_target(plan)


def switch_remote_dir():
    """Where the real-Switch client lives (ssbu-switch-remote tools/host), like EDENCTL_DIR for Eden."""
    import os
    return os.environ.get('SWITCH_REMOTE_DIR', str(Path.home() / 'ssbu-switch-remote' / 'tools' / 'host'))


def default_client_factory():
    """Unix socket path -> edenctl Client; \\\\.\\pipe\\name -> PipeClient (Windows hosts such as the Ally);
    usb://TTY (the ESP32-S3 wired pad on a real Switch), pi://, switch:// or autopilot:// -> switch-remote's client,
    which answers the same control methods (macro.play device-timed at 60 Hz, input.*, ui.screenshot from OBS)."""
    def make(socket_path):
        if str(socket_path).startswith(SWITCH_SCHEMES):
            if switch_remote_dir() not in sys.path:
                sys.path.insert(0, switch_remote_dir())
            from switch_remote import make_client
            return make_client(str(socket_path))
        if str(socket_path).startswith('\\\\.\\pipe\\'):
            return PipeClient(socket_path)
        sys.path.insert(0, EDENCTL_DIR)
        from edenctl import Client
        return Client(socket_path, 10)
    return make


class RecoveryFailed(RuntimeError):
    """Getting a row back to its start gate failed; Eden is not rebooted."""


class UnmetRecovery(RecoveryFailed):
    def __init__(self, failure):
        self.failure = failure
        super().__init__(str(failure))


class Runner:
    # Filled after the class body. A plugin hook can add a kind: step_handlers['kind'] = fn(self, on, step)
    # and step_kind.extra = tuple(step_handlers).
    step_handlers = {}

    @property
    def last_gate_outcome(self):
        slots = (slot for slot in getattr(self, '_gate_results', ())
                 if slot['value'] is not None or slot.get('ticket') is not None
                 and slot['ticket'].revoked_for('lock_timeout'))
        latest = max(slots, key=lambda slot: slot['sequence'], default=None)
        if latest is None:
            return getattr(self, '_gate_result_default', None)
        return latest['value'] if latest['value'] is not None else latest['timeout']

    @last_gate_outcome.setter
    def last_gate_outcome(self, value):
        # Each invocation keeps its own slot, so a late result cannot overwrite a successor.
        self._gate_results = []
        self._gate_result_default = value

    def __init__(self, manifest_path, instances, out, pace_minutes, client_factory=None, on_failure=None,
                 instances_sha256=None, boot_directory=None):
        self.boot_directory = boot_directory
        self.manifest_path = manifest_path
        self.base = manifest_path.parent
        self.plan = expand_library(json.loads(published_path(manifest_path).read_text()))
        require_instance_targets(self.plan, instances)
        self.instances = instances
        self.instances_sha256 = instances_sha256
        self.default = next(iter(instances))
        self._play_names = None
        self.out = out
        self.out.mkdir(parents=True, exist_ok=True)
        self.stills = still_fresh.Ledger(self.out, frames=(self.plan.get('still_freshness') or {}).get('frames', 180))
        self._frame_sources = {}
        self.still_records = {}
        self.row_stills_refused = []
        # bridge_on's captures: out/bridge-run (socket), out/bridge-run-<instance> (file transport, one each).
        for capture_path in sorted(self.out.glob('bridge-run*/capture.json')):
            capture = json.loads(capture_path.read_text())
            instance = capture.get('instance')
            if instance in self.instances and capture.get('bridge_log') and not self.instances[instance].get('bridge_log'):
                self.instances[instance]['bridge_log'] = capture['bridge_log']
        self.row_dir = self.out
        self.on_failure_cli = on_failure
        self.outcomes = {}
        self.recovered_to = None
        self.current_on = self.default
        self.current_row = None
        self.captures = None
        if client_factory is None:
            client_factory = default_client_factory()
        self.clients = {key: client_factory(inst['socket']) for key, inst in instances.items()}
        pace = self.out / 'pace.json'
        if not pace.exists():
            pace.write_text(json.dumps({'started': time.time(), 'first_row_done': None}) + '\n')
        self.pace = json.loads(pace.read_text())
        self.pace_seconds = pace_minutes * 60
        self.capture_fixtures = False
        self.replaying = False
        self.cause_counts = {}
        self.early_stop = None
        self.screen_reached = False
        self.last_gate_outcome = None
        self.gate_saw_evidence = []
        self.scales_used = []
        self._arm_frames = False
        self._gate_baseline = None
        self._gate_latest = None
        self._gate_owner = None
        self._gate_lock = threading.RLock()
        self._gate_context = threading.local()
        self._gate_sequence = itertools.count()
        self.session = None
        self.session_unavailable = None
        self.session_attempt_started = None
        self.session_file = None  # per_row_files: {'path', 'row', 'rows', 'file_rec_ms'} of the file OBS writes now
        self.effects_passed = []  # effect gates ("effect": true on the gate or its step) that passed in this row
        self.unverified_hooks = []
        self.empty_effect_hooks = []
        self.consecutive_failures = 0
        self.judge_workers = []   # (row id, Popen) of the background judge jobs (judge_queue.py)
        self.executed_rows = []   # this run's rows, in the order they ran (the verdict stop rule's order)

    # --- effect gates, the judge and the stop rule (operator rule, 2026-11-16) ---------------------------------------
    def judge_config(self):
        cfg = self.plan.get('judge')
        return cfg if isinstance(cfg, dict) and cfg.get('cmd') else None

    def passed_status(self, receipt):
        """Status of a row whose steps all passed: never PASS before its effect is checked. With a judge, the row is
        RAN-UNVERIFIED (judge pending) until judge_queue merges the verdict; without one, PASS needs a passed effect
        gate when the plan has require_effect."""
        receipt['gates_status'] = 'PASS'
        receipt['effects_passed'] = list(self.effects_passed)
        row = self.current_row or {}
        is_test = bool(row) and row_role(row) == 'test'
        skipped_pending = row.get('judge') == 'skip' and (
            bool(self.unverified_hooks) or row.get('outcome') == 'visual' or (is_test and 'target' in self.plan))
        judge_pending = self.judge_config() and not skipped_pending
        blockers = []
        if row.get('outcome') == 'visual':
            for name in row.get('visual_captures', []):
                blocker = {'kind': 'visual', 'source': 'row', 'capture': name,
                           'text': f'visual read pending for {name}'}
                reuse = row.get('visual_capture_sources', {}).get(name)
                if reuse is not None:
                    blocker['reuse_from'] = reuse
                blockers.append(blocker)
            for name in row.get('visual_film_cues', []):
                blockers.append({'kind': 'visual', 'source': 'row', 'film_cue': name,
                                 'text': f'film still read pending for {name}'})
            if not blockers:
                blockers.append({'kind': 'visual', 'source': 'row', 'text': 'visual read pending'})
        blockers.extend({'kind': kind, 'source': spec, 'text': f'hook {spec}: {marker}'}
                        for spec, kind, marker in self.unverified_hooks)
        required = bool(self.plan.get('require_effect')) or (is_test and 'target' in self.plan)
        if is_test and self.empty_effect_hooks:
            blockers.extend({'kind': 'effect', 'source': spec, 'text': f'effect hook {spec} returned {reason}'}
                            for spec, reason in self.empty_effect_hooks)
        if not judge_pending and required and not self.effects_passed and row.get('outcome') != 'visual':
            _, reason = judge_queue.gates_only_status(self.effects_passed, required)
            blockers.append({'kind': 'effect', 'source': 'row', 'text': reason})
        receipt['blockers'] = blockers
        if judge_pending:
            receipt['status'] = 'RAN-UNVERIFIED'
            receipt['status_reason'] = 'judge pending'
            receipt['judge'] = {'state': 'pending'}
            return receipt['status']
        if self.judge_config() and skipped_pending:
            receipt['judge'] = {'state': 'skipped'}
        if not blockers:
            receipt['status'] = 'PASS'
            return 'PASS'
        nonvisual = next((blocker for blocker in blockers if blocker['kind'] != 'visual'), None)
        receipt.update(status='RAN-UNVERIFIED', review=True,
                       review_kind='unverified' if nonvisual else 'visual',
                       status_reason=(nonvisual or blockers[0])['text'])
        if any(blocker['kind'] == 'visual' for blocker in blockers):
            receipt['visual_read'] = {'state': 'pending'}
        return receipt['status']

    def queue_judge(self, row_id, clip=None):
        """Write the row's judge job and start its worker; never blocks the console. Only rows whose deterministic
        gates passed are judged (a FAILED row keeps its gate failure)."""
        cfg = self.judge_config()
        receipt_path = self.out / f'{row_id}.json'
        if cfg is None or not receipt_path.is_file():
            return None
        receipt = json.loads(receipt_path.read_text())
        if receipt.get('gates_status') != 'PASS' or (receipt.get('judge') or {}).get('state') != 'pending':
            return None
        row = next((r for r in self.plan['rows'] if r['id'] == row_id), {'id': row_id})
        if row.get('judge') == 'skip':
            # a setup row (fixture, navigation): no gameplay effect to judge; its gates are its evidence
            blockers = receipt.get('blockers') or []
            if blockers:
                nonvisual = next((blocker for blocker in blockers if blocker['kind'] != 'visual'), None)
                receipt.update(status='RAN-UNVERIFIED', review=True,
                               review_kind='unverified' if nonvisual else 'visual',
                               status_reason=(nonvisual or blockers[0])['text'], judge={'state': 'skipped'})
                if any(blocker['kind'] == 'visual' for blocker in blockers):
                    receipt['visual_read'] = {'state': 'pending'}
            else:
                receipt.update(status='PASS', status_reason='setup row: judge skipped', judge={'state': 'skipped'})
            receipt_path.write_text(json.dumps(receipt, indent=2, default=str) + '\n')
            return None
        try:
            job = judge_queue.write_job(self.out, row, receipt_path, self.base, cfg, clip,
                                        self.plan.get('known_issues'), self.still_records)
            proc = judge_queue.start_worker(job, self.out / 'judge' / 'workers.log')
        except Exception as error:  # noqa: BLE001 - a job that can't start leaves the row RAN-UNVERIFIED
            judge_queue.merge_receipt(receipt_path, lambda r: r.update(
                judge={'state': 'error', 'error': repr(error)[:300]}, status='RAN-UNVERIFIED', review=True,
                status_reason=f'judge job could not start: {error!r}'[:300]))
            self.log({'judge': row_id, 'error': repr(error)[:300]})
            return None
        self.judge_workers.append((row_id, proc))
        judge_queue.merge_receipt(receipt_path, lambda r: r['judge'].update(state='pending', job=str(job)))
        self.log({'judge': row_id, 'queued': str(job), 'clip': clip})
        return job

    def verdict_stop(self):
        """The stop rule over landed verdicts: N FAILED rows in a row, in this run's row order (a judge FAIL turns a
        receipt FAILED after the row ended). A row whose verdict is still pending ends the scan (undecided), so the
        stop may come a row or two late. Returns the early-stop record, or None."""
        n = self.plan.get('stop_after_consecutive_failures')
        if not n or not self.judge_config():
            return None
        streak = []
        for row_id in self.executed_rows:
            path = self.out / f'{row_id}.json'
            try:
                receipt = json.loads(path.read_text())
            except (OSError, ValueError):
                break
            if receipt.get('status') == 'FAILED':
                streak.append(row_id)  # a family row's FAILED counts; only KNOWN-PRODUCT-ISSUE verdicts are exempt
                if len(streak) >= int(n):
                    early = {'result': f'{len(streak)} consecutive failed rows by verdict: {", ".join(streak)}',
                             'cause': 'consecutive-failures', 'kind': 'verdicts', 'count': len(streak),
                             'rows': list(streak), 'rule': 'stop_after_consecutive_failures'}
                    self.early_stop = early
                    return early
            elif (receipt.get('judge') or {}).get('state') == 'pending':
                break
            elif receipt.get('status') == 'KNOWN-PRODUCT-ISSUE':
                continue  # an operator-known product issue neither counts nor breaks a streak
            else:
                streak = []
        return None

    def known_issue_row(self, row_id):
        return any(row_id in (issue or {}).get('rows', []) for issue in (self.plan.get('known_issues') or {}).values())

    def index_evidence(self, row_id, clip):
        """plan evidence_index {file: {title, rows}}: one line per landed clip of a listed row (P1-SWAP-EVIDENCE.md)."""
        for name, spec in (self.plan.get('evidence_index') or {}).items():
            if row_id not in (spec or {}).get('rows', []):
                continue
            path = self.out / name
            if not path.is_file():
                path.write_text(f'# {spec.get("title", name)}\n\nRun `{self.out}`, plan `{self.manifest_path}`. One '
                                'line per row as its clip closes (status at that moment; the judge verdict lands '
                                'later in the receipt).\n\n| Row | Status | Clip | Receipt |\n|---|---|---|---|\n')
            try:
                status = json.loads((self.out / f'{row_id}.json').read_text()).get('status')
            except (OSError, ValueError):
                status = None
            with path.open('a') as f:
                f.write(f'| {row_id} | {status} | `{clip}` | `{self.out / (row_id + ".json")}` |\n')

    def finish_judging(self):
        """After the last row (the console is idle): wait for the outstanding verdicts (plan judge.wait_s, default
        900 s), then write FAILING.md and rerun.json."""
        cfg = self.judge_config() or {}
        until = time.monotonic() + float(cfg.get('wait_s', 900))
        for row_id, proc in self.judge_workers:
            try:
                proc.wait(timeout=max(0.0, until - time.monotonic()))
            except subprocess.TimeoutExpired:
                self.log({'judge': row_id, 'still_running': True})
        return judge_queue.failing_report(self.out, self.plan, self.manifest_path)

    # --- control -------------------------------------------------------------------------------------------------
    def _gate_valid(self):
        token = getattr(self._gate_context, 'token', None)
        gate = getattr(self._gate_context, 'gate', None)
        return (not macro_gate.abandoned()
                and (gate is None or time.monotonic() < gate['deadline'])
                and (token is None or (self._gate_owner is token and not token.is_abandoned())))

    @contextmanager
    def _gate_publication(self):
        gate = getattr(self._gate_context, 'gate', None)
        if gate is None:
            remaining = STILL_PUBLICATION_CAP
            on = getattr(self._gate_context, 'plain_screenshot', None)
            subject = f'screenshot on {on}' if on is not None else 'still publication'
            reason = (f'{subject}: gate evidence was still being written by an earlier check '
                      f'within {STILL_PUBLICATION_CAP} s')
        else:
            remaining = max(0.0, gate['deadline'] - time.monotonic())
            reason = (f'gate {gate["name"]} on {gate["on"]} did not pass within {gate["cap"]} s: '
                      'gate evidence was still being written by an earlier check')
        if remaining <= 0 or not self._gate_lock.acquire(timeout=remaining):
            raise GateEvidenceTimeout(reason)
        try:
            if gate is not None and time.monotonic() >= gate['deadline']:
                raise GateEvidenceTimeout(reason)
            yield
        finally:
            self._gate_lock.release()

    def _gate_result(self, slot, outcome):
        gate = getattr(self._gate_context, 'gate', None)
        if gate is not None:
            gate['outcome'] = (slot, outcome)
        elif not macro_gate.abandoned():
            slot['value'] = outcome

    def log(self, record):
        gate = getattr(self._gate_context, 'gate', None)
        if gate is not None:
            record = {**self._evidence_paths(record, gate['paths']), 'time': time.time()}
            gate['logs'].append(json.dumps(record) + '\n')
            return
        pending = getattr(self._gate_context, 'deferred_logs', None)
        if pending is not None:
            pending.append(record)
            return
        with self._gate_publication():
            if not self._gate_valid():
                return
            record['time'] = time.time()
            with (self.out / 'actions.jsonl').open('a') as f:
                f.write(json.dumps(record) + '\n')

    def check_stop(self):
        for name in ('STOP', 'STOP-INPUT'):
            if (self.out / name).exists():
                raise StopRun(f'{name} present: ' + (self.out / name).read_text().strip()[:200])
        if not self.pace['first_row_done'] and time.time() - self.pace['started'] > self.pace_seconds:
            raise StopRun(f'pace: no row finished {self.pace_seconds // 60} minutes after the run started')

    def call(self, on, method, params=None, job_cap=15, running_ok=False, *, secret_value=False):
        """One control call. An accepted job is followed to completion within job_cap seconds. With running_ok, a
        job still running at the cap is fine: a ui click that opens a modal dialog (Host Room, a confirm box) stays
        running until that dialog is handled, by design (CLIControl.md); the next gate checks the outcome."""
        if method not in ('macro.stop', 'input.reset', 'recording.stop', 'recording.session_mark', 'recording.session_split',
                          'recording.session_ensure', 'recording.session_stop'):
            self.check_stop()  # cleanup and bookkeeping calls still go through after a STOP
        if not self._gate_valid():
            raise closed_loop.DispatchRejected(f'{method} on {on}: request was abandoned')
        try:
            reply = self.clients[on].request(method, params or {})
        except Exception:
            if secret_value:
                raise RuntimeError(f'{method} on {on}: password entry transport failed') from None
            raise
        if not self._gate_valid():
            raise closed_loop.DispatchRejected(f'{method} on {on}: request was abandoned')
        self.log({'on': on, 'method': method, 'params': {'property': 'text'} if secret_value else params,
                  'ok': reply.get('ok')})
        if not reply.get('ok'):
            if secret_value:
                raise RuntimeError(f'{method} on {on}: password entry rejected')
            raise RuntimeError(f'{method} on {on}: {reply}')
        value = reply.get('result')
        if isinstance(value, dict) and value.get('accepted') and value.get('job'):
            until = time.monotonic() + job_cap
            while True:
                if not self._gate_valid():
                    raise closed_loop.DispatchRejected(f'{method} on {on}: request was abandoned')
                job = self.clients[on].request('jobs.get', {'job': value['job']})
                if not self._gate_valid():
                    raise closed_loop.DispatchRejected(f'{method} on {on}: request was abandoned')
                state = (job.get('result') or {}).get('state')
                if state in ('done', 'completed', 'finished'):
                    break
                if state in ('failed', 'error') or not job.get('ok'):
                    if secret_value:
                        raise RuntimeError(f'{method} job on {on}: password entry failed')
                    raise RuntimeError(f'{method} job on {on}: {job}')
                if time.monotonic() > until:
                    if running_ok and state == 'running':
                        self.log({'on': on, 'method': method, 'job': value['job'], 'left_running': True})
                        break
                    raise RuntimeError(f'{method} job on {on} still {state} after {job_cap} s')
                time.sleep(.1)
        return None if secret_value else value

    def _candidate_shot(self, on, name, gate):
        target = self.instances[on].get('screenshot_target')
        if not target:
            tree = self.call(on, 'ui.tree', {'brief': True, 'visible_only': True}) or []
            target = next((n['id'] for n in tree if n.get('class') == 'GRenderWindow'), 'all')
        final = self.row_dir / f'{on}-{time.strftime("%H%M%S", time.gmtime())}Z-{time.time_ns() % 10**6:06d}-{name}.png'
        with tempfile.NamedTemporaryFile(dir=self.row_dir, prefix=GATE_CANDIDATE_PREFIX, suffix='.png',
                                         delete=False) as stream:
            path = Path(stream.name)
        gate['temporary'].append(path)
        gate['paths'][str(path)] = str(final)
        reply = self.call(on, 'ui.screenshot', {'target': target, 'path': str(path)})
        if not self._gate_valid():
            raise closed_loop.DispatchRejected('screenshot requalification was abandoned')
        gate['pictures'].append((path, final))
        item = None
        try:
            source = gate['frame_sources'].get(on)
            source = copy.copy(source) if source is not None else still_fresh.FrameSource(
                self.instances[on].get('bridge_log'))
            gate['frame_sources'][on] = source
            frame = source.read()
            if not self._gate_valid():
                raise closed_loop.DispatchRejected('screenshot requalification was abandoned')
            ledger = still_fresh.Ledger(self.out, frames=self.stills.frames)
            ledger.runs = gate['runs']

            def prepare(record, run):
                nonlocal item
                record, run = dict(record), dict(run)
                if run['first_file'] == path.name:
                    run['first_file'] = final.name
                    record['first_identical'] = final.name
                record.update(file=final.name, path=str(final))
                record = still_fresh.PreparedRecord(record)
                gate['runs'][on] = run
                gate['still_records'][str(path)] = record
                gate['new_records'].append(str(path))
                gate['stills'].append((path, final, record, run))
                if still_fresh.refused(record):
                    item = {'file': final.name, 'reason': record['reason']}
                    gate['refused'].append(item)

            ledger.record(on, path, reply, frame, commit=prepare)
            if item is not None:
                self.log({'still_refused': item})
        except Exception as error:  # noqa: BLE001
            if not self._gate_valid():
                raise
            reason = f'freshness check failed: {error!r}'[:200]
            gate['still_records'][str(path)] = {
                'file': final.name, 'path': str(final), 'on': on, 'status': 'error', 'reason': reason,
            }
            gate['new_records'].append(str(path))
            item = {'file': final.name, 'reason': reason}
            gate['errors'].append(item)
            self.log({'still_error': item})
        if self.captures is not None:
            utc = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            try:
                status = self.call(on, 'status', {})
                status = ({key: value for key, value in status.items()
                           if isinstance(value, (str, int, float, bool, type(None)))}
                          if isinstance(status, dict) else None)
            except Exception:  # noqa: BLE001
                if not self._gate_valid():
                    raise
                status = None
            gate['captures'].append(self._capture_record(name, path, final, utc, status))
        data = path.read_bytes()
        if gate['baseline'] is None:
            gate['baseline'] = data
        gate['latest'] = data
        return path

    def _still_record(self, path):
        gate = getattr(self._gate_context, 'gate', None)
        records = gate['still_records'] if gate is not None else self.still_records
        return records.get(str(path))

    def _capture_record(self, name, path, final, utc, status):
        record = self._still_record(path)
        fresh = ({key: value for key, value in record.items() if isinstance(value, (str, int, float, bool, type(None)))}
                 if isinstance(record, dict) else None)
        return {'name': name, 'file': final.name, 'sha256': digest(path), 'utc': utc, 'status': status, 'fresh': fresh}

    def _retire_gate_picture(self, path):
        gate = getattr(self._gate_context, 'gate', None)
        if gate is not None and str(path) in gate['paths']:
            gate['retired'].add(str(path))
        else:
            Path(path).unlink(missing_ok=True)

    def _gate_reference(self, gate, name):
        context = getattr(self._gate_context, 'gate', None)
        target = self.base / gate['reference']
        if gate_candidate(target):
            raise RuntimeError(f'gate {name}: reference uses a reserved candidate path')
        if context is not None and target.resolve() in context['references']:
            context['ticket'].revoke('pending_reference')
            raise closed_loop.DispatchRejected(f'gate {name}: reference acquisition has not committed')
        return target if reference_approved(self.base, gate, self.manifest_path, name) else None

    def _stage_gate_file(self, gate, target, contents):
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=GATE_CANDIDATE_PREFIX, delete=False) as stream:
            temporary = Path(stream.name)
            gate['temporary'].append(temporary)
            stream.write(contents)
        backup = None
        if target.exists():
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f'{GATE_CANDIDATE_PREFIX}backup-',
                                             delete=False) as stream:
                backup = Path(stream.name)
                gate['temporary'].append(backup)
                stream.write(target.read_bytes())
            mode = target.stat().st_mode & 0o777
            os.chmod(temporary, mode)
            os.chmod(backup, mode)
        gate['files'].append((temporary, target, backup))

    def _cancel_acquisition(self, gate):
        checkpoint = gate.pop('acquisition_checkpoint', None)
        if checkpoint is None:
            return
        del gate['files'][checkpoint['files']:]
        del gate['intents'][checkpoint['intents']:]
        del gate['receipts'][checkpoint['receipts']:]
        gate['gate_updates'] = checkpoint['gate_updates']
        gate['references'] = checkpoint['references']
        name, previous = checkpoint['name'], checkpoint['previous']
        if previous is None:
            gate['plan']['gates'].pop(name, None)
        else:
            gate['plan']['gates'][name] = previous

    def _discard_evidence(self, candidates):
        for gate in candidates:
            for path in gate['temporary']:
                path.unlink(missing_ok=True)
        if candidates:
            record = {'late_candidate_discarded': [gate['name'] for gate in candidates], 'time': time.time()}
            with (self.out / 'actions.jsonl').open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(record) + '\n')

    @staticmethod
    def _evidence_paths(value, paths):
        if isinstance(value, str):
            return paths.get(value, value)
        if isinstance(value, list):
            return [Runner._evidence_paths(item, paths) for item in value]
        if isinstance(value, dict):
            return {key: Runner._evidence_paths(item, paths) for key, item in value.items()}
        return value

    def _commit_evidence(self, ticket):
        candidates = ticket.candidates
        deadline = min(gate['deadline'] for gate in candidates)
        if ticket.deadline is not None:
            deadline = min(deadline, ticket.deadline)
        if not self._gate_lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
            ticket.revoke('lock_timeout')
            ticket.discard_later()
            raise GateEvidenceTimeout(
                f'gate {candidates[-1]["name"]} on {candidates[-1]["on"]} did not pass within '
                f'{candidates[-1]["cap"]} s: gate evidence was still being written by an earlier check')
        replaced, appended, intents = [], [], {}
        preserve = False
        journal_error = None
        before = None
        try:
            try:
                self.check_stop()
            except StopRun:
                ticket.revoke('cancel')
                ticket.discard()
                raise
            if (time.monotonic() >= deadline and any(gate['passed'] or gate['receipts'] for gate in candidates)):
                ticket.revoke('timeout')
                ticket.discard()
                raise closed_loop.DispatchRejected('gate evidence deadline passed before commit')
            if self._gate_owner is not ticket or not ticket.commit():
                ticket.revoke()
                return False
            updates = {name for gate in candidates for name in gate['gate_updates']}
            before = {
                'gates': {name: copy.deepcopy(self.plan['gates'].get(name)) for name in updates},
                'acquired': list(getattr(self, 'acquired', [])),
                'captures': None if self.captures is None else list(self.captures),
                'state_marks': dict(getattr(self, 'state_marks', {})),
                'state_pending': dict(getattr(self, 'state_pending', {})),
                'gate_saw_evidence': list(self.gate_saw_evidence),
                'scales_used': list(self.scales_used),
                'screen_reached': self.screen_reached,
                'scale': getattr(self, 'last_image_scale', None),
                'hook': getattr(self, 'last_hook_evidence', None),
                'evidence': getattr(self, '_gate_evidence', None),
                'baseline': self._gate_baseline,
                'latest': self._gate_latest,
                'frame_sources': dict(self._frame_sources),
                'refused': list(self.row_stills_refused),
                'errors': list(getattr(self, 'row_still_errors', [])),
                'slots': [(gate['result_slot'], gate['result_slot']['value'])
                          for gate in candidates if 'result_slot' in gate],
            }
            for gate in candidates:
                for temporary, intent, existed in gate['intents']:
                    intents.setdefault(intent, (temporary, existed))
            for intent, (temporary, existed) in intents.items():
                if not existed:
                    temporary.replace(intent)
            files = [item for gate in candidates for item in gate['files']]
            manifest_files = [item for item in files if item[1] == self.manifest_path]
            files = [item for item in files if item[1] != self.manifest_path]
            for gate in candidates:
                for temporary, final in gate['pictures']:
                    if str(temporary) not in gate['retired'] and temporary.exists():
                        temporary.replace(final)
                        replaced.append((final, None))
                for temporary, final, record, run in gate['stills']:
                    try:
                        self.stills.append(record)
                    except Exception as error:
                        journal_error = (temporary, final, record, error)
                        raise
                    appended.append((record, run))
            for temporary, target, backup in files:
                temporary.replace(target)
                replaced.append((target, backup))
            for gate in candidates:
                for line in gate['logs']:
                    with (self.out / 'actions.jsonl').open('a', encoding='utf-8') as stream:
                        stream.write(line)
            if manifest_files:
                temporary, target, backup = manifest_files[-1]
                temporary.replace(target)
                replaced.append((target, backup))
            for intent in intents:
                intent.unlink()
            for gate in candidates:
                self._frame_sources.update(gate['frame_sources'])
                self.stills.runs = gate['runs']
                for path in gate['new_records']:
                    record = gate['still_records'][path]
                    self.still_records[record['path']] = record
                self.row_stills_refused.extend(gate['refused'])
                self.__dict__.setdefault('row_still_errors', []).extend(gate['errors'])
                if self.captures is not None:
                    self.captures.extend(gate['captures'])
                if gate['receipts']:
                    self.acquired.extend(gate['receipts'])
                for name, entry in gate['gate_updates'].items():
                    self.plan['gates'].setdefault(name, {}).update(entry)
                for key, pending_key in gate['state_consumes']:
                    self.state_marks.pop(key, None)
                    self.state_pending.pop(pending_key, None)
                self._gate_baseline, self._gate_latest = gate['baseline'], gate['latest']
                if gate.get('scale') is not None:
                    self.last_image_scale = gate['scale']
                    self.scales_used.append(gate['scale'])
                if gate.get('hook_evidence_set'):
                    self.last_hook_evidence = gate['hook_evidence']
                if gate.get('passed'):
                    if gate['role'] == 'screen':
                        self.screen_reached = True
                    self._gate_evidence = gate['evidence']
                    self.gate_saw_evidence.append(gate['evidence'])
                if gate['outcome'] is not None:
                    slot, outcome = gate['outcome']
                    outcome['screen_reached'] = self.screen_reached
                    slot['value'] = outcome
            return True
        except BaseException:
            try:
                for intent in intents:
                    if not intent.exists():
                        intent.touch(exist_ok=False)
                kept = {Path(record['path']) for record, _ in appended}
                if journal_error is not None:
                    temporary, final, _, _ = journal_error
                    if not final.exists() and temporary.exists():
                        temporary.replace(final)
                    kept.add(final)
                for target, backup in reversed(replaced):
                    if target in kept:
                        continue
                    if backup is None:
                        target.unlink(missing_ok=True)
                    else:
                        backup.replace(target)
                for record, run in appended:
                    self.still_records[record['path']] = record
                    self.stills.runs[record['on']] = run
                failed_item = None
                if journal_error is not None:
                    _, final, record, error = journal_error
                    reason = f'freshness check failed: {error!r}'[:200]
                    self.still_records[str(final)] = {
                        'file': final.name, 'path': str(final), 'on': record['on'], 'status': 'error', 'reason': reason,
                    }
                    failed_item = {'file': final.name, 'reason': reason}
                if before is not None:
                    for name, entry in before['gates'].items():
                        if entry is None:
                            self.plan['gates'].pop(name, None)
                        else:
                            current = self.plan['gates'].setdefault(name, {})
                            current.clear()
                            current.update(entry)
                    if hasattr(self, 'acquired'):
                        self.acquired[:] = before['acquired']
                    if self.captures is not None:
                        self.captures[:] = before['captures']
                    if hasattr(self, 'state_marks'):
                        self.state_marks.clear()
                        self.state_marks.update(before['state_marks'])
                    if hasattr(self, 'state_pending'):
                        self.state_pending.clear()
                        self.state_pending.update(before['state_pending'])
                    self.gate_saw_evidence[:] = before['gate_saw_evidence']
                    self.scales_used[:] = before['scales_used']
                    self.screen_reached = before['screen_reached']
                    self.last_image_scale = before['scale']
                    self.last_hook_evidence = before['hook']
                    self._gate_evidence = before['evidence']
                    self._gate_baseline = before['baseline']
                    self._gate_latest = before['latest']
                    self._frame_sources.clear()
                    self._frame_sources.update(before['frame_sources'])
                    self.row_stills_refused[:] = before['refused']
                    self.__dict__.setdefault('row_still_errors', [])[:] = before['errors']
                    for slot, outcome in before['slots']:
                        slot['value'] = outcome
                if failed_item is not None:
                    self.__dict__.setdefault('row_still_errors', []).append(failed_item)
                for intent, (_, existed) in intents.items():
                    if not existed:
                        intent.unlink(missing_ok=True)
            except BaseException as error:
                preserve = True
                state = ('the reference remains unapproved' if all(intent.exists() for intent in intents)
                         else 'the approval state is indeterminate')
                raise RuntimeError(f'gate {candidates[-1]["name"]}: acquisition rollback failed; {state}') from error
            if journal_error is not None:
                raise RuntimeError(f'still not usable as evidence: {reason}') from journal_error[3]
            raise
        finally:
            if self._gate_owner is ticket:
                self._gate_owner = None
                self._arm_frames = False
            self._gate_lock.release()
            if not preserve:
                for gate in candidates:
                    for path in gate['temporary']:
                        try:
                            path.unlink(missing_ok=True)
                        except OSError as error:
                            try:
                                print(f'gate {gate["name"]}: could not remove candidate {path.name}: {error}',
                                      file=sys.stderr)
                            except Exception:
                                pass

    def shot(self, on, name):
        gate = getattr(self._gate_context, 'gate', None)
        if gate is not None:
            return self._candidate_shot(on, name, gate)
        # "screenshot_target" in instances.json overrides the window lookup: the Ally needs "screen" (a per-window
        # grab is black under Vulkan there). Image gates are per host resolution; log gates are portable.
        previous_logs = getattr(self._gate_context, 'deferred_logs', None)
        previous_shot = getattr(self._gate_context, 'plain_screenshot', None)
        self._gate_context.deferred_logs = []
        self._gate_context.plain_screenshot = on
        try:
            if not self._gate_valid():
                raise closed_loop.DispatchRejected('screenshot requalification was abandoned')
            target = self.instances[on].get('screenshot_target')
            if not target:
                tree = self.call(on, 'ui.tree', {'brief': True, 'visible_only': True}) or []
                target = next((n['id'] for n in tree if n.get('class') == 'GRenderWindow'), 'all')
            path = self.row_dir / f'{on}-{time.strftime("%H%M%S", time.gmtime())}Z-{time.time_ns() % 10**6:06d}-{name}.png'
            reply = self.call(on, 'ui.screenshot', {'target': target, 'path': str(path)})
        finally:
            pending = self._gate_context.deferred_logs
            self._gate_context.deferred_logs = previous_logs
            try:
                for record in pending:
                    self.log(record)
            finally:
                self._gate_context.plain_screenshot = previous_shot
        try:
            with self._gate_publication():
                if not self._gate_valid():
                    raise closed_loop.DispatchRejected('screenshot requalification was abandoned')
                self.__dict__.setdefault('row_still_errors', [])
                source = self._frame_sources.get(on)
                if source is None:
                    source = still_fresh.FrameSource(self.instances[on].get('bridge_log'))
                self._frame_sources[on] = source
            frame = source.read()
            if not self._gate_valid():
                raise closed_loop.DispatchRejected('screenshot requalification was abandoned')
            item = None

            def commit(record, run):
                nonlocal item
                # Hold the publication lock only for the ownership check and local append, never for I/O to Eden.
                with self._gate_publication():
                    if not self._gate_valid():
                        raise closed_loop.DispatchRejected('screenshot requalification was abandoned')
                    self.stills.append(record)
                    self._frame_sources[on] = source
                    self.stills.runs[on] = run
                    self.still_records[str(path)] = record
                    if still_fresh.refused(record):
                        item = {'file': record['file'], 'reason': record['reason']}
                        self.row_stills_refused.append(item)

            record = self.stills.record(on, path, reply, frame, commit=commit)
            if item is not None:
                self.log({'still_refused': item})
        except GateEvidenceTimeout:
            raise
        except Exception as error:  # noqa: BLE001 - freshness must not break a screenshot
            if not self._gate_valid():
                raise
            reason = f'freshness check failed: {error!r}'[:200]
            with self._gate_publication():
                if not self._gate_valid():
                    raise
                self.still_records[str(path)] = {
                    'file': path.name, 'path': str(path), 'on': on, 'status': 'error', 'reason': reason,
                }
                item = {'file': path.name, 'reason': reason}
                self.row_still_errors.append(item)
            self.log({'still_error': item})
        if self.captures is not None:
            utc = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            try:
                status = self.call(on, 'status', {})
                status = ({key: value for key, value in status.items()
                           if isinstance(value, (str, int, float, bool, type(None)))}
                          if isinstance(status, dict) else None)
            except Exception:  # noqa: BLE001 - a missing status does not invalidate a screenshot
                if not self._gate_valid():
                    raise
                status = None
            capture = self._capture_record(name, path, path, utc, status)
            with self._gate_publication():
                if not self._gate_valid():
                    raise closed_loop.DispatchRejected('screenshot requalification was abandoned')
                self.captures.append(capture)
        return path

    # --- steps ---------------------------------------------------------------------------------------------------
    def wait_macro(self, on, cap):
        until = time.monotonic() + cap
        while time.monotonic() < until:
            status = self.call(on, 'macro.status') or {}
            if status.get('error'):
                raise RuntimeError(f'macro error on {on}: {status}')
            if status.get('state') == 'finished':
                self.call(on, 'input.reset')
                return
            time.sleep(.2)
        raise RuntimeError(f'macro on {on} not finished within {cap} s')

    def send_lease(self, on, method, params, lease_ms):
        """One held input whose lease is inside Eden's 1..10000 ms range. A value outside it is a runner bug."""
        lease_ms = int(lease_ms)
        if lease_ms < LEASE_MIN_MS or lease_ms > LEASE_MAX_MS:
            raise RuntimeError(f'{method} lease_ms {lease_ms} is outside {LEASE_MIN_MS}..{LEASE_MAX_MS}')
        body = dict(params)
        body['lease_ms'] = lease_ms
        self.call(on, method, body)

    def issue_hold(self, on, method, params, lease_ms, renew):
        """Send the first lease. A request past 10000 ms is split: the rest is renewed from hold()."""
        parts = lease_parts(lease_ms)
        self.send_lease(on, method, params, parts[0])
        if len(parts) > 1:
            renew.append((method, params))

    def hold(self, on, frames, ms, renew=None):
        """Wait for `frames` game frames of the recording (macro.status frame) if given, else for `ms` wall time.

        `renew` is held inputs to send again before the current lease expires. Eden replaces the previous expiry
        when the same input is pressed again (CLIControl.md), so this is how a hold outlasts 10000 ms."""
        renew = list(renew or [])
        if not frames and not renew:
            time.sleep(ms / 1000)
            return
        start = (self.call(on, 'macro.status') or {}).get('frame', 0) if frames else None
        deadline = None if frames else time.monotonic() + ms / 1000
        frame_deadline = time.monotonic() + max(5.0, frames / 10) if frames else None
        period = (LEASE_MAX_MS - LEASE_RENEW_MARGIN_MS) / 1000
        next_renew = time.monotonic() + period if renew else None
        while True:
            now = time.monotonic()
            if frames:
                if (self.call(on, 'macro.status') or {}).get('frame', 0) - start >= frames:
                    return
                if now > frame_deadline:
                    raise RuntimeError(
                        f'recording on {on} did not advance {frames} frames in time (game paused or stalled?)')
            elif now >= deadline:
                return
            if next_renew is not None and now >= next_renew:
                for method, params in renew:
                    self.send_lease(on, method, params, LEASE_MAX_MS)
                next_renew = time.monotonic() + period
            slice_s = 0.01 if frames else 0.05
            if next_renew is not None:
                slice_s = min(slice_s, max(0.0, next_renew - time.monotonic()))
            if deadline is not None:
                slice_s = min(slice_s, max(0.0, deadline - time.monotonic()))
            if slice_s > 0:
                time.sleep(slice_s)

    def drop_recording(self, on, path):
        """A failed recording leaves no macro file and no sha256. Eden may still have saved one on macro.stop."""
        for method in ('input.reset', 'macro.stop'):
            try:
                self.call(on, method)
            except Exception:
                pass
        path.unlink(missing_ok=True)

    def recipe_action(self, on, action):
        # "frames": hold for that many game frames (macro.status frame), not wall time: the game's speed
        # varies, so a 400 ms hold recorded 11 frames once and 35 another time (lr-03, 2026-11-03).
        # A frame hold's wall time can pass 10 s, so those inputs are renewed until the frame count arrives.
        frames = action.get('frames')
        renew = []
        if 'buttons' in action:
            hold_ms = action.get('hold', 150)
            lease = LEASE_MAX_MS if frames else hold_ms + 500
            buttons = [b for b in action['buttons'].split(',') if b]
            if 'with_stick' in action:  # stick held through the press, e.g. Down+B
                x, y = action['with_stick']
                params = {'stick': 'left', 'x': x, 'y': y}
                # The extra 200 ms used to be one lease of `lease + 200`. At the 10000 ms frame lease that is
                # 10200, which Eden rejects. Cap the first lease and renew when the hold outlasts it.
                self.issue_hold(on, 'input.stick', params, lease + 200, renew)
                if frames and ('input.stick', params) not in renew:
                    renew.append(('input.stick', params))
                time.sleep(action.get('stick_lead_ms', 50) / 1000)
            for button in buttons:
                params = {'button': button, 'state': 'press'}
                self.issue_hold(on, 'input.button', params, lease, renew)
                if frames and ('input.button', params) not in renew:
                    renew.append(('input.button', params))
            self.hold(on, frames, hold_ms, renew)
            for button in buttons:
                self.call(on, 'input.button', {'button': button, 'state': 'release'})
            if 'with_stick' in action:
                self.send_lease(on, 'input.stick', {'stick': 'left', 'x': 0, 'y': 0}, 100)
        elif 'stick' in action:
            x, y = action['stick'][:2]
            ms = action['stick'][2] if len(action['stick']) > 2 else 250
            lease = LEASE_MAX_MS if frames else ms
            params = {'stick': 'left', 'x': x, 'y': y}
            self.issue_hold(on, 'input.stick', params, lease, renew)
            if frames and ('input.stick', params) not in renew:
                renew.append(('input.stick', params))
            self.hold(on, frames, ms, renew)
            self.send_lease(on, 'input.stick', {'stick': 'left', 'x': 0, 'y': 0}, 100)
        self.hold(on, action.get('gap_frames'), action.get('gap', .6) * 1000)

    def record(self, on, name, seg):
        path = self.base / seg['file']
        path.parent.mkdir(parents=True, exist_ok=True)
        self.call(on, 'macro.record', {'name': name, 'path': str(path), 'player': seg.get('player', 0),
                                       'countdown_ms': 0})
        try:
            for action in seg['recipe']:
                self.recipe_action(on, action)
            self.call(on, 'input.reset')
            time.sleep(.12)  # one neutral frame before the recording closes
            self.call(on, 'macro.stop')
        except Exception:
            self.drop_recording(on, path)
            raise
        if not path.is_file():
            raise RuntimeError(f'Eden saved no recording for {name}')
        seg['sha256'] = digest(path)
        seg['recorded'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        self.manifest_path.write_text(json.dumps(self.plan, indent=2) + '\n')
        self.log({'recorded': name, 'path': str(path), 'sha256': seg['sha256']})

    def dispatch_macro(self, on, path, *, name, requalify):
        def on_event(event):
            event = {**event, 'block': 'runner'}
            if not hasattr(self, 'row_macro_waits'):
                self.row_macro_waits = []
            self.row_macro_waits.append(event)
            try:
                self.log({'macro_idle_wait': event})
            except Exception:
                pass
            try:
                with (self.row_dir / 'stall-events.jsonl').open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps(event) + '\n')
            except Exception:
                pass

        return macro_gate.dispatch(lambda method, params=None: self.call(on, method, params), path,
                                   name=name, requalify=requalify, on_event=on_event, check=self.check_stop,
                                   is_stop=lambda error: isinstance(error, StopRun))

    def play_names(self):
        """The segment names the packet gate checked for `ctx.play` in this plan's hooks (G8): written at a call
        the plan reaches, resolved by the gate, or declared with `among=`. A hook plays no other name."""
        if self._play_names is None:
            self._play_names = set(packet_gate.play_names(self.plan, self.base))
        return self._play_names

    def play(self, on, name):
        seg = self.plan['segments'][name]
        if seg.get('start_gate'):
            self.gate(on, seg['start_gate'])  # the segment's start screen, checked before any input
        path = self.base / seg['file']
        if not path.is_file():
            if not seg.get('recipe'):
                raise RuntimeError(f'segment {name} is missing and has no recipe to record')
            self.record(on, name, seg)  # the recording itself reaches the segment's end screen
            return
        if not seg.get('sha256'):
            raise RuntimeError(
                f'segment {name} has no sha256; refusing to play an unhashed recording ({path.name})')
        if digest(path) != seg['sha256']:
            raise RuntimeError(f'segment {name} changed since the dry run')
        def requalify(remaining):
            self.check_gate(on, seg['start_gate'], cap=remaining)
            return True

        witness = requalify if seg.get('start_gate') else macro_gate.BLIND
        if self.dispatch_macro(on, path, name=name, requalify=witness):
            self.wait_macro(on, seg.get('cap', 60))

    def source(self, on, key):
        """An instance file by key. "diag" and "diag_log" name the same file, so library gates work with any
        instances.json (eden-lifecycle writes console_log, control_log, diag_log, detector_log, settings)."""
        inst = self.instances[on]
        for name in (key, key + '_log', key[:-4] if key.endswith('_log') else None):
            if name and name in inst:
                return published_path(Path(inst[name]))
        return published_path(Path(key))

    def trace_source(self, on):
        inst = self.instances[on]
        path = inst.get('trace_jsonl') or inst.get('trace')
        if isinstance(path, (str, Path)) and path:
            return published_path(Path(path))
        if path:
            raise RuntimeError(f'instance {on} is tracing but has no trace_jsonl file path')
        raise RuntimeError(f'instance {on}: run is not tracing (no trace_jsonl)')

    def last_match(self, on, gate):
        """Last match of the gate's pattern in lines written during this row (or the whole file), or None."""
        source = self.source(on, gate['source'])
        if not source.is_file():
            return None
        offset, inode = (0, None) if gate.get('whole_file') else self.row_offsets.get(str(source), (0, None))
        stat = source.stat()
        if stat.st_ino != inode and inode is not None or stat.st_size < offset:
            # The file was rotated (new inode) or truncated since the row started: everything in it now was
            # written during this row (lr-04's practice-diagnostics.log rotated mid-row, 2026-11-03).
            offset = 0
        with source.open('rb') as f:
            f.seek(offset)
            text = f.read().decode('utf-8', 'replace')
        matches = list(re.finditer(gate['pattern'], text))
        return matches[-1] if matches else None

    @staticmethod
    def same_aspect(size_a, size_b):
        """True when two sizes are the same shape, with about a pixel of slack. A crop is not the frame's shape."""
        aw, ah = size_a
        bw, bh = size_b
        if min(aw, ah, bw, bh) < 1:
            return False
        return abs(aw * bh - bw * ah) <= max(ah, bh)

    @staticmethod
    def _mean_diff(left, right):
        """Mean absolute difference per colour byte. Infinity when the two images are not the same size."""
        first, second = left.tobytes(), right.tobytes()
        if len(first) != len(second) or not first:
            return float('inf')
        return sum(abs(x - y) for x, y in zip(first, second)) / len(first)

    @staticmethod
    def compare_region(path_a, path_b, roi, b_is_roi=False, scale=None, reference_frame=None, tolerance=None):
        """Mean difference of the ROI, and a note when the live frame was scaled to the reference.

        scale "fit" resizes the frame to the reference size when the aspect matches. The ROI is in reference
        coordinates, applied after that. A reference that is already the ROI (b_is_roi) does not carry the frame
        size: reference_frame is the size those coordinates were captured at, and the live frame is resized to
        that before the crop. When that compare is still over tolerance, both crops are compared again at half
        their size. A 0.5x render shown in a full-size, blurrier frame matches there; a different screen does not.
        Returns (difference, note or None)."""
        from PIL import Image
        with Image.open(path_a) as im_a, Image.open(path_b) as im_b:
            frame = im_a.convert('RGB')
            reference = im_b.convert('RGB')
            note = None
            live = [frame.size[0], frame.size[1]]
            if scale == 'fit' and b_is_roi and reference_frame:
                if not (isinstance(reference_frame, (list, tuple)) and len(reference_frame) == 2
                        and all(type(n) is int and n > 0 for n in reference_frame)):
                    raise RuntimeError(f'frame {reference_frame!r} is not [width, height]')
                target = (reference_frame[0], reference_frame[1])
                if frame.size != target and Runner.same_aspect(frame.size, target):
                    note = {'scale': 'fit', 'frame': live, 'reference': [target[0], target[1]]}
                    frame = frame.resize(target, Image.Resampling.BOX)
                region = frame.crop(tuple(roi))
                other = reference
            else:
                if (scale == 'fit' and not b_is_roi and frame.size != reference.size
                        and Runner.same_aspect(frame.size, reference.size)):
                    note = {'scale': 'fit', 'frame': live, 'reference': [reference.size[0], reference.size[1]]}
                    frame = frame.resize(reference.size, Image.Resampling.BOX)
                region = frame.crop(tuple(roi))
                other = reference if b_is_roi else reference.crop(tuple(roi))
            if region.size != other.size:
                return float('inf'), note
            diff = Runner._mean_diff(region, other)
            small = (max(1, region.size[0] // 2), max(1, region.size[1] // 2))
            # Half the ROI is the 0.5x content. Bilinear, not BOX: a linear upsample of that content
            # stays just over tolerance 8 under a box filter and matches under this one.
            if (scale == 'fit' and b_is_roi and reference_frame and tolerance is not None
                    and diff > tolerance and small != region.size):
                coarse = Runner._mean_diff(region.resize(small, Image.Resampling.BILINEAR),
                                            other.resize(small, Image.Resampling.BILINEAR))
                if coarse <= tolerance:
                    if note is None:
                        note = {'scale': 'fit', 'frame': live, 'reference': [reference_frame[0], reference_frame[1]]}
                    note['compared'] = [small[0], small[1]]
                    diff = coarse
            return diff, note

    @staticmethod
    def roi_diff(path_a, path_b, roi, b_is_roi=False):
        """Mean absolute difference per colour byte of the region in both images. With b_is_roi, image b already
        is just that region (library references keep only the compared region)."""
        return Runner.compare_region(path_a, path_b, roi, b_is_roi)[0]

    def image_scale(self, gate):
        """"fit" on the gate, or on the plan when the gate doesn't say. Anything else is off, except a typo."""
        value = gate['scale'] if 'scale' in gate else self.plan.get('scale')
        if value in (None, False, 'off'):
            return None
        if value == 'fit':
            return 'fit'
        raise RuntimeError(f'scale {value!r} is not "fit" or "off"')

    def gate(self, on, name):
        """Check a gate. With "recover": "<segment>" a failed gate plays that segment and checks again, at most
        "recover_times" (default 1) times: for known detours such as the attract-mode intro or a stray pop-up."""
        gate = self.plan['gates'][name]
        for attempt in range(gate.get('recover_times', 1) + 1 if gate.get('recover') else 1):
            try:
                return self.check_gate(on, name)
            except StopRun:
                raise
            except closed_loop.DispatchRejected:
                raise
            except RuntimeError as error:
                if not gate.get('recover') or attempt == gate.get('recover_times', 1):
                    raise
                self.log({'gate': name, 'on': on, 'recover': gate['recover'], 'after': repr(error)[:200]})
                seg = self.plan['segments'][gate['recover']]
                path = self.base / seg['file']
                if not seg.get('sha256'):
                    raise RuntimeError(f'segment {gate["recover"]} has no sha256; refusing to play an unhashed '
                                       f'recording ({path.name})')
                if digest(path) != seg['sha256']:
                    raise RuntimeError(f'segment {gate["recover"]} changed since the dry run')

                start_gate = seg.get('start_gate')
                if start_gate:
                    try:
                        self.gate(on, start_gate)
                    except Exception as error:
                        if isinstance(error, StopRun) or macro_gate.stop(error, self.check_stop):
                            raise
                        raise closed_loop.DispatchRejected(
                            f'recovery segment {gate["recover"]} not sent: start gate {start_gate} failed: '
                            f'{error}') from error

                def still_needed(remaining):
                    started = time.monotonic()
                    try:
                        self.check_gate(on, name, cap=remaining)
                    except closed_loop.DispatchRejected:
                        raise
                    except RuntimeError as error:
                        if macro_gate.stop(error, self.check_stop):
                            raise
                    else:
                        return False
                    start_gate = seg.get('start_gate')
                    left = remaining - (time.monotonic() - started)
                    if start_gate and left > 0:
                        try:
                            self.check_gate(on, start_gate, cap=left)
                        except Exception as error:
                            if isinstance(error, StopRun) or macro_gate.stop(error, self.check_stop):
                                raise
                            raise closed_loop.DispatchRejected(
                                f'recovery segment {gate["recover"]} not sent: start gate {start_gate} failed: '
                                f'{error}') from error
                    return True

                if self.dispatch_macro(on, path, name=gate['recover'], requalify=still_needed):
                    self.wait_macro(on, seg.get('cap', 60))

    def _candidate_context(self, on, name, gate, cap, deadline, token):
        preceding = token.candidates[-1] if token.candidates else None
        return {
            'name': name, 'on': on, 'cap': cap, 'deadline': deadline, 'logs': [], 'temporary': [],
            'paths': {}, 'pictures': [], 'retired': set(), 'stills': [], 'files': [], 'captures': [],
            'receipts': [], 'refused': [],
            'errors': [], 'new_records': [], 'gate_updates': {}, 'state_consumes': [], 'intents': [],
            'still_records': dict(preceding['still_records'] if preceding else self.still_records),
            'runs': copy.deepcopy(preceding['runs'] if preceding else self.stills.runs),
            'frame_sources': dict(preceding['frame_sources'] if preceding else self._frame_sources),
            'plan': copy.deepcopy(preceding['plan'] if preceding else self.plan),
            'ticket': token, 'references': set(preceding['references'] if preceding else ()),
            'baseline': None, 'latest': None, 'outcome': None, 'evidence': True, 'passed': False,
            'role': harness.assertion_role(gate),
        }

    def check_gate(self, on, name, *, cap=None):
        started = time.monotonic()
        current = macro_gate.current_ticket()
        preceding = current.candidates[-1] if current is not None and current.candidates else None
        original = (preceding['plan']['gates'][name] if preceding else self.plan['gates'][name])
        cap = original['cap'] if cap is None else min(original['cap'], cap)
        deadline = started + cap
        previous_gate = getattr(self._gate_context, 'gate', None)
        if previous_gate is not None:
            deadline = min(deadline, previous_gate['deadline'])
        gate = {**original, 'cap': cap}
        token = macro_gate.current_ticket()
        direct = token is None
        if direct:
            token = macro_gate.Ticket(deadline)
        context = {'name': name, 'on': on, 'cap': cap, 'deadline': deadline, 'logs': [], 'outcome': None,
                   'role': harness.assertion_role(gate)}
        previous = getattr(self._gate_context, 'token', None)
        if macro_gate.abandoned() or (previous is not None and self._gate_owner is not previous):
            raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
        result_slot = {
            'sequence': next(self._gate_sequence), 'value': None, 'ticket': token,
            'timeout': {'gate': name, 'on': on, 'role': context['role'], 'timed_out': True,
                        'reason': (f'gate {name} on {on} did not pass within {cap} s: '
                                   'gate evidence was still being written by an earlier check'),
                        'screen_unchanged': None, 'missing_evidence': False, 'screen_reached': self.screen_reached},
        }
        self._gate_results.append(result_slot)
        context['result_slot'] = result_slot
        self._gate_context.gate = context
        registered = False
        missing = False
        try:
            with self._gate_publication():
                if not self._gate_valid():
                    raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                owner = self._gate_owner
                if owner is not None and owner is not token:
                    owner.revoke('superseded')
                context.update(self._candidate_context(on, name, gate, cap, deadline, token))
                if not token.attach(self, context):
                    raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                self._gate_owner = token
                self._gate_context.token = token
                self._arm_frames = True
                registered = True
            missing = harness.gate_inputs_missing(self, on, gate)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise GateEvidenceTimeout(
                    f'gate {name} on {on} did not pass within {cap} s: '
                    'gate evidence was still being written by an earlier check')
            result = self.check_gate_spec(on, {**gate, 'cap': remaining}, name)
            if not self._gate_valid():
                raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
            context['passed'] = True
            self._gate_result(result_slot, {'gate': name, 'passed': True, 'role': context['role'],
                                            'screen_reached': self.screen_reached})
            return context['paths'].get(result, result) if isinstance(result, str) else result
        except StopRun:
            token.revoke('cancel')
            raise
        except GateEvidenceTimeout as error:
            self._gate_result(result_slot, {'gate': name, 'on': on, 'role': harness.assertion_role(gate),
                                            'timed_out': True, 'reason': str(error), 'screen_unchanged': None,
                                            'missing_evidence': missing, 'screen_reached': self.screen_reached})
            token.revoke('lock_timeout')
            raise
        except RuntimeError as error:
            if macro_gate.abandoned() or (registered and self._gate_owner is not token):
                raise
            timed_out = ('did not pass within' in str(error) or 'never settled' in str(error)
                         or time.monotonic() >= deadline)
            if timed_out:
                outcome = harness.timeout_facts(self, on, name, gate, missing,
                                                gate.get('tolerance', DEFAULT_TOLERANCE))
                outcome['reason'] = str(error)
            else:
                outcome = {'gate': name, 'on': on, 'role': harness.assertion_role(gate), 'timed_out': False,
                           'screen_unchanged': None, 'missing_evidence': missing, 'screen_reached': self.screen_reached}
            self._gate_result(result_slot, outcome)
            raise
        finally:
            if not context.get('passed'):
                self._cancel_acquisition(context)
            self._gate_context.token = previous
            self._gate_context.gate = previous_gate
            if direct and registered:
                if token.is_revoked():
                    token.discard()
                    if sys.exc_info()[0] is None:
                        raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                elif not token.finish():
                    token.revoke()
                    token.discard()
                    raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')

    def check_gate_spec(self, on, gate, name):
        kind, until = gate['kind'], time.monotonic() + gate['cap']
        last_refused = None
        failure_saved = False

        def can_capture_failure():
            context = getattr(self._gate_context, 'gate', None)
            return context is None or time.monotonic() < context['deadline']

        def pause(delay):
            nonlocal failure_saved
            if not failure_saved and time.monotonic() + delay >= until and can_capture_failure():
                if kind in ('change', 'image'):
                    self.shot(on, 'GATE-FAILED-' + name)
                else:
                    self.failure_evidence(on, name)
                failure_saved = True
            time.sleep(max(0, min(delay, until - time.monotonic())))

        if kind == 'text':
            source = self.trace_source(on)
            pattern = re.compile(gate['pattern'])
            whole_file = gate.get('whole_file', False)
            row_start, row_inode = (0, None) if whole_file else self.row_offsets.get(str(source), (0, None))
            offset, identity, record = 0, None, None
            history, keys = [], set()
            while time.monotonic() < until:
                self.check_stop()
                try:
                    stat = source.stat()
                except FileNotFoundError:
                    offset, identity, record, row_start, row_inode = 0, None, None, 0, None
                    history, keys = [], set()
                else:
                    current_identity = (stat.st_dev, stat.st_ino)
                    if row_inode is not None and (row_inode != stat.st_ino or stat.st_size < row_start):
                        row_start, row_inode = 0, None
                    if identity is not None and (identity != current_identity or stat.st_size < offset):
                        offset, record, row_start = 0, None, 0
                        history, keys = [], set()
                    identity = current_identity
                    found, offset = trace_text.scan(source, gate['pane'], since=offset,
                                                    name_at=gate.get('name_at', trace_text.NAME_AT),
                                                    point_id=gate.get('point_id'), keys=keys)
                    for latest in found:
                        history.append(latest)
                        if isinstance(latest['pane'], str):
                            keys.add(latest['pane'])
                        if whole_file or latest['at'] >= row_start:
                            record = latest
                if record and record['known'] and pattern.search(record['text']) and time.monotonic() <= until:
                    transition, previous, before_scope = trace_text.transition(history, row_start)
                    evidence = {'pane': gate['pane'], 'text': record['text'],
                                'sequence': record['sequence'], 'frame': record['frame'],
                                'pane_key': record['pane'], 'scope': 'whole_file' if whole_file else 'row',
                                'transition': transition, 'previous': previous, 'before_scope': before_scope}
                    if 'point_id' in gate:
                        evidence['point_id'] = record['point_id']
                    self.log({'gate': name, 'on': on, 'pass': True, **evidence})
                    return evidence
                pause(.1)
        elif kind == 'log':
            # Lines from this row only: the line usually appears while the segment before the gate is playing.
            # "on_all": every listed instance must match; "equal": their captured groups must be the same;
            # "expect_groups": {"2": "0"} pins captured values (group number -> text).
            sides = gate.get('on_all') or [on]
            while time.monotonic() < until:
                self.check_stop()
                found = {side: self.last_match(side, gate) for side in sides}
                if all(found.values()):
                    groups = {side: m.groups() for side, m in found.items()}
                    for side, m in found.items():
                        for number, want in gate.get('expect_groups', {}).items():
                            if m.group(int(number)) != want:
                                raise RuntimeError(f'gate {name} on {side}: group {number} is {m.group(int(number))!r}, '
                                                   f'expected {want!r}: {m.group(0)[:200]}')
                    if gate.get('equal') and len(set(groups.values())) > 1:
                        pause(.5)  # the other side may not have written its line yet
                        if time.monotonic() >= until:
                            raise RuntimeError(f'gate {name}: captured values differ across instances: {groups}')
                        continue
                    lines = {side: m.group(0)[:300] for side, m in found.items()}
                    self.log({'gate': name, 'on': sides, 'pass': True, 'lines': lines})
                    return lines
                pause(.3)
        elif kind == 'change':
            # Passes when the region differs from the row's earlier "mark" shot and, with "stable", has stopped moving.
            before = self.marks.get((on, gate['mark']))
            if before is None:
                raise RuntimeError(f'gate {name}: no mark {gate["mark"]!r} taken on {on} earlier in this row')
            baseline = self._still_record(before)
            if not still_fresh.usable(baseline):
                raise RuntimeError(f'gate {name}: baseline mark {gate["mark"]} is not valid evidence: '
                                   f'{still_fresh.unusable_reason(baseline)}')
            previous = None
            while time.monotonic() < until:
                path = self.shot(on, 'gate-' + name)
                still = self._still_record(path)
                if not still_fresh.usable(still):
                    last_refused = still_fresh.evidence_issue(still)
                    if still_fresh.refused(still):
                        self._retire_gate_picture(path)
                    pause(gate.get('interval', .5))
                    continue
                last_refused = None
                changed = self.roi_diff(path, before, gate['roi']) > gate.get('min_diff', DEFAULT_TOLERANCE)
                settled = not gate.get('stable', True) or (
                    previous is not None and self.roi_diff(path, previous, gate['roi']) <= gate.get('tolerance', 2))
                if changed and settled:
                    self.log({'gate': name, 'on': on, 'pass': True, 'shot': str(path), 'mark': str(before)})
                    return str(path)
                if previous is not None and previous != before:
                    self._retire_gate_picture(previous)
                previous = path
                pause(gate.get('interval', .5))
            if not failure_saved and can_capture_failure():
                self.shot(on, 'GATE-FAILED-' + name)
        elif kind == 'ui':
            # A frontend widget state, e.g. the room window's member count: {"match": {"class": "QLabel",
            # "text": "2 / 8"}}. Passes when at least one visible widget matches.
            while time.monotonic() < until:
                self.check_stop()
                tree = self.call(on, 'ui.tree', {}) or []
                hits = [n for n in tree if self.ui_matches(n, gate['match'])]
                if hits:
                    self.log({'gate': name, 'on': on, 'pass': True, 'widget': {k: hits[0].get(k) for k in
                                                                                 ('id', 'class', 'name', 'text')}})
                    return {k: hits[0].get(k) for k in ('id', 'class', 'name', 'text')}
                pause(.5)
        elif kind == 'status':
            # Eden's own status, e.g. a game that finished loading: {"expect": {"running": true,
            # "loading_complete": true}, "max_frame_age_ms": 1500} (the same test eden-lifecycle's up uses).
            while time.monotonic() < until:
                self.check_stop()
                status = self.call(on, 'status') or {}
                if not self._gate_valid():
                    raise RuntimeError(f'gate {name} requalification was abandoned')
                if time.monotonic() >= until:
                    break
                fresh = ('max_frame_age_ms' not in gate or
                         (isinstance(status.get('last_frame_age_ms'), (int, float))
                          and status['last_frame_age_ms'] < gate['max_frame_age_ms']))
                if fresh and not status.get('modal') and all(status.get(k) == v for k, v in gate['expect'].items()):
                    self.log({'gate': name, 'on': on, 'pass': True})
                    return {k: status.get(k) for k in gate['expect']}
                pause(.5)
        elif kind == 'state':
            return self.state_gate(on, name, gate, until)
        elif kind == 'json':
            source = self.source(on, gate['source'])
            while time.monotonic() < until:
                self.check_stop()
                try:
                    document = json.loads(source.read_text())
                    if all(dotted(document, k) == v for k, v in gate['expect'].items()):
                        if not self._gate_valid():
                            raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                        copy = self.row_dir / f'{name}-{source.name}'
                        context = getattr(self._gate_context, 'gate', None)
                        contents = (json.dumps(document, indent=2) + '\n').encode()
                        if context is None:
                            copy.write_bytes(contents)
                        else:
                            self._stage_gate_file(context, copy, contents)
                        self.log({'gate': name, 'on': on, 'pass': True, 'copy': str(copy)})
                        return str(copy)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                pause(.25)
        elif kind == 'image' and gate.get('acquire') and self._gate_reference(gate, name) is None:
            return self.acquire(on, name, gate, until)
        else:
            hook = load_hook(self.base, gate) if kind == 'hook' else None
            if kind == 'image' and self._gate_reference(gate, name) is None:
                raise RuntimeError(f'gate {name}: reference is not approved or its sha256 does not match')
            scale = None if hook is not None else self.image_scale(gate)
            while time.monotonic() < until:
                path = self.shot(on, 'gate-' + name)
                still = self._still_record(path)
                if not still_fresh.usable(still):
                    last_refused = still_fresh.evidence_issue(still)
                    if still_fresh.refused(still):
                        self._retire_gate_picture(path)
                    pause(gate.get('interval', 1))
                    continue
                last_refused = None
                note = None
                hook_evidence = None
                if hook is not None:
                    outcome = hook(str(path), gate)
                    if not self._gate_valid():
                        raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                    passed = bool(outcome)
                    # Bare True checked the row and named nothing. Any other truthy result is the evidence.
                    if passed and outcome is not True:
                        try:
                            json.dumps(outcome)
                            hook_evidence = outcome
                        except TypeError:
                            hook_evidence = repr(outcome)[:300]
                    with self._gate_publication():
                        if not self._gate_valid():
                            raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                        context = getattr(self._gate_context, 'gate', None)
                        if context is None:
                            self._gate_evidence = hook_evidence is not None
                        else:
                            context['evidence'] = hook_evidence is not None
                else:
                    reference = self._gate_reference(gate, name)
                    if reference is None:
                        raise RuntimeError(f'gate {name}: reference is not approved or its sha256 does not match')
                    diff, note = self.compare_region(
                        path, reference, gate['roi'], gate.get('reference_is_roi'), scale,
                        gate.get('frame'), gate.get('tolerance', DEFAULT_TOLERANCE))
                    if not self._gate_valid():
                        raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                    if self._gate_reference(gate, name) is None:
                        raise RuntimeError(f'gate {name}: reference is not approved or its sha256 does not match')
                    passed = diff <= gate.get('tolerance', DEFAULT_TOLERANCE)
                if passed:
                    record = {'gate': name, 'on': on, 'pass': True, 'shot': str(path)}
                    if note:
                        record.update(note)
                        with self._gate_publication():
                            if not self._gate_valid():
                                raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                            context = getattr(self._gate_context, 'gate', None)
                            scale_note = {'gate': name, **note}
                            if context is None:
                                self.last_image_scale = scale_note
                                self.scales_used.append(scale_note)
                            else:
                                context['scale'] = scale_note
                    if hook is not None:
                        record['hook_evidence'] = hook_evidence
                        with self._gate_publication():
                            if not self._gate_valid():
                                raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                            context = getattr(self._gate_context, 'gate', None)
                            if context is None:
                                self.last_hook_evidence = hook_evidence
                            else:
                                context['hook_evidence_set'] = True
                                context['hook_evidence'] = hook_evidence
                    self.log(record)
                    return str(path)
                self._retire_gate_picture(path)
                pause(gate.get('interval', 1))
            if not failure_saved and can_capture_failure():
                self.shot(on, 'GATE-FAILED-' + name)
            detail = f'; {last_refused}' if last_refused else ''
            raise RuntimeError(f'gate {name} on {on} did not pass within {gate["cap"]} s{detail}')
        # Non-image gates save what the game showed when they gave up, so a
        # failure can be told apart afterwards: wrong gate, or a real error dialog (pkg4's guest join, 2026-11-03).
        if not failure_saved and can_capture_failure():
            self.failure_evidence(on, name)
        missing_trace = f'; trace file not found: {source}' if kind == 'text' and not source.is_file() else ''
        unreadable = (f'; newest sample unreadable (sequence {record["sequence"]}: {record["why"]})'
                      if kind == 'text' and record and not record['known'] else '')
        detail = f'; {last_refused}' if last_refused else ''
        raise RuntimeError(f'gate {name} on {on} did not pass within {gate["cap"]} s{missing_trace}{unreadable}{detail}')

    def failure_evidence(self, on, name):
        """Best effort: the widget tree (with every dialog's text) and a screenshot, into the row folder."""
        if not self._gate_valid():
            return
        try:
            tree = self.clients[on].request('ui.tree', {})
            if not self._gate_valid():
                return
            target = self.row_dir / f'{on}-GATE-FAILED-{name}-tree.json'
            contents = json.dumps(tree.get('result'), indent=1).encode()
            context = getattr(self._gate_context, 'gate', None)
            if context is None:
                target.write_bytes(contents)
            else:
                self._stage_gate_file(context, target, contents)
            dialogs = [{'class': n.get('class'), 'name': n.get('name'), 'title': node_text(n, 'title'),
                        'text': node_text(n, 'text')} for n in tree.get('result') or []
                       if n.get('visible') and (n.get('class') in ('QMessageBox', 'QDialog', 'QLabel')
                                                 or 'Dialog' in str(n.get('class')))]
            self.log({'gate': name, 'on': on, 'pass': False, 'visible_dialog_widgets': dialogs[:20]})
        except Exception as error:  # noqa: BLE001 - evidence is best effort; the gate failure is the result
            self.log({'gate': name, 'on': on, 'failure_evidence_error': repr(error)})
        if not self._gate_valid():
            return
        try:
            self.shot(on, 'GATE-FAILED-' + name)
        except Exception as error:  # noqa: BLE001
            self.log({'gate': name, 'on': on, 'failure_shot_error': repr(error)})

    def acquire(self, on, name, gate, until):
        """First visit of a screen with no reference yet: wait until the region stops changing, save that shot as the
        reference, write its sha256 into rows.json, and flag the row so the runner stops for a review after it."""
        if gate_candidate(self.base / gate['reference']):
            raise RuntimeError(f'gate {name}: reference uses a reserved candidate path')
        if getattr(self._gate_context, 'gate', None) is None:
            token = macro_gate.current_ticket()
            direct = token is None
            if direct:
                token = macro_gate.Ticket(until)
            cap = max(0.0, until - time.monotonic())
            context = {'name': name, 'on': on, 'cap': cap, 'deadline': until, 'logs': [], 'outcome': None,
                       'role': harness.assertion_role(gate)}
            previous = getattr(self._gate_context, 'token', None)
            self._gate_context.gate = context
            registered = False
            completed = False
            try:
                with self._gate_publication():
                    if self._gate_owner is not None and self._gate_owner is not token:
                        self._gate_owner.revoke('superseded')
                    context.update(self._candidate_context(on, name, gate, cap, until, token))
                    if not token.attach(self, context):
                        raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                    self._gate_owner = token
                    self._gate_context.token = token
                    self._arm_frames = True
                    registered = True
                result = self.acquire(on, name, gate, until)
                if not self._gate_valid():
                    raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                completed = True
                return result
            except StopRun:
                token.revoke('cancel')
                raise
            finally:
                if not completed:
                    self._cancel_acquisition(context)
                self._gate_context.token = previous
                self._gate_context.gate = None
                if direct and registered:
                    if token.is_revoked():
                        token.discard()
                    elif not token.finish():
                        token.revoke()
                        token.discard()
                        raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
        previous, last_refused = None, None
        while time.monotonic() < until:
            path = self.shot(on, 'acquire-' + name)
            still = self._still_record(path)
            if not still_fresh.usable(still):
                last_refused = still_fresh.evidence_issue(still)
                if still_fresh.refused(still):
                    self._retire_gate_picture(path)
                time.sleep(gate.get('interval', .5))
                continue
            last_refused = None
            if previous is not None and self.roi_diff(path, previous, gate['roi']) <= gate.get('settle', 2):
                if not self._gate_valid():
                    raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
                reference = self.base / gate['reference']
                reference.parent.mkdir(parents=True, exist_ok=True)
                data, sha256 = path.read_bytes(), digest(path)
                if hashlib.sha256(data).hexdigest() != sha256:
                    raise RuntimeError(f'gate {name}: acquisition screenshot changed while reading')
                acquired = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                context = self._gate_context.gate
                plan = context['plan']
                context['acquisition_checkpoint'] = {
                    'files': len(context['files']), 'intents': len(context['intents']),
                    'receipts': len(context['receipts']), 'gate_updates': copy.deepcopy(context['gate_updates']),
                    'references': set(context['references']), 'name': name,
                    'previous': copy.deepcopy(plan['gates'].get(name)),
                }
                plan['gates'].setdefault(name, copy.deepcopy(gate)).update(sha256=sha256, acquired=acquired)
                try:
                    self._stage_gate_file(context, reference, data)
                    self._stage_gate_file(context, self.manifest_path, (json.dumps(plan, indent=2) + '\n').encode())
                    intent = acquisition_intent(reference)
                    with tempfile.NamedTemporaryFile(dir=intent.parent, prefix=f'{GATE_CANDIDATE_PREFIX}intent-',
                                                     delete=False) as stream:
                        intent_candidate = Path(stream.name)
                    context['temporary'].append(intent_candidate)
                    context['intents'].append((intent_candidate, intent, intent.exists()))
                except BaseException:
                    self._cancel_acquisition(context)
                    raise
                context['gate_updates'][name] = copy.deepcopy(plan['gates'][name])
                context['references'].add(reference.resolve())
                context['receipts'].append({'gate': name, 'reference': str(reference),
                                            'shot': context['paths'][str(path)]})
                self.log({'gate': name, 'on': on, 'acquisition_pending': str(reference), 'sha256': sha256})
                return str(reference)
            if previous is not None:
                self._retire_gate_picture(previous)
            previous = path
            time.sleep(gate.get('interval', .5))
        detail = f'; {last_refused}' if last_refused else ''
        raise RuntimeError(f'gate {name} on {on}: screen never settled within {gate["cap"]} s to acquire a reference'
                           f'{detail}')

    UI_OPS = ('trigger', 'click', 'set', 'key', 'select', 'items', 'context', 'close')

    @staticmethod
    def ui_matches(node, match):
        """match: exact "class"/"name"/"id", regex "text"/"title"/"tooltip" (& accelerators ignored), "visible"
        (default true), "enabled"."""
        for key, want in match.items():
            if key in ('class', 'name', 'id'):
                if node.get(key) != want:
                    return False
            elif key in ('text', 'title', 'tooltip'):
                if not re.search(want, node_text(node, key).replace('&', '')):
                    return False
            elif key in ('visible', 'enabled'):
                if bool(node.get(key)) != bool(want):
                    return False
        return match.get('visible', True) is False or node.get('visible', True)

    def find_ui(self, on, match, cap):
        """Poll ui.tree until exactly one widget matches (dialogs open asynchronously); returns its session id."""
        until = time.monotonic() + cap
        found = []
        while time.monotonic() < until:
            self.check_stop()
            tree = self.call(on, 'ui.tree', {}) or []
            found = [n for n in tree if self.ui_matches(n, match)]
            if len(found) == 1 or (found and 'index' in match):
                return found[match.get('index', 0)]['id']
            time.sleep(.3)
        raise RuntimeError(f'ui target {match} on {on}: {len(found)} matches after {cap} s (need exactly one)')

    def ui(self, on, step):
        """Operate Eden's Qt frontend (menus, dialogs, the multiplayer room window) through the control socket."""
        params = {k: v for k, v in step.items() if k not in ('ui', 'target', 'on', 'cap', 'job_cap')}
        target = step.get('target')
        if isinstance(target, dict):
            params['target'] = self.find_ui(on, target, step.get('cap', 10))
        elif target is not None:
            params['target'] = target  # an objectName the server resolves (must be unique) or a session id
        # A ui job may stay running while a modal it opened is up (pkg4's Host Room click, 2026-11-03): give it a
        # short look ("job_cap", default 2 s) and let the next gate judge the result.
        result = self.call(on, 'ui.' + step['ui'], params, job_cap=step.get('job_cap', 2), running_ok=True)
        self.log({'ui': step['ui'], 'on': on, 'params': params})
        return result

    def json_diff(self, on, spec):
        """Compare a JSON file now with a copy taken earlier in the row ({"copy": key, "as": before}).

        spec: {"source": "settings", "before": "before", "allowed": [dotted keys that may change],
               "must_change": [...], "must_keep": [...]}. Writes the diff into the row folder.
        """
        before_path = self.copies.get((on, spec['before']))
        if before_path is None:
            raise RuntimeError(f'json_diff: no copy {spec["before"]!r} taken on {on} earlier in this row')

        def leaves(value, prefix=''):
            if isinstance(value, dict):
                out = {}
                for k, v in value.items():
                    out.update(leaves(v, f'{prefix}.{k}' if prefix else k))
                return out
            return {prefix: value}

        old = leaves(json.loads(before_path.read_text()))
        new = leaves(json.loads(self.source(on, spec['source']).read_text()))
        changes = {k: [old.get(k), new.get(k)] for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
        report = {'before': str(before_path), 'changes': changes}
        (self.row_dir / f'json-diff-{on}-{spec["before"]}.json').write_text(json.dumps(report, indent=2) + '\n')
        allowed = set(spec.get('allowed', [])) | set(spec.get('must_change', []))
        unexpected = sorted(set(changes) - allowed)
        if unexpected:
            raise RuntimeError(f'json_diff on {on}: unexpected changes {unexpected[:10]}')
        missing = [k for k in spec.get('must_change', []) if k not in changes]
        if missing:
            raise RuntimeError(f'json_diff on {on}: expected changes missing {missing}')
        kept = [k for k in spec.get('must_keep', []) if k in changes]
        if kept:
            raise RuntimeError(f'json_diff on {on}: must_keep keys changed {kept}')
        return report

    # --- rows ----------------------------------------------------------------------------------------------------
    def snapshot_manifest(self):
        """Keep the exact rows.json bytes a receipt names: recording rewrites rows.json in place (new sha256s), so
        out/manifests/<sha256>.json holds every version a row started from (the lead's lr-04 gap)."""
        data = self.manifest_path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        target = self.out / 'manifests' / f'{sha}.json'
        if not target.exists():
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
        return sha

    def log_offsets(self):
        """Size and inode of every file a log gate or a hook's wait_log may read (every instance file and every
        log gate source), so they see only lines written during the row, also across rotation or truncation."""
        paths = set()
        for on, inst in self.instances.items():
            paths.update(str(v) for v in inst.values() if isinstance(v, str) and v.startswith('/'))
            try:
                paths.add(str(self.trace_source(on)))
            except RuntimeError:
                pass
            for gate in self.plan.get('gates', {}).values():
                if gate.get('kind') == 'log':
                    paths.add(str(self.source(on, gate['source'])))
        offsets = {}
        for path in paths:
            try:
                stat = Path(path).stat()
            except OSError:
                continue
            if Path(path).is_file():
                offsets[path] = (stat.st_size, stat.st_ino)
        return offsets

    def note(self, row_id, status, **extra):
        item = {'status': status}
        for key, value in extra.items():
            if value is not None and value != []:
                item[key] = value
        self.outcomes[row_id] = item

    def record_attempt(self, receipt):
        attempt = {key: receipt[key] for key in ('id', 'role', 'role_source', 'manifest_sha256', 'start', 'end',
                                                 'started', 'ended', 'status')}
        if receipt.get('not_executed'):
            attempt['not_executed'] = True
        with (self.out / 'attempts.jsonl').open('a') as f:
            f.write(json.dumps(attempt, default=str) + '\n')

    def stop_input(self, row, text):
        (self.out / 'STOP-INPUT').write_text(text if str(text).endswith('\n') else f'{text}\n')

    def execute_step(self, step, into=None):
        try:
            kind = step_kind(step)
        except RuntimeError:
            raise RuntimeError(f'unknown step {step}') from None
        handler = self.step_handlers.get(kind)
        if handler is None:
            raise RuntimeError(f'unknown step {step}')
        on = step.get('on', self.default) if isinstance(step, dict) else self.default
        self.current_on = on
        result = handler(self, on, step)
        if into is not None and result is not None:
            into.append(result)
        return result

    # ---- plugin state through the bridge (state_gate.py, ssbu-hw-bridge docs/PLUGIN-STATE.md) -------------------------

    def _state_log(self, on):
        blog = (self.instances.get(on) or {}).get('bridge_log')
        if not blog:
            raise RuntimeError(f'state: instance {on} has no bridge_log (bring it up with the bridge)')
        return Path(blog)

    def _state_block(self, on, provider, cap, accept, ask_every=1.0, *, with_clock=False):
        """Ask for fresh `state <provider>` blocks (the switch_hw spool, as for v2 reads) until one read after the
        request satisfies `accept(block)` -> (ok, why); returns (block, why) or raises with the last reason."""
        import state_gate
        import switch_hw
        log = self._state_log(on)
        start, until, asked, why = log.stat().st_size if log.exists() else 0, time.monotonic() + cap, 0.0, 'no block'
        while time.monotonic() < until:
            self.check_stop()
            if not self._gate_valid():
                raise closed_loop.DispatchRejected('state requalification was abandoned')
            if time.monotonic() - asked > ask_every:
                switch_hw.bridge_v2(log.parent, f'state {provider}')
                asked = time.monotonic()
            with log.open('rb') as f:
                f.seek(start)
                text = f.read().decode(errors='replace')
            for block in reversed(state_gate.blocks(text, provider, with_clock=with_clock)):
                ok, why = accept(block)
                if ok:
                    return block, why
                break  # only the newest complete block decides; an older one is never fresher
            time.sleep(min(.2, ask_every))
        raise RuntimeError(f'state {provider} did not pass within {cap} s: {why}')

    def _row_key(self):
        return (self.current_row or {}).get('id')

    def _step_state_baseline(self, on, step):
        """A complete state block taken before the row's input: the next `state` gate needs a newer one."""
        provider = step['state_baseline']
        block, _ = self._state_block(on, provider, step.get('cap', 10), lambda b: (True, 'baseline'))
        if not hasattr(self, 'state_marks'):
            self.state_marks = {}
        for stale in [k for k in self.state_marks if k[0] != self._row_key()]:
            del self.state_marks[stale]
        for stale in [k for k in getattr(self, 'state_pending', {}) if k[0] != self._row_key()]:
            del self.state_pending[stale]
        # Keyed by the row: a baseline never carries into another row. A new baseline starts a new press.
        self.state_marks[(self._row_key(), on, provider)] = block
        getattr(self, 'state_pending', {}).pop((self._row_key(), on), None)
        self.log({'state_baseline': provider, 'on': on, 'rev': block['rev'], 'boot': block['boot'],
                  'focus': block['values'].get('focus'), 'ack': block['values'].get('ack')})
        return {'state_baseline': provider, 'on': on, 'rev': block['rev'], 'focus': block['values'].get('focus')}

    def state_gate(self, on, name, gate, until):
        """A `state` gate. After a press that followed this row's `state_baseline` it is that press's input gate (bound
        to the baseline and the press; consumed by a pass); otherwise a plain state assertion."""
        import state_gate
        provider = gate['provider']
        row = self._row_key()
        key = (row, on, provider)
        pending = getattr(self, 'state_pending', {}).get((row, on))
        base = getattr(self, 'state_marks', {}).get(key)
        if pending is not None and base is None:
            raise RuntimeError(f'gate {name}: press {pending!r} has no state_baseline for {provider} on {on} in this row')
        input_gate = pending is not None
        block, why = self._state_block(on, provider, max(0.1, until - time.monotonic()), lambda b: state_gate.satisfies(
            b, gate.get('where', {}), base if input_gate else None, gate.get('transition'), gate.get('ack'), input_gate),
            ask_every=gate.get('poll_s', 1.0))
        with self._gate_publication():
            if not self._gate_valid():
                raise closed_loop.DispatchRejected(f'gate {name} requalification was abandoned')
            if input_gate:
                context = getattr(self._gate_context, 'gate', None)
                if context is None:
                    self.state_marks.pop(key, None)
                    self.state_pending.pop((row, on), None)
                else:
                    context['state_consumes'].append((key, (row, on)))
        evidence = {k: block['values'].get(k) for k in ('focus', 'ack', 'ack.result', *gate.get('where', {}))}
        if input_gate:
            evidence.update(press=pending, confirmed=why)
        self.log({'gate': name, 'on': on, 'pass': True, 'state': provider, 'rev': block['rev'], 'values': evidence})
        return {'state': provider, 'rev': block['rev'], 'boot': block['boot'], 'values': evidence}

    def _step_play(self, on, step):
        self.play(on, step['play'])
        row = self._row_key()
        if any(k[0] == row and k[1] == on for k in getattr(self, 'state_marks', {})):
            # A press after this row's state_baseline: the next state gate confirms it (state_gate).
            if not hasattr(self, 'state_pending'):
                self.state_pending = {}
            self.state_pending[(row, on)] = step['play']
        return {'play': step['play'], 'on': on}

    def _step_gate(self, on, step):
        self.last_image_scale = None
        self.last_hook_evidence = None
        evidence = self.gate(on, step['gate'])
        result = {'gate': step['gate'], 'on': on, 'evidence': evidence}
        if step.get('effect') or self.plan['gates'][step['gate']].get('effect'):
            self.effects_passed.append(step['gate'])  # a checked effect: what the row is for, not navigation
            result['effect'] = True
        if self.last_image_scale:
            result['scale'] = self.last_image_scale
        if self.last_hook_evidence is not None:
            result['hook_evidence'] = self.last_hook_evidence
        return result

    def _step_shot(self, on, step):
        path = str(self.shot(on, step['shot']))
        mark = self.session_mark('shot', (self.current_row or {}).get('id'), label=step['shot'])
        out = {'shot': path, **({'rec_ms': mark.get('rec_ms')} if mark else {})}
        out.update(self.bridge_at_shot(on))
        return out

    BRIDGE_SHOT_CAP_S = 1.5

    def bridge_at_shot(self, on):
        """{'bridge': {pos, frame, status_ids, bodies_from}} read through the ssbu-hw-bridge right after a still (judge
        evidence: damage, x/y, facing, status, situation of every body). `switch_hw.bridge_bodies` reads a slice 3
        bridge's own fighters in any battle scene and TR's `state pos` (Training only) on a slice 2 bridge;
        `bodies_from` says which. {'bridge_error': ...} when it does not answer in time, {} on instances without a
        bridge_log. Never fails the shot."""
        blog = (self.instances.get(on) or {}).get('bridge_log')
        if not blog:
            return {}
        try:
            import routes
            state = routes._switch_hw().bridge_bodies(Path(blog).parent, self.BRIDGE_SHOT_CAP_S)
            return {'bridge': {'pos': state.get('pos'), 'frame': state.get('frame'),
                               'status_ids': state.get('status_ids'), 'bodies_from': state.get('bodies_from')}}
        except Exception as error:  # noqa: BLE001 - no fresh answer: the still stands alone
            return {'bridge_error': repr(error)[:160]}

    def _step_mark(self, on, step):
        self.marks.pop((on, step['mark']), None)
        path = self.shot(on, 'mark-' + step['mark'])
        record = self.still_records.get(str(path))
        if not still_fresh.usable(record):
            raise RuntimeError(f'mark {step["mark"]} on {on}: {still_fresh.evidence_issue(record)}')
        self.marks[(on, step['mark'])] = path
        return {'mark': step['mark'], 'on': on}

    def _step_copy(self, on, step):
        source = self.source(on, step['copy'])
        target = self.row_dir / f'{step.get("as", step["copy"])}-{on}-{source.name}'
        target.write_bytes(source.read_bytes())
        self.copies[(on, step.get('as', step['copy']))] = target
        return {'copy': str(target)}

    def _step_json_diff(self, on, step):
        return {'json_diff': self.json_diff(on, step['json_diff'])}

    def _step_ui(self, on, step):
        self.ui(on, step)
        return {'ui': step['ui'], 'on': on, 'target': step.get('target')}

    def _step_run(self, on, step):
        hook = load_step(self.base, step['run'])
        value = hook(StepContext(self, on), **step.get('args', {}))
        markers = []
        if isinstance(value, dict):
            unverified = value.get('unverified')
            if isinstance(unverified, str) and unverified:
                markers.append(('unverified', unverified))
            if value.get('grade') == 'NEEDS VISUAL READ':
                markers.append(('visual', value['grade']))
            if value.get('visual_verdict') == 'pending':
                markers.append(('visual', value['visual_verdict']))
        self.unverified_hooks.extend((step['run'], kind, text) for kind, text in markers)
        if step.get('effect'):
            if judge_queue.effect_evidence(value):
                self.effects_passed.append(f'run:{step["run"]}')
            else:
                reason = 'no evidence'
                if isinstance(value, dict):
                    if 'verdict' in value and str(value['verdict']).upper() != 'PASS':
                        reason = f'verdict {value["verdict"]}'
                    elif 'pass' in value and value['pass'] is not True:
                        reason = f'pass={value["pass"]}'
                if not markers or reason != 'no evidence':
                    self.empty_effect_hooks.append((step['run'], reason))
        if not isinstance(value, (str, int, float, bool, list, dict, type(None))):
            value = repr(value)
        try:
            json.dumps(value, default=str)
        except (TypeError, ValueError):
            value = repr(value)
        result = {'run': step['run'], 'on': on, 'value': value}
        capture = value.get('capture') if isinstance(value, dict) else None
        if isinstance(capture, dict):
            if (film := _native_film(capture, self.row_dir, self.session_attempt_started)) is not None:
                result['film'] = film
        takes = value.get('visual_film_takes') if isinstance(value, dict) else None
        row = getattr(self, 'current_row', None) or {}
        if row.get('visual_film_cues') and isinstance(takes, dict):
            result['film_cues'] = _register_film_cues(
                row['visual_film_cues'], takes, self.row_dir, self.session_attempt_started)
        return result

    def _step_call(self, on, step):
        # "@key" values come from instances.json, e.g. {"call": "game.load", "params": {"path": "@game"}}
        params = {k: (self.instances[on][v[1:]] if isinstance(v, str) and v.startswith('@') else v)
                  for k, v in step.get('params', {}).items()}
        self.call(on, step['call'], params, job_cap=step.get('job_cap', 15))
        return {'call': step['call'], 'on': on, 'params': params}

    def _step_wait(self, on, step):
        self.check_stop()
        time.sleep(step['wait_ms'] / 1000)
        return None

    def play_library(self, on, name):
        """Play a shared-library segment by index name, or a plan segment that already imported it."""
        for seg_name, seg in self.plan.get('segments', {}).items():
            if seg_name == name or seg.get('library') == name:
                self.play(on, seg_name)
                return
        entry = library_index().get('segments', {}).get(name)
        if entry is None:
            raise RuntimeError(f'library segment {name!r} is not in the plan or {LIBRARY / "index.json"}')
        path = LIBRARY / entry['file']
        if not path.is_file():
            raise RuntimeError(f'library segment {name} file missing: {path}')
        if entry.get('sha256') and digest(path) != entry['sha256']:
            raise RuntimeError(f'library segment {name} sha256 mismatch')
        start_gate = entry.get('start_gate') if entry.get('start_gate') in self.plan.get('gates', {}) else None
        if start_gate:
            self.gate(on, entry['start_gate'])

        def requalify(remaining):
            self.check_gate(on, start_gate, cap=remaining)
            return True

        if self.dispatch_macro(on, path, name=name, requalify=requalify if start_gate else macro_gate.BLIND):
            self.wait_macro(on, entry.get('cap', 60))

    def _step_library(self, on, step):
        self.play_library(on, step['library'])
        return {'library': step['library'], 'on': on}

    def _step_gif(self, on, step):
        gif = step['gif']
        row = self.current_row or {}
        if str(self.instances[on].get('socket', '')).startswith(SWITCH_SCHEMES):
            return self._step_gif_marked(on, step, row)
        spec = resolve_gif_spec(self.plan, row, gif)
        error = gif_policy_error(spec)
        if error:
            raise GifRefused(f'gif {gif.get("name")}: {error}', {'why': error, 'preset': spec.get('preset')})
        if 'crop' in gif:
            why = 'gif records the full frame and does not crop'
            raise GifRefused(f'gif {gif.get("name")}: {why}', {'why': why, 'preset': spec.get('preset')})
        root = Path(self.plan['root']) if self.plan.get('root') else project_root(self.base)
        try:
            dest = gif_dest_path(root, self.row_dir, gif)
        except ValueError as error:
            raise GifRefused(f'gif {gif.get("name")}: {error}', {'why': str(error), 'preset': spec.get('preset')}) from error
        slug = re.sub(r'[^A-Za-z0-9._-]+', '-', gif['name']).strip('-') or 'clip'
        raw = self.row_dir / f'{slug}.{time.time_ns()}.capture.gif'
        minimum = gif_preview_minimum(spec)
        source_before = eden_source_fps(self.call(on, 'status', {})) if minimum is not None else None
        self.call(on, 'recording.start', {'path': str(raw), 'fps': spec['fps'], 'width': spec['width'],
                                          'duration_ms': int(spec['max_duration_s'] * 1000)})
        nested = []
        try:
            for child in gif.get('steps') or []:
                self.execute_step(child, nested)
        finally:
            try:
                self.call(on, 'recording.stop', {})
            except Exception as error:  # noqa: BLE001 - a failed moment still has to release the recorder
                self.log({'gif': gif.get('name'), 'stop_error': repr(error)})
        status = self.call(on, 'recording.status', {}) or {}
        if isinstance(status, dict) and (status.get('state') == 'error' or status.get('error')):
            why = f'recording status {status.get("state")}: {status.get("error")}'
            raise GifRefused(f'gif {gif.get("name")}: {why}', {'why': why, 'preset': spec.get('preset')})
        if not raw.is_file():
            why = 'Eden wrote no gif'
            raise GifRefused(f'gif {gif.get("name")}: {why}', {'why': why, 'preset': spec.get('preset')})
        source_fps = None
        if (source_before is not None and source_before < minimum
                and isinstance(status, dict) and status.get('dropped_frames') == 0):
            source_after = eden_source_fps(self.call(on, 'status', {}))
            if source_after is not None and source_after < minimum:
                source_fps = max(source_before, source_after)
        info = publish_gif(raw, dest, spec, source_fps)
        info['capture'] = raw.name  # Eden's raw recording in this row's folder; Down removes it once `path` is verified
        info['steps'] = nested
        info['preset'] = spec['preset']
        if spec.get('reason'):
            info['reason'] = spec['reason']
        if isinstance(status, dict):
            if status.get('frames') is not None:
                info['captured_frames'] = status['frames']
            if status.get('dropped_frames') is not None:
                info['dropped_frames'] = status['dropped_frames']
        return {'gif': info}

    def _step_gif_marked(self, on, step, row):
        """A gif on a real Switch: no recording.start/stop per clip (OBS rejected a StartRecord while the previous
        output was still finalizing, and a short clip's stop came before its start went active: hw-run-2b F04/F08).
        The session recording runs throughout; this marks gif-start and gif-end, runs the nested steps, and the clip
        is cut offline from the session recording by those marks (preset, name and out are in the marks)."""
        gif = step['gif']
        spec = resolve_gif_spec(self.plan, row, gif)
        error = gif_preview_error(spec)
        if error:
            raise GifRefused(f'gif {gif.get("name")}: {error}', {'why': error, 'preset': spec['preset']})
        if self.session is None:
            raise GifRefused(f'gif {gif.get("name")}: on a real Switch a gif is cut from the session recording; '
                             'set plan "session_recording"', {'why': 'no session recording',
                                                              'preset': spec.get('preset')})
        label = json.dumps({'gif': gif.get('name'), 'preset': spec['preset'], 'out': gif.get('out'),
                            'width': spec['width'], 'fps': spec['fps'], 'max_duration_s': spec['max_duration_s'],
                            'max_bytes': spec.get('max_bytes'), 'scene': spec['scene']}, separators=(',', ':'))
        start = self.session_mark('gif-start', row.get('id'), label=label, force=True)
        nested = []
        try:
            for child in gif.get('steps') or []:
                self.execute_step(child, nested)
        finally:
            end = self.session_mark('gif-end', row.get('id'), label=label, force=True)
        return {'gif': {'deferred': 'cut offline from the session recording', 'name': gif.get('name'),
                        'preset': spec['preset'], 'out': gif.get('out'),
                        'rec_ms': [start and start.get('rec_ms'), end and end.get('rec_ms')], 'steps': nested}}

    def game_running(self, on):
        """False when status says the game stopped or crashed, or the control call itself failed."""
        try:
            status = self.call(on, 'status') or {}
        except Exception as error:  # noqa: BLE001
            self.log({'on': on, 'status_error': repr(error)})
            return False
        if not isinstance(status, dict):
            return True
        if status.get('running') is False:
            return False
        if status.get('crashed') or status.get('crash') or status.get('state') in ('crashed', 'crash'):
            return False
        return True

    def recover_to(self, row):
        """Play the row or plan recover list on the row's instance, then require its start gate.

        A shared recover list names no instance, so each step is bound to the row's own
        instance before it runs. Does not reboot Eden.
        """
        gate_name = start_gate_of(self.plan, row)
        if not gate_name:
            raise RecoveryFailed(f'recovery to {row["id"]}: no start gate')
        steps = recover_steps_of(self.plan, row)
        if steps is None:
            raise RecoveryFailed(f'recovery to {row["id"]}: no recover list')
        on = row.get('on', self.default)
        saved_row = self.current_row
        saved_on = self.current_on
        saved_dir = self.row_dir
        recovery_dir = self.out / row['id'] / 'recovery'
        recovery_dir.mkdir(parents=True, exist_ok=True)
        self.current_row = row
        self.current_on = on
        self.row_dir = recovery_dir
        try:
            for step in steps:
                self.execute_step(harness.bind_step(step, on))
            self.gate(on, gate_name)
        except RecoveryFailed:
            raise
        except StopRun:
            raise
        except Exception as error:
            raise RecoveryFailed(f'recovery to {row["id"]} failed: {error}') from error
        finally:
            self.current_row = saved_row
            self.current_on = saved_on
            self.row_dir = saved_dir

    def _gate_names(self, row):
        def walk(steps):
            for step in steps or []:
                if not isinstance(step, dict):
                    continue
                if 'gate' in step:
                    yield step['gate']
                gif = step.get('gif')
                if isinstance(gif, dict):
                    yield from walk(gif.get('steps'))
        return list(walk(row.get('steps')))

    def collect_failure_evidence(self, row, error):
        """Screenshot, log tails for the gates this row read, trace counters and a trace read when tracing is on.
        on_failure_hook may add paths. Best effort: a failure here does not hide the row's own error."""
        cfg = evidence_config_of(self.plan, row)
        paths = []
        on = self.current_on or self.default
        if cfg.get('screenshot', True):
            try:
                paths.append(str(self.shot(on, 'FAIL')))
            except StopRun:
                raise
            except Exception as shot_error:  # noqa: BLE001
                self.log({'on': on, 'failure_shot_error': repr(shot_error)})
        if cfg.get('log_tails', True):
            tail = int(cfg.get('tail_lines', 80) or 0)
            seen = set()
            for gate_name in self._gate_names(row):
                gate = self.plan.get('gates', {}).get(gate_name) or {}
                if gate.get('kind') != 'log' or not gate.get('source') or gate['source'] in seen:
                    continue
                seen.add(gate['source'])
                for side in self.instances:
                    source = self.source(side, gate['source'])
                    if not source.is_file():
                        continue
                    lines = source.read_text(errors='replace').splitlines()[-tail:]
                    dest = self.row_dir / f'log-tail-{side}-{gate["source"]}.txt'
                    dest.write_text('\n'.join(lines) + ('\n' if lines else ''))
                    paths.append(str(dest))
        want_trace = cfg.get('trace', 'auto')
        traced = [key for key, inst in self.instances.items() if isinstance(inst, dict) and (inst.get('trace_jsonl') or inst.get('trace'))]
        if want_trace is True or (want_trace == 'auto' and (traced or self.plan.get('trace'))):
            targets = traced or ([on] if self.plan.get('trace') or want_trace is True else [])
            for side in targets:
                for method in ('trace.counters', 'trace.read'):
                    try:
                        value = self.call(side, method, {})
                    except Exception as trace_error:  # noqa: BLE001
                        value = {'error': repr(trace_error)}
                    dest = self.row_dir / f'{side}-{method.replace(".", "-")}.json'
                    dest.write_text(json.dumps(value, indent=2, default=str) + '\n')
                    paths.append(str(dest))
        hook = row.get('on_failure_hook', self.plan.get('on_failure_hook'))
        if hook:
            spec = hook.get('run') if isinstance(hook, dict) else hook
            args = hook.get('args', {}) if isinstance(hook, dict) else {}
            try:
                ctx = StepContext(self, on)
                ctx.failure = error
                value = load_step(self.base, spec)(ctx, **args)
            except StopRun:
                raise
            except Exception as hook_error:  # noqa: BLE001
                self.log({'on_failure_hook_error': repr(hook_error)})
                value = None
            extra = [value] if isinstance(value, (str, Path)) else value if isinstance(value, list) else []
            for item in extra:
                if item:
                    paths.append(str(item))
        return paths

    def classify_failure(self, row, error):
        """Tag one failure and count its cause. Early stop is a result, not another reboot."""
        facts = dict(self.last_gate_outcome or {})
        text = str(error)
        if 'starts on' in text and 'but the game is on' in text:
            facts['start_expected'] = row.get('start')
            facts['start_actual'] = text.rsplit(' on ', 1)[-1]
        if isinstance(error, RecoveryFailed):
            facts['recovery'] = True
            facts['recovery_target'] = row.get('id')
        if isinstance(error, StopRun) and not facts.get('start_expected'):
            kind, cause = 'harness-suspect', 'runner-stop'
        else:
            kind, cause = harness.classify_failure(error, facts)
        self.cause_counts[cause] = self.cause_counts.get(cause, 0) + 1
        count = self.cause_counts[cause]
        early = None
        consecutive = self.plan.get('stop_after_consecutive_failures')
        if consecutive:
            # The operator's stop rule (2026-11-16): a failed row is recorded, recovered (clean state) and the run goes
            # on; it stops only after N failed rows in a row. Replaces the "probable shared cause" count.
            # (switch-hw-session-2, the primary: only a KNOWN-PRODUCT-ISSUE verdict, i.e. a judge reason matching an
            # issue's exact signature, is exempt; a row merely listed in an issue's family that fails counts.)
            if row.get('id') != getattr(self, '_last_failed_row', None):
                self.consecutive_failures += 1
                self._last_failed_row = row.get('id')
            if cause != 'runner-stop' and self.consecutive_failures >= int(consecutive):
                early = {'result': f'{self.consecutive_failures} consecutive failed rows (last: {row.get("id")}, '
                                   f'{cause})', 'cause': cause, 'kind': kind, 'count': self.consecutive_failures,
                         'rule': 'stop_after_consecutive_failures'}
                self.early_stop = early
            return kind, cause, early
        limit = harness.early_stop_limit(self.plan)
        if cause != 'runner-stop' and limit is not None and count >= limit:
            early = {'result': f'probable shared cause: {cause}', 'cause': cause, 'kind': kind, 'count': count}
            self.early_stop = early
        return kind, cause, early

    def apply_failure(self, row, receipt, error, evidence=None):
        kind, cause, early = self.classify_failure(row, error)
        if receipt is not None:
            receipt['failure_kind'] = kind
            receipt['failure_cause'] = cause
            if early:
                receipt['early_stop'] = early
        self.note(row['id'], 'fail', reason=repr(error), evidence=evidence,
                  failure_kind=kind, failure_cause=cause)
        return early

    def replay_checks(self, row_id):
        """Run gate steps and project step hooks for one row. Plays are not repeated."""
        previous = self.replaying
        self.replaying = True
        try:
            return self._replay_checks(row_id)
        finally:
            self.replaying = previous

    def _replay_checks(self, row_id):
        row = next(item for item in self.plan['rows'] if item['id'] == row_id)
        self.current_row = row
        self.row_dir = self.out / str(row_id)
        self.row_dir.mkdir(parents=True, exist_ok=True)
        self.row_offsets = {}
        self.screen_reached = False
        checks = []
        for step in row.get('steps') or []:
            if not isinstance(step, dict):
                continue
            try:
                kind = step_kind(step)
            except RuntimeError:
                checks.append({'step': 'unknown', 'name': None, 'ok': False, 'error': f'unknown step {step!r}'})
                continue
            if kind not in ('gate', 'run'):
                continue
            try:
                self.execute_step(step)
                checks.append({'step': kind, 'name': step.get(kind), 'ok': True})
            except Exception as error:  # noqa: BLE001 - replay reports the check; it does not boot Eden
                checks.append({'step': kind, 'name': step.get(kind), 'ok': False, 'error': str(error)})
        return {'ok': bool(checks) and all(item['ok'] for item in checks), 'row': row_id, 'checks': checks}

    def self_test(self):
        return harness.self_test_boot(self)

    def write_summary(self):
        rows = []
        failed = 0
        by_kind, by_cause = {}, {}
        for row in self.plan['rows']:
            info = {'id': row['id'], **self.outcomes.get(row['id'], {'status': 'not run'})}
            if info['status'] == 'fail':
                failed += 1
                by_kind.setdefault(info.get('failure_kind', 'unknown'), []).append(row['id'])
                by_cause.setdefault(info.get('failure_cause', 'unclassified'), []).append(row['id'])
            rows.append(info)
        payload = {'rows': rows, 'failed': failed, 'by_kind': by_kind, 'by_cause': by_cause}
        if self.early_stop:
            payload['early_stop'] = self.early_stop
            payload['result'] = self.early_stop['result']
        (self.out / 'summary.json').write_text(json.dumps(payload, indent=2) + '\n')
        return failed

    # --- one continuous recording per session (plan "session_recording") -------------------------------------------
    # The backend's recording.session_start/_mark/_stop (switch-remote's client on a real Switch: OBS StartRecord,
    # GetRecordStatus.outputDuration, CreateRecordChapter, StopRecord). Clips and stills are cut offline from the one
    # recording using <out>/<log>, instead of a gif step per moment. A backend without these methods (Eden today)
    # logs that once and the run goes on without a session recording.
    SESSION_EVENTS = ('row-start', 'row-end', 'shot', 'gif-start', 'gif-end')

    def session_config(self):
        cfg = self.plan.get('session_recording')
        return cfg if isinstance(cfg, dict) else None

    def _session_log(self, record, result=None):
        cfg = self.session_config() or {}
        record = dict(record)
        if self.session_attempt_started is not None and record.get('event') in self.SESSION_EVENTS:
            record['attempt_started'] = self.session_attempt_started
        if isinstance((result or {}).get('obs'), dict):
            record['obs'] = result['obs']
        record.setdefault('wall', time.time())
        rec_ms = record.get('rec_ms')
        record['frame'] = round(rec_ms * 60 / 1000) if isinstance(rec_ms, (int, float)) else None
        with (self.out / cfg.get('log', 'recording.jsonl')).open('a') as f:
            f.write(json.dumps(record) + '\n')

    def session_start(self):
        cfg = self.session_config()
        if cfg is None or self.session is not None or self.session_unavailable:
            return None
        on = cfg.get('on', self.default)
        try:
            result = self.call(on, 'recording.session_start', {}) or {}
        except Exception as error:  # noqa: BLE001 - a backend without session recording runs on without one
            self.session_unavailable = repr(error)[:200]
            self.log({'session_recording': 'unavailable', 'error': self.session_unavailable})
            if cfg.get('per_row_files'):  # per-row clips were asked for: never run a row unrecorded
                raise StopRun(f'session recording could not start: {self.session_unavailable}') from error
            return None
        self.session = {'on': on}
        self.session_file = {'path': result.get('path'), 'row': None, 'rows': [], 'file_rec_ms': 0}
        self._session_log({'event': 'start', 'wall': result.get('started_wall') or time.time(), 'rec_ms': None,
                           'active': True, 'already_active': result.get('already_active'),
                           **({'path': result['path']} if result.get('path') else {})}, result)
        return result

    def session_mark(self, event, row_id, label=None, force=False):
        cfg = self.session_config()
        if cfg is None or self.session is None or (not force and event not in cfg.get('marks', self.SESSION_EVENTS)):
            return None
        params = {'label': label or f'{row_id}:{event}'}
        if cfg.get('chapters') and event == 'row-start':
            params['chapter'] = True
        if event == 'row-start' and cfg.get('per_row_files') and self.ensure_recording(row_id):
            # OBS was not recording: the restart's new file is this row's clip (no split needed)
            return self._session_log_row_start(row_id, params['label'])
        # per_row_files: a row starts in a file of its own. The row-start mark is the split (SplitRecordFile, then
        # the client waits for RecordFileChanged: the file begins at OBS's next keyframe, and the row's input waits
        # for it). The file that began at row N's split is row N's clip; it closes at the next split or the stop.
        split = event == 'row-start' and bool(cfg.get('per_row_files'))
        if split:
            params['cap_s'] = cfg.get('split_cap_s', 10)
        method = 'recording.session_split' if split else 'recording.session_mark'
        try:
            result = self.call(self.session['on'], method, params) or {}
        except Exception as error:  # noqa: BLE001 - a lost mark is logged; the row's own result stands
            result = {'error': repr(error)[:200], 'active': None}
        record = {'event': event, 'row': row_id, 'label': params['label'], 'wall': result.get('wall') or time.time(),
                  'rec_ms': result.get('rec_ms'), 'active': result.get('active')}
        if result.get('error'):
            record['error'] = result['error']
        if split:
            ok = bool(result.get('split_ok'))
            record['split'] = {'ok': ok, 'file': result.get('new_path'), 'file_rec_ms': result.get('file_rec_ms'),
                               'requested_rec_ms': result.get('rec_ms'), 'late_paths': result.get('late_paths') or []}
            if ok and isinstance(result.get('file_rec_ms'), (int, float)):
                record['rec_ms'] = result['file_rec_ms']  # the row (and its file) begins at the split's keyframe
            if not ok:  # loud: no clip for this row, and never a Start/Stop instead (that race was F04)
                record['split']['error'] = result.get('error') or 'split_failed'
                self.log({'session_split': 'failed', 'row': row_id, 'error': record['split']['error']})
                print(json.dumps({'session_split': 'FAILED', 'row': row_id, 'error': record['split']['error'],
                                  'clip': None}), flush=True)
        self._session_log(record, result)
        if split:
            self._split_files(row_id, result)
        return record

    def ensure_recording(self, row_id):
        """Never run a row unrecorded: before a row's first input, OBS must be recording. If it isn't, StartRecord
        (recording.session_ensure: confirmed active, RecordStateChanged STARTED) and log `recording-restarted`; the
        new file is the row's file. A start that fails stops the run (StopRun) before the row's input.
        Returns True when it restarted the recording."""
        try:
            result = self.call(self.session['on'], 'recording.session_ensure', {'cap_s': 5}) or {}
        except Exception as error:  # noqa: BLE001
            self._session_log({'event': 'recording-restarted', 'row': row_id, 'ok': False, 'rec_ms': None,
                               'reason': 'OBS was not recording at the row start', 'error': repr(error)[:300]})
            raise StopRun(f'row {row_id}: OBS is not recording and could not be restarted: {error!r}'[:400]) \
                from error
        if not result.get('restarted'):
            return False
        self._session_log({'event': 'recording-restarted', 'row': row_id, 'ok': True, 'rec_ms': None,
                           'wall': result.get('started_wall') or time.time(), 'path': result.get('path'),
                           'reason': 'OBS was not recording at the row start'}, result)
        self._close_session_file(note='the recording stopped outside the runner')
        self.session_file = {'path': result.get('path'), 'row': row_id, 'rows': [row_id], 'file_rec_ms': 0,
                             'opening_obs': result.get('obs')}
        return True

    def _session_log_row_start(self, row_id, label):
        record = {'event': 'row-start', 'row': row_id, 'label': label, 'wall': time.time(), 'rec_ms': 0,
                  'active': True, 'split': {'ok': True, 'file': (self.session_file or {}).get('path'),
                                            'file_rec_ms': 0, 'restarted': True}}
        self._session_log(record, {'obs': (self.session_file or {}).get('opening_obs')})
        return record

    def _split_files(self, row_id, result):
        """Row -> file bookkeeping after a row-start split (see session_mark)."""
        late = [p for p in (result.get('late_paths') or []) if p]
        if late:  # OBS changed files without our split (one acknowledged after its cap): those files have no row
            self._close_session_file(note='ended by a late split')
            for path in late[:-1]:
                self._clip_record({'path': path, 'row': None, 'rows': [], 'file_rec_ms': None}, path, None,
                                  note='late split file')
            self.session_file = {'path': late[-1], 'row': None, 'rows': [], 'file_rec_ms': None}
        if result.get('split_ok'):
            closed = {c.get('path'): c.get('finalized') for c in result.get('closed') or [] if isinstance(c, dict)}
            current = self.session_file or {}
            self._close_session_file(finalized=closed.get(current.get('path')),
                                     path=current.get('path') or result.get('prev_path'))
            self.session_file = {'path': result.get('new_path'), 'row': row_id, 'rows': [row_id],
                                 'file_rec_ms': result.get('file_rec_ms')}
        elif self.session_file is not None and row_id is not None:
            self.session_file['rows'].append(row_id)  # this row gets no clip; the open file also holds it

    def _close_session_file(self, finalized=None, path=None, note=None):
        f, self.session_file = self.session_file, None
        path = path or (f or {}).get('path')
        if f is None or not path:
            return None
        return self._clip_record(f, path, finalized, note)

    def _clip_record(self, f, path, finalized, note=None):
        """A closed file: hard-link it to <out>/<row>/clip.<ext> (a copy across file systems), put "clip" in the row's
        receipt and a "clip" event in recording.jsonl. The original is never moved or deleted."""
        row, clip, clip_sha256, error = f.get('row'), None, None, None
        if row is not None:
            src = Path(path)
            target_dir = self.out / row
            target_dir.mkdir(parents=True, exist_ok=True)
            ext = src.suffix or '.mp4'
            target, n = target_dir / f'clip{ext}', 2
            while target.exists() or target.is_symlink():
                target, n = target_dir / f'clip-{n}{ext}', n + 1
            try:
                try:
                    os.link(src, target)
                except OSError:
                    shutil.copy2(src, target)
                clip = str(target)
                if finalized is True:
                    clip_sha256 = digest(target)
            except OSError as e:
                error = repr(e)[:200]
            receipt_path = self.out / f'{row}.json'
            if clip and receipt_path.is_file():
                receipt = json.loads(receipt_path.read_text())
                receipt.update(clip=clip, clip_source=str(path), clip_rec_ms_base=f.get('file_rec_ms'),
                               clip_finalized=finalized)
                receipt.pop('clip_sha256', None)
                if clip_sha256 is not None:
                    receipt['clip_sha256'] = clip_sha256
                if len(f.get('rows') or []) > 1:
                    receipt['clip_spans_rows'] = f['rows']
                receipt_path.write_text(json.dumps(receipt, indent=2, default=str) + '\n')
        record = {'event': 'clip', 'row': row, 'path': str(path), 'clip': clip, 'file_rec_ms': f.get('file_rec_ms'),
                  'rows': f.get('rows') or [], 'finalized': finalized, 'rec_ms': None}
        if clip_sha256 is not None:
            record['sha256'] = clip_sha256
        if note:
            record['note'] = note
        if error:
            record['error'] = error
        self._session_log(record)
        for judged in dict.fromkeys([row, *(f.get('rows') or [])]):  # the clip is closed: its rows' judge jobs
            if judged is not None:
                if clip:
                    self.index_evidence(judged, clip)
                self.queue_judge(judged, clip)
        return record

    def session_stop(self):
        if self.session is None:
            return None
        try:
            result = self.call(self.session['on'], 'recording.session_stop', {}) or {}
        except Exception as error:  # noqa: BLE001
            result = {'error': repr(error)[:200]}
        self._session_log({'event': 'stop', 'wall': result.get('stopped_wall') or time.time(), 'rec_ms': None,
                           'active': False, 'path': result.get('path'), 'finalized': result.get('finalized'),
                           **({'error': result['error']} if result.get('error') else {})}, result)
        if (self.session_config() or {}).get('per_row_files') and self.session_file is not None:
            late = [p for p in (result.get('late_paths') or []) if p]
            if late:
                self._split_files(None, {'late_paths': late})
            open_file = self.session_file
            stop_path = result.get('path')
            if open_file.get('path') and stop_path and stop_path != open_file['path']:
                self.log({'session_split': 'stop path differs', 'open': open_file['path'], 'stop': stop_path})
            # the last row's file is closed by the stop (a failed or interrupted last row too)
            self._close_session_file(finalized=result.get('finalized'), path=open_file.get('path') or stop_path)
        self.session_file = None
        self.session = None
        return result

    def run(self, only=None):
        self.outcomes = {}
        self.recovered_to = None
        self.cause_counts = {}
        self.early_stop = None
        try:
            return self._run_rows(only)
        finally:
            try:
                self.session_stop()  # closes the last row's clip: its judge job starts here
            finally:
                self.write_summary()
                if self.judge_config() or self.plan.get('require_effect'):
                    try:
                        self.finish_judging()  # FAILING.md + rerun.json (waits for the verdicts; the console is idle)
                    except Exception as error:  # noqa: BLE001 - the report never hides the run's own result
                        self.log({'failing_report_error': repr(error)[:300]})

    def _run_rows(self, only):
        previous_end = self.plan['start']
        pending_recovery = None
        rows = self.plan['rows']
        review = None
        packet = self.out / 'packet-gate.json'
        dependencies = json.loads(packet.read_text()).get('rows', {}) if packet.is_file() else {}
        for index, row in enumerate(rows):
            self.current_row = row
            receipt_path = self.out / f'{row["id"]}.json'
            prior_status = None
            prior = {}
            if receipt_path.exists():
                prior = json.loads(receipt_path.read_text())
                prior_status = prior.get('status')
            if ((prior_status == 'PASS' or (prior_status == 'RAN-UNVERIFIED' and prior.get('gates_status') == 'PASS'))
                    and (only is None or row['id'] not in only)):
                # a RAN-UNVERIFIED row is listed for review (FAILING.md), and reruns only when named (--rows)
                self.note(row['id'], 'pass' if prior_status == 'PASS' else 'unverified')
                previous_end = row['end']
                if pending_recovery and pending_recovery[0] == row['id']:
                    pending_recovery = None
                continue
            if only is not None and row['id'] not in only:
                self.note(row['id'], 'skipped', receipt=prior_status)
                continue
            if (only is None and row['start'] != previous_end and self.recovered_to != row['id']
                    and not (pending_recovery and pending_recovery[0] == row['id'])):
                mismatch = StopRun(f'row {row["id"]} starts on {row["start"]}, but the game is on {previous_end}')
                early = self.apply_failure(row, None, mismatch)
                if early:
                    raise harness.EarlyStop(early['result'])
                raise mismatch
            late = self.verdict_stop()  # judge FAILs land a row or two late: the stop rule counts them in row order
            if late:
                self.stop_input(row, late['result'])
                raise harness.EarlyStop(late['result'])
            self.executed_rows.append(row['id'])
            self.row_dir = self.out / row['id']
            self.row_dir.mkdir(exist_ok=True)
            self.row_offsets = self.log_offsets()
            self.marks, self.copies, self.acquired = {}, {}, []
            self.row_stills_refused, self.row_still_errors = [], []
            self.row_macro_waits = []
            self.scales_used, self.gate_saw_evidence = [], []
            self.last_image_scale = None
            self.last_hook_evidence = None
            self.screen_reached = False
            self.last_gate_outcome = None
            self.effects_passed = []
            self.unverified_hooks, self.empty_effect_hooks = [], []
            self.captures = []
            receipt = {'id': row['id'], 'start': row['start'], 'end': row['end'], 'evidence': row.get('evidence', []),
                       'role': row_role(row), 'role_source': 'explicit' if 'role' in row else 'default',
                       'manifest_sha256': self.snapshot_manifest(),
                       'plan_identity': plan_identity(self.plan), 'instances_sha256': self.instances_sha256,
                       'inputs_identity': packet_gate.inputs_identity(self.base, self.plan),
                       'started': time.time(), 'results': [], 'captures': self.captures}
            target = self.plan.get('target') or {}
            if target.get('kind') == 'external-release':
                receipt['target_label'] = external_target.label(target)
                receipt['target'] = target
            self.session_attempt_started = receipt['started']
            try:
                self.session_start()
                start_mark = self.session_mark('row-start', row['id'])
                if getattr(self, 'require_row_recording', False):
                    split = (start_mark or {}).get('split') or {}
                    if not (split.get('ok') and split.get('file') and isinstance(split.get('file_rec_ms'), (int, float))):
                        raise StopRun(f"{row['id']}: no verified start of its dedicated OBS file")
            except StopRun as error:  # never run a row unrecorded: stopped before any of its input
                self.captures = None
                receipt.update(status='FAILED', error=repr(error), ended=time.time(), not_executed=True)
                receipt_path.write_text(json.dumps(receipt, indent=2, default=str) + '\n')
                self.record_attempt(receipt)
                self.note(row['id'], 'fail', receipt='FAILED')
                print(json.dumps({'row': row['id'], 'status': 'FAILED', 'error': repr(error)[:300],
                                  'receipt': str(receipt_path)}), flush=True)
                raise
            try:
                for token, source in dependencies.get(row['id'], {}).get('provided_by', {}).items():
                    if source == 'setup':
                        continue
                    source_path = self.out / f'{source}.json'
                    source_receipt = json.loads(source_path.read_text()) if source_path.is_file() else {}
                    if not (source_receipt.get('status') == 'PASS' or
                            (source_receipt.get('status') == 'RAN-UNVERIFIED'
                             and source_receipt.get('gates_status') == 'PASS')):
                        if pending_recovery and pending_recovery[0] == row['id']:
                            pending_recovery = None
                        raise UnmetRecovery(f'NOT RUN (setup): needs "{token}" from row {source}, which did not pass')
                    if (source_receipt.get('plan_identity') != receipt['plan_identity']
                            or 'instances_sha256' not in source_receipt
                            or source_receipt['instances_sha256'] != receipt['instances_sha256']
                            or source_receipt.get('inputs_identity') != receipt['inputs_identity']):
                        if pending_recovery and pending_recovery[0] == row['id']:
                            pending_recovery = None
                        raise UnmetRecovery(f'NOT RUN (setup): needs "{token}" from row {source}, '
                                            'whose receipt is from another packet or another Up')
                if pending_recovery and pending_recovery[0] == row['id']:
                    recovered = pending_recovery[1]
                    pending_recovery = None
                    receipt['recovery'] = {'ok': False, 'error': repr(recovered)}
                    raise UnmetRecovery(recovered)
                if (self.recovered_to != row['id'] and prior_status == 'FAILED'
                        and start_gate_of(self.plan, row) and recover_steps_of(self.plan, row) is not None):
                    self.recovered_to = None
                    try:
                        self.recover_to(row)
                    except StopRun:
                        raise
                    except Exception as recovered:
                        receipt['recovery'] = {'ok': False, 'error': repr(recovered)}
                        raise UnmetRecovery(recovered) from recovered
                session_checks = getattr(self, 'session_checks', None)
                if session_checks:
                    session_checks.before(row, receipt)
                for step in row['steps']:
                    self.execute_step(step, receipt['results'])
                if session_checks:
                    session_checks.after(row, receipt)
                status = self.passed_status(receipt)
                self.consecutive_failures, self._last_failed_row = 0, None
                if self.scales_used:
                    receipt['scale'] = self.scales_used
                if self.gate_saw_evidence and not any(self.gate_saw_evidence):
                    receipt['warnings'] = ['passed with no screen or log evidence from its gates']
                self.note(row['id'], 'pass' if status == 'PASS' else 'unverified')
                if self.capture_fixtures or self.plan.get('capture_fixtures'):
                    receipt['fixture'] = str(harness.capture_passing_row(self, row, self.out / 'fixtures' / row['id']))
                if not self.pace['first_row_done']:
                    self.pace['first_row_done'] = time.time()
                    (self.out / 'pace.json').write_text(json.dumps(self.pace) + '\n')
            except StopRun as error:
                receipt.update(status='FAILED', error=repr(error))
                early = self.apply_failure(row, receipt, error)
                if early:
                    self.stop_input(row, early['result'])
                    raise harness.EarlyStop(early['result'])
                raise
            except Exception as error:
                prerequisite = isinstance(error, UnmetRecovery)
                if prerequisite:
                    reason = str(error.failure)
                    receipt.update(status='FAILED', not_executed=True,
                                   error=reason if reason.startswith('NOT RUN (setup):') else
                                   f'not run: recovery to its start failed: {error.failure!r}')
                else:
                    receipt.update(status='FAILED', error=repr(error))
                if isinstance(error, GifRefused):
                    receipt['gif_refused'] = error.detail
                evidence = []
                if not prerequisite:
                    try:
                        evidence = self.collect_failure_evidence(row, error)
                    except StopRun:
                        raise
                    except Exception as evidence_error:  # noqa: BLE001
                        self.log({'failure_evidence_error': repr(evidence_error)})
                receipt['evidence_paths'] = evidence
                early = self.apply_failure(row, receipt, error, evidence=evidence)
                if early:
                    self.stop_input(row, early['result'])
                    raise harness.EarlyStop(early['result'])
                successor = rows[index + 1] if index + 1 < len(rows) else None
                if prerequisite and only is not None:
                    successor = next((candidate for candidate in rows[index + 1:] if candidate['id'] in only), None)
                policy = failure_policy_of(self.plan, row, successor, self.on_failure_cli)
                if not prerequisite and (isinstance(error, RecoveryFailed) or policy != 'continue' or successor is None):
                    self.stop_input(row, f'{row["id"]}: {error!r}')
                    raise
                on = (row.get('on') or self.default) if prerequisite else (self.current_on or self.default)
                if not self.game_running(on):
                    if not prerequisite:
                        receipt['recovery'] = {'ok': False, 'error': 'game is not running'}
                    self.stop_input(row, f'{row["id"]}: {error!r}')
                    raise
                if successor is None:
                    continue
                self.recovered_to = None
                recovery_key = 'next_recovery' if prerequisite else 'recovery'
                try:
                    self.recover_to(successor)
                except StopRun as recovered:
                    receipt[recovery_key] = {'to': successor['id'], 'ok': False, 'error': repr(recovered)}
                    self.stop_input(row, f'{row["id"]}: {error!r}; recovery to {successor["id"]} failed: {recovered!r}')
                    raise
                except Exception as recovered:
                    receipt[recovery_key] = {'to': successor['id'], 'ok': False, 'error': repr(recovered)}
                    if not self.game_running(successor.get('on') or self.default):
                        self.stop_input(row, f'{row["id"]}: {error!r}; recovery to {successor["id"]} failed: {recovered!r}')
                        raise
                    pending_recovery = (successor['id'], recovered)
                else:
                    receipt[recovery_key] = {'to': successor['id'], 'ok': True}
                    self.recovered_to = successor['id']
            except BaseException as error:
                receipt.update(status='FAILED', error=repr(error))
                self.stop_input(row, f'{row["id"]}: {error!r}')
                raise
            finally:
                receipt['ended'] = time.time()
                end_mark = self.session_mark('row-end', row['id'])
                if self.session is not None:
                    receipt['rec_ms'] = [start_mark.get('rec_ms') if start_mark else None,
                                         end_mark.get('rec_ms') if end_mark else None]
                if self.acquired:
                    receipt['acquired_references'] = self.acquired
                if self.row_stills_refused:
                    receipt['stills_refused'] = list(self.row_stills_refused)
                if self.row_still_errors:
                    receipt['still_errors'] = list(self.row_still_errors)
                if self.row_macro_waits:
                    receipt['macro_waits'] = list(self.row_macro_waits)
                receipt_path.write_text(json.dumps(receipt, indent=2, default=str) + '\n')
                self.record_attempt(receipt)
                self.captures = None
                for key in self.clients:
                    try:
                        self.call(key, 'input.reset')
                    except Exception:
                        pass
                print(json.dumps({'row': row['id'], 'status': receipt['status'],
                                  'seconds': round(receipt['ended'] - receipt['started'], 1),
                                  **({'stills_refused': len(self.row_stills_refused)} if self.row_stills_refused else {}),
                                  **({'still_errors': len(self.row_still_errors)} if self.row_still_errors else {}),
                                  **({'macro_waits': len(self.row_macro_waits)} if self.row_macro_waits else {}),
                                  'receipt': str(receipt_path)}), flush=True)
                if not (self.session_config() or {}).get('per_row_files') or self.session is None:
                    self.queue_judge(row['id'])  # no per-row clip file: judge the shots now
            if receipt['status'] in ('PASS', 'RAN-UNVERIFIED'):
                previous_end = row['end']
                if self.acquired:
                    # A new reference is a claim about what the screen should look like: a model looks once, then reruns.
                    print(json.dumps({'status': 'REVIEW', 'row': row['id'], 'acquired': self.acquired,
                                      'next': 'look at each new reference; if one is wrong, delete it and this row\'s '
                                              'receipt and fix the route; then run again'}), flush=True)
                    review = 'REVIEW'
                    break
        failed = any(item.get('status') == 'fail' for item in self.outcomes.values())
        if review:
            return review
        status = 'FAILED' if failed else 'DONE'
        print(json.dumps({'status': status, 'out': str(self.out),
                          'failed': sum(1 for item in self.outcomes.values() if item.get('status') == 'fail')}), flush=True)
        return status


Runner.step_handlers = {
    'play': Runner._step_play,
    'gate': Runner._step_gate,
    'shot': Runner._step_shot,
    'mark': Runner._step_mark,
    'copy': Runner._step_copy,
    'json_diff': Runner._step_json_diff,
    'ui': Runner._step_ui,
    'run': Runner._step_run,
    'call': Runner._step_call,
    'wait_ms': Runner._step_wait,
    'gif': Runner._step_gif,
    'library': Runner._step_library,
    'state_baseline': Runner._step_state_baseline,
}
step_kind.extra = tuple(Runner.step_handlers)


def record_command(mode, manifest, instances, name, on, start_gate=None, client_factory=None):
    """Record while exploring: record-start opens an Eden recording into segments/<name>.edenmacro.json; drive the
    game any way you like (step.ps1, gv.py press, the GUI); record-stop closes it and writes the segment with its
    sha256 (and optional start gate) into rows.json, ready for play steps and harvest."""
    manifest = manifest.resolve()
    plan = json.loads(manifest.read_text()) if manifest.is_file() else {'start': 'unknown', 'segments': {}, 'gates': {},
                                                                         'rows': []}
    require_instance_targets(plan, instances)
    on = on or next(iter(instances))
    client = (client_factory or default_client_factory())(instances[on]['socket'])
    path = manifest.parent / 'segments' / f'{name}.edenmacro.json'
    state_file = manifest.parent / 'segments' / f'.{name}.recording.json'
    if mode == 'record-start':
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raise SystemExit(f'{path} exists; pick a new segment name (segments are immutable once recorded)')
        reply = client.request('macro.record', {'name': name, 'path': str(path), 'player': 0, 'countdown_ms': 0})
        if not reply.get('ok'):
            raise SystemExit(f'macro.record failed: {reply}')
        state_file.write_text(json.dumps({'segment': name, 'on': on, 'started': time.time()}) + '\n')
        return {'recording': name, 'on': on, 'path': str(path), 'next': f'drive the game, then record-stop {name}'}
    client.request('input.reset', {})
    time.sleep(.12)  # one neutral frame before the recording closes
    reply = client.request('macro.stop', {})
    if not reply.get('ok') or not path.is_file():
        raise SystemExit(f'macro.stop failed or no file was saved: {reply}')
    seg = plan.setdefault('segments', {}).setdefault(name, {})
    seg.update(file=f'segments/{name}.edenmacro.json', sha256=digest(path),
               recorded=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    if start_gate:
        seg['start_gate'] = start_gate
    manifest.write_text(json.dumps(plan, indent=2) + '\n')
    state_file.unlink(missing_ok=True)
    return {'recorded': name, 'sha256': seg['sha256'], 'rows_json': str(manifest)}


def _film_duration(value):
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _native_film(capture, row_dir, started):
    if (capture.get('backend') != 'native' or capture.get('capture_status') != 0
            or not isinstance(capture.get('source'), str) or started is None):
        return None
    source = Path(capture['source'])
    probe = capture.get('film_probe')
    seconds = _film_duration(probe.get('duration')) if isinstance(probe, dict) else None
    if seconds is None or source.is_symlink() or source.resolve().parent != row_dir.resolve():
        return None
    try:
        stat = source.stat()
        if (source.is_file() and stat.st_mtime >= started and str(stat.st_size) == str(probe.get('size'))):
            return {'source': str(source.resolve()), 'backend': 'native',
                    'sha256': digest(source), 'duration_s': seconds}
    except OSError:
        pass
    return None


def _register_film_cues(names, takes, row_dir, started):
    from console_evidence import _number

    registered = {}
    if started is None:
        return registered
    for name in names:
        take = takes.get(name)
        if not isinstance(take, str) or not re.fullmatch(r'[a-z0-9_-]+', take):
            continue
        sidecar = row_dir / f'{take}-take.json'
        try:
            if sidecar.is_symlink() or sidecar.stat().st_mtime < started:
                continue
            capture = json.loads(sidecar.read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(capture, dict):
            continue
        if capture.get('backend') == 'obs':
            if (capture.get('session_row') != row_dir.name or capture.get('pending_finalization') is not True
                    or not isinstance(capture.get('source'), str) or not isinstance(capture.get('marks'), list)):
                continue
            limits = {}
            for label in ('take-start', name, 'take-end'):
                times = [mark.get('rec_ms') for mark in capture['marks']
                         if isinstance(mark, dict) and mark.get('label') == label]
                if len(times) == 1 and _number(times[0]):
                    limits[label] = times[0]
            if (len(limits) == 3 and limits['take-start'] == capture.get('started_ms')
                    and limits['take-end'] == capture.get('ended_ms')
                    and 0 <= limits['take-start'] < limits[name] < limits['take-end']):
                registered[name] = {'backend': 'obs', 'source': capture['source'], 'take': sidecar.name,
                                    'interval_ms': [limits['take-start'], limits['take-end']], 'at_ms': limits[name]}
            continue
        movie = row_dir / f'{take}-1080p-capture.mp4'
        if capture.get('source') != str(movie):
            continue
        cues = capture.get('cues_after_first_bytes')
        if not isinstance(cues, list):
            continue
        marks = [cue.get('seconds') for cue in cues if isinstance(cue, dict) and cue.get('label') == name]
        if len(marks) != 1 or type(marks[0]) not in (int, float) or not math.isfinite(marks[0]):
            continue
        if (film := _native_film(capture, row_dir, started)) and 0 <= marks[0] < film['duration_s']:
            registered[name] = {**film, 'at_s': marks[0], 'take': sidecar.name}
    return registered


def _film_source_matches(source, row, basename):
    if not isinstance(source, str) or not source:
        return False
    original = PureWindowsPath(source) if '\\' in source else Path(source)
    return original.name == basename and original.parent.name == row


def _obs_film_read(out, row, receipt, media, plan, sha):
    # Reuse the physical evidence index, including generation and split ownership.
    from console_evidence import _json_lines, _recording_index, inspect_film, marks_exceed_duration
    cfg = plan.get('session_recording') or {}
    if (not cfg.get('per_row_files') or receipt.get('clip_finalized') is not True
            or receipt.get('clip_spans_rows') or receipt.get('clip_sha256') != sha):
        raise ValueError('the OBS film is not a finalized, digest-bound recording of only this row')
    issues = []
    records = _json_lines(out / cfg.get('log', 'recording.jsonl'), issues)
    spans, films = _recording_index(records, issues)
    span = [s for s in spans.get(row, []) if s['start'].get('attempt_started') == receipt['started']]
    if issues or len(span) != 1:
        raise ValueError('the OBS film lacks an unambiguous recording span for this attempt')
    span = span[0]
    start, end = span['start'], span.get('end') or {}
    split = start.get('split') or {}
    path = receipt.get('clip_source')
    closed = films.get(path, {}).get('clip_event') or {}
    base = receipt.get('clip_rec_ms_base')
    marks = receipt.get('rec_ms')
    if (not span.get('uninterrupted') or span['path'] != path
            or split.get('ok') is not True or split.get('late_paths')
            or split.get('file') != path or split.get('file_rec_ms') != base
            or closed.get('finalized') is not True or closed.get('row') != row or closed.get('rows') != [row]
            or closed.get('file_rec_ms') != base or closed.get('sha256') != sha
            or not _film_source_matches(closed.get('clip'), row, media.name)
            or start.get('active') is not True or end.get('active') is not True
            or marks != [start.get('rec_ms'), end.get('rec_ms')]
            or not isinstance(base, (int, float)) or not math.isfinite(base)
            or not all(isinstance(t, (int, float)) and math.isfinite(t) for t in (marks or []))
            or not 0 <= base == marks[0] < marks[1]):
        raise ValueError('the OBS film does not match the closed file and active row marks')
    probe = inspect_film(media)
    if not probe.get('readable') or probe.get('sha256') != sha:
        raise ValueError('the original OBS film failed media inspection')
    end_s = (marks[1] - base) / 1000
    if marks_exceed_duration(end_s, probe['duration_s']):
        raise ValueError('the OBS row marks exceed the original film duration')
    return min(probe['duration_s'], end_s)


def _record_film(manifest, plan, out, row, receipt, media, times, *, registered=None):
    from console_evidence import _json_lines, _number
    manifest_sha = digest(manifest)
    if (receipt.get('id') != row or receipt.get('manifest_sha256') != manifest_sha
            or not isinstance(receipt.get('instances_sha256'), str)
            or not re.fullmatch('[0-9a-f]{64}', receipt['instances_sha256'])
            or not _number(receipt.get('started')) or receipt.get('not_executed')):
        raise ValueError('the film receipt is not from this row, manifest and run instance')
    issues = []
    attempts = [item for item in _json_lines(out / 'attempts.jsonl', issues) if item.get('id') == row]
    if (issues or not attempts or attempts[-1].get('started') != receipt['started']
            or attempts[-1].get('manifest_sha256') != manifest_sha
            or attempts[-1].get('status') != 'RAN-UNVERIFIED'):
        raise ValueError('the film receipt does not match the current raw row attempt')
    row_path = out / row
    row_dir = row_path.resolve()
    if (row_path.is_symlink() or row_dir.parent != out.resolve() or media.is_symlink() or not media.is_file()
            or media.resolve().parent != row_dir or media.suffix.casefold() != '.mp4'):
        raise ValueError('the original MP4 must be a file directly inside its own row folder')
    media = media.resolve()
    results = [item for item in receipt.get('results', []) if isinstance(item, dict)]
    originals = [registered] if registered is not None else [step.get('film') for step in results]
    matching = [item for item in originals if isinstance(item, dict) and item.get('backend') == 'native'
                and _film_source_matches(item.get('source'), row, media.name)]
    obs = registered is None and _film_source_matches(receipt.get('clip'), row, media.name)
    if not matching and not obs:
        for step in results:
            value = step.get('value')
            legacy = value.get('capture') if isinstance(value, dict) else None
            if (isinstance(legacy, dict) and legacy.get('backend') == 'native'
                    and _film_source_matches(legacy.get('source'), row, media.name)):
                raise ValueError('the historical native receipt lists this film but has no original film SHA256')
    if len(matching) + int(obs) != 1:
        raise ValueError('the film is not registered unambiguously in this row receipt')
    registered_sha = receipt.get('clip_sha256') if obs else matching[0].get('sha256')
    if not isinstance(registered_sha, str) or not re.fullmatch('[0-9a-f]{64}', registered_sha):
        raise ValueError('the row receipt has no original film SHA256')
    sha = digest(media)
    if sha != registered_sha:
        raise ValueError('the film bytes differ from the original recorded for this row')
    seconds = (_obs_film_read(out, row, receipt, media, plan, sha) if obs
               else _film_duration(matching[0].get('duration_s')))
    if seconds is None or any(not 0 <= t < seconds for t in times):
        raise ValueError('each time must be within the original recorded row film')
    return {'film': media.name, 'film_sha256': sha, 'at_s': times,
            'media_backend': 'obs' if obs else 'native'}


def _native_film_cue(all_cues, row, media, times):
    matches = [(name, item) for name, item in all_cues if item.get('backend') == 'native'
               and _film_source_matches(item.get('source'), row, media.name)]
    if len(matches) != 1:
        raise ValueError('the movie must belong to exactly one registered film cue')
    name, registered = matches[0]
    if (sum(item.get('sha256') == registered.get('sha256') for _, item in all_cues) != 1
            or sum(other == name for other, _ in all_cues) != 1):
        raise ValueError('each film cue must have its own original movie')
    if times != [registered.get('at_s')]:
        raise ValueError('use the single registered time for this pending film cue')
    return name, registered


def _record_film_cue(manifest, plan, out, row, receipt, media, times, blockers):
    from console_evidence import registered_film_cues, obs_cue_intervals
    from film import extract_still

    all_cues = registered_film_cues(receipt)
    if _film_source_matches(receipt.get('clip'), row, media.name):
        read = _record_film(manifest, plan, out, row, receipt, media, times)
        names = next(entry['visual_film_cues'] for entry in plan['rows'] if entry.get('id') == row)
        intervals = obs_cue_intervals(receipt, names)
        base = receipt['clip_rec_ms_base']
        matches = [(name, interval) for name, interval in intervals.items()
                   if times == [(interval['at_ms'] - base) / 1000]]
        if len(matches) != 1:
            raise ValueError('use the single registered time for a loss inside its own OBS interval')
        name, registered = matches[0]
        read.update(film_interval_ms=registered['interval_ms'], film_mark_ms=registered['at_ms'])
    else:
        name, registered = _native_film_cue(all_cues, row, media, times)
        read = _record_film(manifest, plan, out, row, receipt, media, times, registered=registered)
    pending = [item for item in blockers if item.get('film_cue') == name]
    if len(pending) != 1:
        raise ValueError('use the single registered time for this pending film cue')
    previous_reads = (receipt.get('visual_reads') or []) + [receipt.get('visual_read')]
    earlier_stills = set()
    for earlier in previous_reads:
        if not isinstance(earlier, dict) or not earlier.get('film_cue'):
            continue
        folder = (out / row).resolve()
        original = folder / earlier['film']
        still = Path(earlier['still'])
        try:
            if (original.parent != folder or still.parent.resolve() != folder or original.is_symlink()
                    or still.is_symlink() or digest(original) != earlier['film_sha256']
                    or digest(still) != earlier['still_sha256']):
                raise ValueError('an earlier film cue has lost its original movie or still')
        except OSError as error:
            raise ValueError('an earlier film cue has lost its original movie or still') from error
        earlier_stills.add(earlier['still_sha256'])
    path = None
    try:
        with tempfile.NamedTemporaryFile(prefix=f'{name}-', suffix='.png', dir=out / row, delete=False) as f:
            path = Path(f.name)
            f.write(extract_still(media, times[0]))
        previews = {}
        if issue := judge_queue.image_issue(path, previews=previews):
            raise ValueError(f'the film still is not usable evidence: {issue}')
        preview = previews.get(str(path))
        if preview and all(low == high for low, high in preview.getextrema()):
            raise ValueError('the film still has no visible picture detail at this cue')
        if digest(media) != read['film_sha256']:
            raise ValueError('the original film changed while extracting the still')
        still_sha = digest(path)
        if still_sha in earlier_stills:
            raise ValueError('each film cue must have its own picture')
        read.update(film_cue=name, take=registered['take'], still=str(path.resolve()), still_sha256=still_sha)
    except (OSError, ValueError, RuntimeError) as error:
        if path is not None:
            path.unlink(missing_ok=True)
        raise ValueError(str(error)) from error
    return read, pending


def record_read(manifest, out, row_id, reader, verdict, text, still=None, capture=None, *, film=None, at=None):
    plan = json.loads(manifest.read_text())
    if isinstance(plan.get('judge'), dict) and plan['judge'].get('cmd'):
        raise ValueError('the plan has a judge')
    if not row_id or ',' in row_id or not any(row.get('id') == row_id for row in plan.get('rows', [])):
        raise ValueError('record-read needs exactly one row from the plan')
    if not text or not text.strip():
        raise ValueError('record-read needs non-empty text')
    if not isinstance(reader, str) or not reader.strip() or verdict not in ('PASS', 'FAIL'):
        raise ValueError('record-read needs a reader and PASS or FAIL')
    if (still is None) == (film is None) or (film is not None and capture is not None):
        raise ValueError('select either --still [--capture] or --film --at')
    if film is not None:
        if (not at or len(at) > 3 or any(type(t) not in (int, float) or not math.isfinite(t) for t in at)
                or '\n' in text or '\r' in text):
            raise ValueError('film grades need one to three finite times in seconds and a one-line observation')
    elif at is not None:
        raise ValueError('--at is only for --film')
    path = out / f'{row_id}.json'
    if not path.is_file():
        raise ValueError('the row receipt does not exist')
    read = {'state': 'read', 'reader': reader, 'verdict': verdict, 'text': text,
            'utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    if still is not None:
        still = still.resolve()
        row_dir = (out / row_id).resolve()
        if row_dir.parent != out.resolve() or not still.is_file() or row_dir not in still.parents:
            raise ValueError('the still must exist inside the row folder')
        read.update(still=str(still), still_sha256=digest(still))

    def update(receipt):
        if receipt.get('gates_status') != 'PASS' or receipt.get('status') != 'RAN-UNVERIFIED':
            raise ValueError('the receipt is not a pending visual read with passing gates')
        blockers = receipt.get('blockers') or []
        visual = [blocker for blocker in blockers if blocker.get('kind') == 'visual']
        if not visual:
            kinds = ', '.join(blocker.get('kind', '?') for blocker in blockers) or 'none'
            raise ValueError(f'the row has no pending visual read (blockers: {kinds})')
        if film is not None:
            if any('capture' in item for item in visual):
                raise ValueError('this row requires its declared still capture')
            if any('film_cue' in item for item in visual):
                proof, cleared = _record_film_cue(manifest, plan, out, row_id, receipt, film, list(at), visual)
                read.update(proof)
            else:
                read.update(_record_film(manifest, plan, out, row_id, receipt, film, list(at)))
                cleared = visual
            receipt.setdefault('raw_status', receipt['status'])
            receipt.setdefault('raw_status_reason', receipt.get('status_reason'))
        else:
            if any('film_cue' in item for item in visual):
                raise ValueError('this row requires a still from each registered film cue')
            cleared = read_still(receipt, visual)
        previous = receipt.get('visual_read')
        history = list(receipt.get('visual_reads') or [])
        if previous is not None:
            history.append(previous)
        receipt.update(visual_read=read, visual_reads=history)
        if verdict == 'FAIL':
            receipt.update(status='FAILED', status_reason=f'visual read by {reader}: {text}', review=False)
            return
        receipt['cleared'] = list(receipt.get('cleared') or []) + [
            {**blocker, 'reader': reader, 'utc': read['utc']} for blocker in cleared]
        remaining = [blocker for blocker in blockers if blocker not in cleared]
        receipt['blockers'] = remaining
        if remaining:
            nonvisual = next((item for item in remaining if item['kind'] != 'visual'), None)
            receipt.update(status='RAN-UNVERIFIED', review=True,
                           review_kind='unverified' if nonvisual else 'visual',
                           status_reason=(nonvisual or remaining[0])['text'])
        else:
            receipt.update(status='PASS', status_reason=f'visual read by {reader}: {text}', review=False)
            receipt.pop('review_kind', None)

    def read_still(receipt, visual):
        names = {row.get('id') for row in plan.get('rows', [])}
        captures = []
        for candidate in sorted(out.glob('*.json')):
            if candidate.stem not in names:
                continue
            try:
                source = json.loads(candidate.read_text())
            except (OSError, ValueError):
                continue
            if (not isinstance(source, dict) or source.get('id') != candidate.stem
                    or not isinstance(receipt.get('plan_identity'), str)
                    or source.get('plan_identity') != receipt['plan_identity']
                    or 'instances_sha256' not in receipt or 'instances_sha256' not in source
                    or source['instances_sha256'] != receipt['instances_sha256']):
                continue
            if (candidate.stem != row_id
                    and ('inputs_identity' not in receipt or 'inputs_identity' not in source
                         or source['inputs_identity'] != receipt['inputs_identity'])):
                continue
            for item in source.get('captures') or []:
                if (isinstance(item, dict) and all(key in item for key in ('name', 'file', 'sha256', 'utc', 'status'))
                        and isinstance(item['file'], str) and item['file'] and Path(item['file']).name == item['file']):
                    captures.append({'row': candidate.stem, **{key: item[key]
                                                              for key in ('name', 'file', 'sha256', 'utc', 'status')},
                                     **({'fresh': item['fresh']} if 'fresh' in item else {})})
        own = [item for item in captures if item['row'] == row_id and still.parent == row_dir
               and item['file'] == still.name]
        if own:
            if capture is not None and capture != f"{own[0]['row']}:{own[0]['file']}":
                raise ValueError("--capture names another capture than the still's own path")
            if len(own) != 1:
                matches = ', '.join(f"{item['row']}/{item['file']}" for item in own)
                raise ValueError(f'the still matches {len(own)} captures ({matches}); name one with --capture <row>:<file>')
            selected = own[0]
            if selected['sha256'] != read['still_sha256']:
                raise ValueError(f"the still's bytes differ from the capture recorded for {row_id}/{still.name}")
        elif capture is not None:
            declared = [item for item in captures if f"{item['row']}:{item['file']}" == capture
                        and item['sha256'] == read['still_sha256']]
            if len(declared) != 1:
                raise ValueError(f'--capture {capture} is not a capture of this run with these bytes')
            selected = declared[0]
        else:
            matches = [item for item in captures if item['sha256'] == read['still_sha256']]
            if not matches:
                raise ValueError('the still is not a capture recorded by the runner in this run')
            if len(matches) != 1:
                labels = ', '.join(f"{item['row']}/{item['file']}" for item in matches)
                raise ValueError(f'the still matches {len(matches)} captures ({labels}); name one with --capture <row>:<file>')
            selected = matches[0]
        if not still_fresh.usable(selected.get('fresh')):
            raise ValueError(f"the capture {selected['row']}/{selected['file']} is not usable evidence: "
                             f"{still_fresh.evidence_issue(selected.get('fresh'))}")
        issue = judge_queue.image_issue(still)
        if issue is not None:
            raise ValueError(f"the capture {selected['row']}/{selected['file']} is not usable evidence: "
                             f"still file is {issue}")
        named = [item for item in visual if 'capture' in item]
        if selected['row'] != row_id:
            source = f"{selected['row']}:{selected['name']}"
            cleared = [item for item in named if item.get('reuse_from') == source]
            if capture is None or len(cleared) != 1:
                raise ValueError('cross-row evidence requires --capture and a declared source for one pending clause')
        else:
            matched = [item for item in named if item['capture'] == selected['name']]
            if named and not matched:
                raise ValueError('the still does not match a pending named capture of this row')
            cleared = [item for item in visual if 'capture' not in item] + matched
        read['capture'] = selected
        return cleared

    return judge_queue.merge_receipt(path, update)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=('dry-run', 'up-check', 'run', 'replay', 'self-test', 'capture-fixture', 'record-read',
                                         'record-start', 'record-stop'))
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--instances', type=Path, help='instances.json written at Up (run mode)')
    parser.add_argument('--out', type=Path, help='output folder (default: <manifest folder>/out)')
    parser.add_argument('--fixture', type=Path, help='replay: directory containing fixture.json')
    parser.add_argument('--eden-peer', type=Path, help='run a paired rehearsal with a booked remote Eden host')
    parser.add_argument('--manual-guest-authorization', type=Path,
                        help='run: explicit operator authorization JSON for this owned Eden visit')
    parser.add_argument('--fixture-session', type=Path, help='run: baseline the owned Eden profile before load and verify declared cold pairs')
    parser.add_argument('--capture-fixtures', action='store_true',
                        help='save an offline fixture for each passing row')
    parser.add_argument('--rows', '--only', dest='rows',
                        help='comma-separated row ids, "failed" (receipt FAILED) or "failing" (FAILED or '
                             'RAN-UNVERIFIED: the FAILING.md / rerun.json list)')
    parser.add_argument('--on-failure', choices=('continue', 'stop'),
                        help='override the plan/row on_failure policy for this run')
    parser.add_argument('--pace-minutes', type=float, default=15)
    parser.add_argument('--segment', help='record-start/record-stop: the segment name')
    parser.add_argument('--on', help='record-start/record-stop: the instance key (default: the first)')
    parser.add_argument('--start-gate', help='record-stop: the gate that checks the segment\'s start screen')
    parser.add_argument('--reader', help='record-read: who reviewed the picture')
    parser.add_argument('--verdict', choices=('PASS', 'FAIL'), help='record-read: visual verdict')
    parser.add_argument('--text', help='record-read: a one-line picture observation')
    media = parser.add_mutually_exclusive_group()
    media.add_argument('--still', type=Path, help='record-read: still under the row folder')
    media.add_argument('--film', type=Path, help='record-read: original registered MP4 under the row folder')
    parser.add_argument('--at', type=float, action='append',
                        help='record-read: elapsed seconds in the original film (up to three)')
    parser.add_argument('--capture', help='record-read: source still as <row>:<file>')
    args = parser.parse_args(argv)
    if args.mode == 'record-read':
        if not args.rows or not args.reader or not args.verdict or args.text is None or not (args.still or args.film):
            parser.error('record-read needs --rows, --reader, --verdict, --text and --still or --film --at')
        manifest = args.manifest.resolve()
        out = (args.out or manifest.parent / 'out').resolve()
        try:
            result = record_read(manifest, out, args.rows, args.reader, args.verdict, args.text,
                                 args.still, args.capture, film=args.film, at=args.at)
        except (OSError, ValueError) as error:
            print(f'record-read: {error}', file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2))
        return 0
    if args.mode in ('record-start', 'record-stop'):
        if not (args.instances and args.segment):
            parser.error(f'{args.mode} needs --instances and --segment')
        print(json.dumps(record_command(args.mode, args.manifest, json.loads(args.instances.read_text()),
                                        args.segment, args.on, args.start_gate)))
        return 0
    manifest = args.manifest.resolve()
    config = None
    plan = json.loads(manifest.read_bytes())
    external = parity_admission.is_external_release(plan)
    if external and args.instances:
        try:
            require_instance_targets(plan, json.loads(args.instances.read_bytes()))
            if args.mode in ('run', 'self-test', 'capture-fixture'):
                config = json.loads((args.instances.resolve().parent.parent / 'config.json').read_bytes())
        except (ValueError, OSError) as error:
            print(f'external release instance admission: {error}', file=sys.stderr)
            return 1
    managed_dry_run = (external and args.mode == 'dry-run' and manifest.parent.name == 'rows'
                       and (manifest.parent.parent / 'config.json').is_file())
    if managed_dry_run or args.mode in ('up-check', 'run', 'self-test', 'capture-fixture'):
        report = up_check(manifest, config)
    else:
        report = dry_run(manifest)
    out = (args.out or manifest.parent / 'out').resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / 'dry-run.json').write_text(json.dumps(report, indent=2) + '\n')
    receipt = {**report.get('packet_gate', {}), 'manifest': str(manifest),
               'manifest_sha256': report.get('manifest_sha256'), 'runner_sha256': digest(Path(__file__)),
               'utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    (out / 'packet-gate.json').write_text(json.dumps(receipt, indent=2) + '\n')
    if args.mode == 'replay':
        if report['errors']:
            print(json.dumps(report, indent=2))
            return 1
        if not args.fixture:
            parser.error('replay needs --fixture')
        result = harness.replay_fixture(manifest, args.fixture, out / 'replay', Runner)
        for line in result.get('lines') or []:
            print(line, file=sys.stderr)
        print(json.dumps(result, indent=2))
        return 0 if result.get('ok') else 1
    if args.mode in ('dry-run', 'up-check') or report['errors']:
        print(json.dumps(report, indent=2))
        return 1 if report['errors'] else 0
    if not args.instances:
        parser.error(f'{args.mode} needs --instances')
    if (args.mode == 'run' and sys.platform.startswith('linux') and args.instances.name == 'instances.json'
            and args.instances.parent.name == 'state' and args.instances.with_name('lifecycle.json').is_file()):
        import eden_private_display
        for seat in [args.on] if args.on else json.loads(args.instances.read_bytes()):
            eden_private_display.admit_fixture(args.instances, seat)
    instances_bytes = args.instances.read_bytes()
    instances = json.loads(instances_bytes)
    instances_sha256 = hashlib.sha256(instances_bytes).hexdigest()
    # The lifecycle supplies state/instances.json on Eden. The physical rig owns instances.json in its root.
    boot_directory = None
    instance_dir = args.instances.resolve().parent
    if any(entry.get("hardware") for entry in instances.values()):
        boot_directory = instance_dir
    elif instance_dir.name == "state":
        boot_directory = instance_dir.parent
    if args.mode == 'self-test':
        result = Runner(manifest, instances, out, args.pace_minutes, instances_sha256=instances_sha256, boot_directory=boot_directory).self_test()
        (out / 'self-test.json').write_text(json.dumps(result, indent=2) + '\n')
        for line in result.get('lines') or []:
            print(line, file=sys.stderr)
        print(json.dumps(result, indent=2))
        return 0 if result.get('ok') else 1
    only = None
    if args.rows in ('failed', 'failing'):
        wanted = ('FAILED',) if args.rows == 'failed' else ('FAILED', 'RAN-UNVERIFIED')
        only = set()
        for row in json.loads(manifest.read_text()).get('rows', []):
            receipt = out / f'{row["id"]}.json'
            if receipt.is_file() and json.loads(receipt.read_text()).get('status') in wanted:
                only.add(row['id'])
    elif args.rows:
        only = set(args.rows.split(','))
    peer = None
    try:
        import ldn_admission
        active_rows = [row for row in expand_library(json.loads(manifest.read_bytes()))["rows"]
                       if only is None or row["id"] in only]
        manual_pick = ldn_admission.pick_requires_authorization(active_rows)
        if manual_pick != (args.manual_guest_authorization is not None):
            raise ValueError("selected hand-driven Join requires its run-start --manual-guest-authorization")
        manual_authorization = None
        if manual_pick:
            if (args.mode != "run" or not args.eden_peer or args.instances.name != "instances.json"
                    or args.instances.parent.name != "state" or args.instances.parent.parent / "out" != out
                    or args.on_failure == "continue"):
                raise ValueError("manual guest authorization requires the canonical owned paired Eden run and stop-on-failure")
            manual_authorization = ldn_admission.bind_manual_pick_authorization(
                json.loads(args.manual_guest_authorization.read_bytes()), args.instances.parent.parent)
        factory = None
        if args.eden_peer:
            import console_peer
            config = json.loads(args.eden_peer.read_bytes())
            if (set(instances) != {"sw"} or instances["sw"].get("hardware")
                    or str(instances["sw"]["socket"]).startswith(SWITCH_SCHEMES)):
                raise ValueError("--eden-peer requires one owned Eden guest with instance key sw")
            target = json.loads(manifest.read_bytes())["target"]
            if (config["plugin_sha256"] != target["plugin"]["nro_sha256"]
                    or config["bridge_sha256"] != target["bridge_sha256"]):
                raise ValueError("the guest and peer TrainingRooms or bridge pins differ")
            peer = console_peer.Peer(config, out / "peer", guest_run=args.instances.parent.parent)
            peer.start()
            local = default_client_factory()
            instances = {**instances, "peer": {"socket":peer.endpoint,"managed_peer":True,"screenshot_target":"screen"}}
            def factory(endpoint):
                return peer if endpoint == peer.endpoint else local(endpoint)
        tool = Runner(manifest, instances, out, args.pace_minutes, on_failure=args.on_failure,
                      client_factory=factory, instances_sha256=instances_sha256, boot_directory=boot_directory)
        if peer:
            peer.attach(tool)
        if manual_authorization:
            tool.ldn_manual_authorization = manual_authorization
        tool.capture_fixtures = bool(args.capture_fixtures or args.mode == 'capture-fixture')
        if args.fixture_session:
            import eden_checkout
            local_seats = [key for key, value in instances.items() if not value.get("managed_peer")]
            if not args.on and len(local_seats) != 1:
                parser.error("--fixture-session needs --on for multiple local guests")
            instance = args.on or local_seats[0]
            if instance not in local_seats:
                parser.error("a remote peer has its own fixture checkout")
            eden_checkout.bind(tool, args.fixture_session, args.instances, instance)
        result = tool.run(only)
        if result == 'REVIEW':
            return 4
        if result == 'FAILED':
            return 3
    except harness.EarlyStop as stop:
        print(json.dumps({'status': 'EARLY-STOP', 'result': str(stop), 'probable_shared_cause': True}), flush=True)
        return 5
    except StopRun as stop:
        print(json.dumps({'status': 'STOPPED', 'reason': str(stop)}), flush=True)
        return 2
    except Exception as error:
        print(json.dumps({'status': 'FAILED', 'error': repr(error), 'stop_input': str(out / 'STOP-INPUT')}), flush=True)
        return 3
    finally:
        if peer is not None:
            peer.finish()
    return 0


if __name__ == '__main__':
    sys.exit(main())
