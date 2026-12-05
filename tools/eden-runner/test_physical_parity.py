"""The archive fixtures contain actual receipt fields; synthesized wire data tests rejected boundaries."""
import base64
import hashlib
import io
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import film
import physical_bridge
import switch_hw

HERE = Path(__file__).parent
ARCHIVE = json.loads((HERE / 'fixtures/physical-parity/archived.json').read_text())
RUN1 = (HERE / 'fixtures/bridge-on/stub-on-yoga-e-run1/bridge.log').read_text().splitlines()
BOOT = '0x1dc637526fb29a71'
CONTRACT = {'expected_tr': '0.2.0-rc.15', 'required_guards': 0x7ffffff, 'expected_port': 6980}
DATA = b'{"settings":"original"}'
HASH = hashlib.sha256(DATA).hexdigest()


class Wire:
    """Replies are released by their request, never prefilled from a prior connection."""
    def __init__(self, restore=None, hello=RUN1[1], files=None):
        self.raw = (hello + '\n').encode()
        self.files = {'settings.json': DATA} if files is None else files
        self.restore = restore
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def settimeout(self, seconds):
        pass

    def recv(self, size):
        part, self.raw = self.raw[:91], self.raw[91:]
        return part

    def sendall(self, data):
        request = data.decode().strip()
        self.sent.append(request)
        if request == 'providers':
            lines = RUN1[150:151]
        elif request == 'state ssbu.ui':
            lines = RUN1[151:199]
        elif request == 'state tr.menu':
            payload = ['schema=tr.menu/1', 'open=0']
            crc = zlib.crc32('\n'.join(payload).encode())
            lines = [f'[Bridge] state begin name=tr.menu schema=tr.menu/1 rev=1 boot={BOOT} lines=2 filtered=0',
                     '[Bridge] state.0 ' + payload[0], '[Bridge] state.1 ' + payload[1],
                     f'[Bridge] state end name=tr.menu rev=1 crc={crc:08x}']
        elif request == 'restore':
            lines = [self.restore]
        elif request.startswith('file '):
            name = request.removeprefix('file ')
            body = self.files.get(name, 'No such file or directory (os error 2)')
            if isinstance(body, str):
                lines = [f'[Bridge] req file result=error reason=read name={name} error={body} frame=1 wall=2']
            else:
                digest = hashlib.sha256(body).hexdigest()
                lines = [f'[Bridge] file_data name={name} seq=0 b64=' + base64.b64encode(body).decode(),
                         f'[Bridge] file_end name={name} bytes={len(body)} sha256={digest} result=ok']
        elif request == 'backup':
            lines = ['[Bridge] req backup result=ok files=1 bytes=23 frame=2 wall=2']
        else:
            raise AssertionError(request)
        self.raw += ('\n'.join(lines) + '\n').encode()


class PhysicalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name)
        self.journal = {'physical_identity': {'boot': BOOT}, 'bridge_contract': CONTRACT,
                        'original_hashes': {'settings.json': HASH}, 'fixture_state': 'owned',
                        'bridge_host': 'hw:6980'}

    def test_down_retires_capture_launched_before_pid_was_journaled(self):
        import os
        import sys
        claim = self.run / "claim.json"
        parent = self.run / "session"
        run = parent / "boot-2"
        run.mkdir(parents=True)
        journal = self.journal | {
            "owner": "test owner", "device": "test pad", "claim": str(claim),
            "claim_since": "current", "session_root": str(parent), "session_managed": True,
            "fixture_state": "read_only", "log": str(run / "skyline.log"),
            "bridge_capture_script": str(parent / "pinned-controller" / "switch_hw.py"),
        }
        claim.write_text(json.dumps({"owner": journal["owner"], "device": journal["device"],
                                     "run": str(parent), "since": "current"}))
        (run / "journal.json").write_text(json.dumps(journal))
        script = journal["bridge_capture_script"]
        argv = [sys.executable, "-I", script, "capture-bridge", str(run),
                "--bridge-host", journal["bridge_host"], "--physical-boot", BOOT, "--console", journal["log"]]
        processes = {
            70: argv,
            81: [str(parent / "boot-3") if item == str(run) else item for item in argv],
            82: ["0x1" if item == BOOT else item for item in argv],
        }
        closed = []

        def terminate(fd, sig):
            self.assertEqual((fd, sig), (test_fd, switch_hw.signal.SIGTERM))
            closed.append(processes.pop(70))

        test_fd = os.open(os.devnull, os.O_RDONLY)
        self.addCleanup(lambda: os.path.exists(f"/proc/self/fd/{test_fd}") and os.close(test_fd))
        with (patch.object(switch_hw, "CLAIM", claim),
              patch.object(switch_hw, "_client") as control,
              patch.object(switch_hw.host_os, "process_commands", side_effect=lambda: list(processes.items())),
              patch.object(switch_hw.os, "pidfd_open", return_value=test_fd) as pidfd,
              patch.object(switch_hw.signal, "pidfd_send_signal", side_effect=terminate)):
            control.return_value.request.return_value = {"ok": True}
            switch_hw.down(run)
        pidfd.assert_called_once_with(70)
        self.assertEqual(closed, [argv])
        self.assertEqual(set(processes), {81, 82})
        self.assertTrue(claim.exists(), "hardware boundary keeps the outer session claim")

    def test_windows_capture_stop_is_scoped_and_cooperative(self):
        import subprocess
        claim = self.run / 'claim.json'
        run = self.run / 'rig'
        run.mkdir()
        journal = self.journal | {'session_root': str(run), 'session_managed': True,
                                 'owner': 'operator', 'device': 'COM12', 'claim': str(claim),
                                 'claim_since': 'birth', 'fixture_state': 'read_only',
                                 'log': str(run / 'skyline.log')}
        claim.write_text(json.dumps({'owner': 'operator', 'device': 'COM12', 'run': str(run), 'since': 'birth'}))
        argv = switch_hw.bridge_capture_command(run, journal)
        expected = subprocess.list2cmdline(argv)
        neighbor = subprocess.list2cmdline([str(run / 'foreign') if item == str(run) else item for item in argv])
        marker = run / 'bridge.stop'

        def running():
            return [(92, neighbor)] if marker.is_file() else [(91, expected), (92, neighbor)]

        with (patch.object(switch_hw, 'CLAIM', claim),
              patch.object(switch_hw.host_os, 'WINDOWS', True),
              patch.object(switch_hw.host_os, 'process_commands', side_effect=running),
              patch.object(switch_hw.os, 'kill') as kill):
            self.assertEqual(switch_hw.retire_session_bridge(run, journal), [91])
            kill.assert_not_called()
        self.assertTrue(marker.is_file())
        self.assertEqual(running(), [(92, neighbor)])
        self.assertTrue(claim.is_file())

    def test_identity_and_chunked_reads(self):
        wire = Wire()
        session = physical_bridge.Session(wire)
        receipt = session.identity(**CONTRACT, cold=True)
        self.assertEqual(receipt['providers']['ssbu.ui']['rev'], 1195)
        self.assertEqual(session.file_hash('settings.json'), HASH)
        self.assertEqual(wire.sent, ['providers', 'state ssbu.ui', 'state tr.menu', 'file settings.json'])

    def test_foreign_boot_wrong_semver_and_inadequate_guards_refuse_before_reads(self):
        for bad in (RUN1[1].replace(BOOT, '0x1111111111111111'), RUN1[1].replace('tr=0.2.', 'tr=0.3.'),
                    RUN1[1].replace('0x7ffffff', '0x1')):
            wire = Wire(hello=bad)
            with self.assertRaises(RuntimeError):
                physical_bridge.Session(wire).identity(**CONTRACT, expected_boot=BOOT)
            self.assertEqual(wire.sent, [])

    def test_provider_await_crosses_the_spool_without_forwarding_fixture_ownership(self):
        switch_hw.bridge_v2(self.run, 'await tr.menu since=12 timeout=20000 open=1', 'restore', 'await off')
        self.assertEqual(switch_hw.spool_requests(self.run / 'bridge'),
                         [b'await tr.menu since=12 timeout=20000 open=1', b'await off'])

    def test_read_only_capture_reconnects_after_partial_settings_reply(self):
        class ReconnectWire(Wire):
            closed = False

            def sendall(self, data):
                if data.startswith(b'events on\n'):
                    return
                super().sendall(data)
                if self is interrupted and data == b'file settings.json\n':
                    self.raw = self.raw[:self.raw.index(b'[Bridge] file_end')]

            def close(self):
                self.closed = True

        interrupted, replacement = ReconnectWire(), ReconnectWire()
        wires = iter((interrupted, replacement))
        self.journal['fixture_state'] = 'read_only'
        (self.run / 'journal.json').write_text(json.dumps(self.journal))
        switch_hw.capture_bridge(self.run, 'hw', 6980, self.run / 'console.log',
                                 stop=lambda: replacement.closed, connect=lambda *a, **kw: next(wires),
                                 retry_s=0, max_backoff_s=0, physical_boot=BOOT)

        self.assertEqual((self.run / 'bridge/settings.json').read_bytes(), DATA)
        log = (self.run / 'bridge.log').read_text()
        self.assertIn('reconnect same_boot=1', log)
        self.assertIn('result=ok mirrored=true', log)

    def test_file_mirror_discards_chunks_at_a_new_stream_or_transfer(self):
        partial = b'[Bridge] file_data name=probe.json seq=0 b64=b2xk'
        for boundary, body in (('hello', b''), ('restart', b'new')):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as directory:
                run = Path(directory)
                log = io.BytesIO()
                mirror = switch_hw.BridgeMirror(run, [log])
                mirror.line(RUN1[1].encode())
                mirror.line(partial)
                if boundary == 'hello':
                    mirror.line(RUN1[1].encode())
                else:
                    mirror.line(b'[Bridge] file_data name=probe.json seq=0 b64=' + base64.b64encode(body))
                digest = hashlib.sha256(body).hexdigest().encode()
                mirror.line(b'[Bridge] file_end name=probe.json bytes=%d sha256=%s result=ok' % (len(body), digest))
                self.assertIn(b'result=ok mirrored=true', log.getvalue())
                self.assertEqual((run / 'bridge/files/probe.json').read_bytes(), body)

    def test_cold_chord_needs_fresh_install_and_fresh_matching_still(self):
        from PIL import Image
        ref = self.run / 'prompt.png'
        Image.new('RGB', (8, 8), (160, 44, 83)).save(ref)
        gate = {'reference': str(ref), 'sha256': hashlib.sha256(ref.read_bytes()).hexdigest(), 'frame': [8, 8],
                'roi': [0, 0, 8, 8], 'tolerance': 2}
        log = self.run / 'skyline.log'
        log.write_text('plugin=ssbu-hw-bridge/0.1.0 toggle=off reason=boot_default fixture=closed result=installed\\n')
        client = Mock()
        client.request.return_value = {'ok': True}
        with patch.object(physical_bridge.time, 'sleep'):
            with self.assertRaises(RuntimeError):
                physical_bridge.cold_chord(client, log, log.stat().st_size, self.run, gate, cap=.01)
            self.assertFalse(client.request.called)
            (self.run / 'cold-title.png').write_bytes(ref.read_bytes())
            with self.assertRaises(RuntimeError):
                physical_bridge.cold_chord(client, log, 0, self.run, gate, cap=.01)
            self.assertTrue(all(call.args[0] == 'ui.screenshot' for call in client.request.call_args_list))
            def request(method, params):
                if method == 'ui.screenshot':
                    Path(params['path']).write_bytes(ref.read_bytes())
                return {'ok': True}
            client.request.side_effect = request
            physical_bridge.cold_chord(client, log, 0, self.run, gate, cap=2)
        buttons = [c.args[1]['button'] for c in client.request.call_args_list if c.args[0] == 'input.button']
        self.assertEqual(buttons, ['lstick', 'rstick', 'zl', 'zr'])
        self.assertEqual(client.request.call_args_list[-1].args, ('input.reset', {}))

    def test_restore_without_fresh_identity_never_sends_restore(self):
        wire = Wire(hello=RUN1[1].replace(BOOT, '0x1111111111111111'))
        result = switch_hw.restore_fixture(self.run, self.journal, connect=lambda *a, **kw: wire)
        self.assertFalse(result['ok'])
        self.assertEqual(wire.sent, [])

    def test_hw_smoke_b_preserves_pending_restore_then_verifies_independent_bytes(self):
        for label, ok in [('vs_restore', False), ('training_restore', True)]:
            wire = Wire(ARCHIVE[label])
            receipt = switch_hw.restore_fixture(self.run, self.journal, connect=lambda *a, **kw: wire)
            self.assertEqual(receipt['ok'], ok)
            if ok:
                self.assertEqual(receipt['hashes'], {'settings.json': HASH})
            else:
                self.assertNotIn('file settings.json', wire.sent)

    def test_restore_refuses_absent_backup_without_confirmed_restore(self):
        wire = Wire('[Bridge] req restore result=refused reason=no_backup')
        result = switch_hw.restore_fixture(self.run, self.journal, connect=lambda *a, **kw: wire)
        self.assertFalse(result['ok'])

    def test_default_up_reads_existing_fixture_without_acquiring_its_backup(self):
        self.check_physical_up(own_backup=False)

    def test_explicit_fixture_owner_backs_up_and_verifies_authenticated_mirror(self):
        self.check_physical_up(own_backup=True)

    def check_physical_up(self, own_backup):
        run = self.run / 'session'
        run.mkdir()
        (run / 'parity-session.json').write_text('{"layout_inventory":{},"save_inventory":{}}')
        (run / 'pins').write_text('{}')
        (run / 'card').write_text('{}')
        log = run / 'external.log'
        log.write_text('')
        pad = Mock()
        def request(method, args=None):
            if method == 'ui.screenshot':
                Path(args['path']).write_bytes(b'png')
            if method == 'switch.version':
                return {'ok': True, 'result': ARCHIVE['hw-run-1_version']}
            return {'ok': True, 'result': {'ok': True}}
        pad.request.side_effect = request
        def capture(args, **kwargs):
            self.assertIn('--physical-boot', args)
            self.assertEqual(json.loads((run / 'journal.json').read_text())['fixture_state'], 'owned' if own_backup else 'read_only')
            (run / 'bridge/settings.json').write_bytes(DATA)
            return SimpleNamespace(pid=200)
        wire = Wire()
        with (patch.object(switch_hw, 'CLAIM', run / 'claim'), patch.object(switch_hw, 'holders', return_value=[]),
              patch.object(switch_hw, '_client', return_value=pad), patch('physical_bridge.cold_chord'),
              patch('parity_admission.verify_lineup', return_value={'plugin_count': 21}),
              patch('parity_admission.verify_pad', return_value={'fw': 'fixture'}),
              patch.object(switch_hw.socket, 'create_connection', return_value=wire),
              patch.object(switch_hw.subprocess, 'Popen', side_effect=capture)):
            switch_hw.up(run, 'fake', 'hw:1', 'owner', bridge_host='hw:6980', log_file=log,
                         pins=run / 'pins', card_receipt=run / 'card', tr_version=CONTRACT['expected_tr'],
                         guard_mask=CONTRACT['required_guards'], **({'own_bridge_backup': True} if own_backup else {}))
        self.assertEqual(wire.sent, ['providers', 'state ssbu.ui', 'state tr.menu', 'file settings.json', 'file save_states.json',
                                     'file recording-index.json'] + (['backup'] if own_backup else []))
        self.assertEqual(json.loads((run / 'journal.json').read_text())['version'], ARCHIVE['hw-run-1_version'])
        self.assertTrue(json.loads((run / 'instances.json').read_text())['sw']['hardware'])
        self.assertEqual(json.loads((run / 'parity-session.json').read_text())['bridge']['boot'], BOOT)

    def test_read_only_requests_cannot_acquire_or_restore_a_backup_or_move_bodies(self):
        for request in (b'providers', b'state tr.practice', b'pos', b'file settings.json'):
            switch_hw.validate_physical_request(request, read_only=True)
        for request in (b'backup', b'restore', b'pos 0 1 2', b'save', b'load', b'set x 1',
                        b'item 1', b'bridge off', b'file settings.json\nrestore'):
            with self.subTest(request=request), self.assertRaises(ValueError):
                switch_hw.validate_physical_request(request, read_only=True)

    def test_save_file_baseline_requires_clean_bytes_or_explicit_enoent(self):
        for name in switch_hw.SAVE_FILES:
            for error in ('Permission denied (os error 13)', 'No such file or directory', 'truncate (os error 20)', 'Result code: 515', 'Result code: 5140'):
                session = physical_bridge.Session(Wire(files={name: error}))
                with self.subTest(name=name, error=error), self.assertRaisesRegex(RuntimeError, 'fixture read failed'):
                    session.file_hash(name, allow_absent=True)
            missing = physical_bridge.Session(Wire()).file_hash(name, allow_absent=True)
            self.assertEqual(missing, {'state': 'absent', 'errno': 2, 'error': 'No such file or directory (os error 2)'})
            horizon = physical_bridge.Session(Wire(files={name: 'Result code: 514'}))
            self.assertEqual(horizon.file_hash(name, allow_absent=True), {'state': 'absent', 'horizon_result': 514})
            self.assertEqual(physical_bridge.Session(Wire(files={name: DATA})).file_hash(name, allow_absent=True), HASH)

    def test_restoration_verifies_existing_and_absent_native_save_files(self):
        missing = {'state': 'absent', 'errno': 2, 'error': 'No such file or directory (os error 2)'}
        for name in switch_hw.SAVE_FILES:
            for baseline, actual, ok in ((HASH, DATA, True), (missing, None, True), (HASH, b'changed', False),
                                         (missing, b'new save left behind', False), (HASH, None, False),
                                         (missing, 'Permission denied (os error 13)', False)):
                with self.subTest(name=name, baseline=baseline, actual=actual):
                    self.journal['original_hashes'] = {name: baseline}
                    files = {} if actual is None else {name: actual}
                    wire = Wire(ARCHIVE['training_restore'], files=files)
                    receipt = switch_hw.restore_fixture(self.run, self.journal, connect=lambda *a, **kw: wire)
                    self.assertEqual(receipt['ok'], ok)
                    if ok:
                        self.assertEqual(receipt['hashes'][name], baseline)

    def test_external_layout_checkout_blocks_extra_file_or_foreign_boot(self):
        claim = self.run / 'claim'
        held = {'owner': 'foo', 'run': str(self.run), 'since': '12Z'}
        claim.write_text(json.dumps(held))
        self.journal.update(claim=str(claim), owner='foo', claim_since='12Z', layout_checkout=True, layout_inventory={}, save_inventory={},
                            down_result={'bridge_restore': {'ok': True}})
        (self.run / 'journal.json').write_text(json.dumps(self.journal))
        receipt = self.run / 'after.json'
        for proof in ({'boot': BOOT, 'layout_inventory': {'layouts/new.json': HASH}},
                      {'boot': 'other', 'layout_inventory': {}, 'save_inventory': {}}, {'boot': BOOT},
                      {'boot': BOOT, 'layout_inventory': {}, 'save_inventory': {'saves/new.json': HASH}}):
            receipt.write_text(json.dumps(proof))
            with self.assertRaises(RuntimeError):
                switch_hw.release_layout(self.run, receipt)
            self.assertTrue(claim.is_file())
        receipt.write_text(json.dumps({'boot': BOOT, 'layout_inventory': {}, 'save_inventory': {}}))
        switch_hw.release_layout(self.run, receipt)
        self.assertFalse(claim.exists())

    def test_split_and_cut_failure_uses_archived_obs_clock_and_drops(self):
        start = ARCHIVE['P1']['clip_rec_ms_base']
        end = ARCHIVE['P2']['clip_rec_ms_base']
        source = str(self.run / 'row.mp4')
        Path(source).write_bytes(b'identity of offline mocked probe input')
        ctx = SimpleNamespace(instance={'hardware': True}, on='sw', row_dir=self.run,
                              runner=SimpleNamespace(session={'on': 'sw'}))
        stats = {'scene': 'dock', 'source': 'capture', 'active_fps': 60, 'output_skipped': 1, 'render_skipped': 2}
        for finalized in (True, False):
            results = [{'active': True, 'split_ok': True, 'new_path': source, 'file_rec_ms': start},
                       {'active': True, 'rec_ms': ARCHIVE['P1']['rec_ms'][-1]},
                       {'active': True, 'split_ok': True, 'new_path': 'next.mp4', 'file_rec_ms': end,
                        'prev_path': source, 'closed': [{'path': source, 'finalized': finalized}]}]
            ctx.call = Mock(side_effect=results)
            probe = {'frames': 1132, 'captured_fps': 60, 'duration': str((end-start)/1000)}
            with (patch.object(film, 'obs_stats', side_effect=[stats, {**stats, 'render_skipped': 4}]),
                  patch.object(film, 'film_probe', return_value=probe)):
                def take():
                    with film.take(ctx, 'take', 60, before=0, after=0, stop_after_body=True) as cue:
                        cue('end')
                if finalized:
                    take()
                else:
                    with self.assertRaises(RuntimeError):
                        take()
            receipt = json.loads((self.run / 'take-take.json').read_text())
            self.assertEqual(receipt['film_complete'], finalized)
            if finalized:
                self.assertEqual(receipt['drops'], {'render_skipped': 2, 'output_skipped': 0})
                self.assertEqual(receipt['frame_count'], 1132)
            else:
                self.assertIsNone(receipt['source'])
