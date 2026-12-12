import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from console_peer import Peer, validate
from console_peer_host import Host



class LedgerTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.identity = {"path": str(self.root / "ledger.md"), "host": "xps", "owner": "Codex test/qa",
                         "label": "qa", "exclusive_host": False}
        self.token = "a" * 32
        self.zero = "0" * 32
        self.ledger = Mock()
        self.ledger.operate.side_effect = lambda op, *args: {"op": op}
        self.ledger.inspect.return_value = {"op": "read"}
        self.factory = Mock(return_value=self.ledger)
        from console_peer import LedgerCustody
        self.custody = LedgerCustody(self.identity, self.factory)

    def request(self, operation, token=None, admission=None, **changed):
        return {**self.identity, "operation": operation, "token": token or self.token,
                "stale_claim_hours": None, "admission": admission, **changed}

    def test_canonical_claim_and_release_share_owned_token_and_pass_all_admission(self):
        allocation = {"host": "xpsbox", "token": self.token, "instances": {"peer": {"gdb": 12400,
                      "bridge": 12401, "display": ":187"}}}
        admission = {"port_allocation": allocation, "foreign_processes": [], "max_eden": 3}
        self.assertEqual(self.custody.serve("start", self.request("read", self.zero)), {"op": "read"})
        self.assertEqual(self.custody.serve("start", self.request("claim", admission=admission)), {"op": "claim"})
        self.factory.assert_called_with(self.identity["path"], "xps", "Codex test/qa", self.token,
                                        label="qa", exclusive_host=False)
        self.ledger.operate.assert_called_with("claim", None, admission)
        self.assertEqual(self.custody.serve("identity", self.request("read")), {"op": "read"})
        self.assertEqual(self.custody.serve("finish", self.request("release")), {"op": "release"})

    def test_real_authority_writes_one_exact_claim_and_port_record_then_releases(self):
        import eden_test
        from console_peer import LedgerCustody
        authority = Path(self.identity["path"])
        authority.write_text("# coordination\n")
        journal = self.root / "operations.jsonl"
        custody = LedgerCustody(self.identity, eden_test._lifecycle_module.Ledger, journal)
        allocation = {"host": "xpsbox", "token": self.token, "instances": {"peer": {"gdb": 12400,
                      "bridge": 12401, "display": ":187"}}}
        admission = {"port_allocation": allocation, "foreign_processes": [], "max_eden": 3}
        before = custody.serve("start", self.request("read", self.zero))
        self.assertFalse(before["owned_claim"])
        custody.serve("start", self.request("claim", admission=admission))
        again = custody.serve("start", self.request("claim", admission=admission))
        self.assertTrue(again["already_claimed"])
        claim = custody.serve("identity", self.request("read"))
        self.assertTrue(claim["owned_claim"])
        self.assertEqual(len(claim["open"]), 1)
        self.assertEqual(len(claim["port_records"]), 1)
        self.assertIn(json.dumps(allocation, sort_keys=True, separators=(",", ":")), claim["port_records"][0])
        custody.serve("finish", self.request("release"))
        after = custody.serve("finish", self.request("read"))
        self.assertFalse(after["owned_claim"])
        self.assertTrue(after["owned_release"])
        self.assertEqual(after["port_records"], [])
        rows = [json.loads(line) for line in journal.read_text().splitlines()]
        self.assertEqual({row["token"] for row in rows}, {self.token})
        self.assertEqual([(row["operation"], row["status"]) for row in rows],
                         [("claim", "dispatch"), ("claim", "returned"), ("claim", "dispatch"),
                          ("claim", "returned"), ("release", "dispatch"), ("release", "returned")])

    def test_cross_run_or_phase_or_unbound_mutations_refuse_without_operation(self):
        good = {"port_allocation": {"host": "xpsbox", "token": self.token, "instances": {
            "peer": {"gdb": 12400, "bridge": 12401, "display": ":187"}}}}
        changes = [
            ("start", self.request("claim", admission=good, host="yoga")),
            ("start", self.request("claim", admission=good, owner="stranger")),
            ("start", self.request("claim", admission=good, path="/tmp/equivalent")),
            ("start", self.request("claim", admission=good, label="sibling")),
            ("start", self.request("claim", admission=good, exclusive_host=True)),
            ("identity", self.request("claim", admission=good)),
            ("finish", self.request("release")),
            ("start", self.request("reserve")),
            ("start", self.request("claim", self.zero, good)),
            ("start", self.request("claim", admission={"port_allocation": {"token": "b"*32}})),
        ]
        for outer, event in changes:
            with self.subTest(outer=outer, event=event), self.assertRaises(ValueError):
                self.custody.serve(outer, event)
        self.factory.assert_not_called()
        self.custody.serve("start", self.request("claim", admission=good))
        with self.assertRaises(ValueError):
            self.custody.serve("finish", self.request("release", "b"*32))
        with self.assertRaises(ValueError):
            self.custody.serve("identity", self.request("release"))
        self.ledger.operate.assert_called_once_with("claim", None, good)

    def test_claim_interleaves_over_the_owned_protocol_then_returns_original_result(self):
        caller = object.__new__(Peer)
        import threading
        caller.lock = threading.Lock()
        caller.custody = self.custody
        question = json.dumps({"ledger_request": self.request("read", self.zero)}) + "\n"
        response = json.dumps({"ok": True, "value": {"boot": "current"}}) + "\n"
        caller.process = Mock(stdin=io.StringIO(), stdout=io.StringIO(question + response))
        self.assertEqual(caller.call("identity", boot="current"), {"boot": "current"})
        sent = [json.loads(line) for line in caller.process.stdin.getvalue().splitlines()]
        self.assertEqual(sent, [{"op": "identity", "args": {"boot": "current"}},
                                {"ledger_reply": {"result": {"op": "read"}}}])

    def test_host_uses_same_stream_for_canonical_read_and_refuses_disconnect(self):
        import eden_test
        host = object.__new__(Host)
        host.run = self.root
        host.config = {"ledger": self.identity["path"], "host": "xps", "owner": self.identity["owner"],
                       "label": "qa", "state_dir": str(self.root / "state"), "ledger_ssh": "tr-yoga"}
        host.ledger_identity = self.identity
        written = io.StringIO()
        controller = io.StringIO(json.dumps({"ledger_reply": {"result": {"open": ["actual peer"]}}}) + "\n")
        with host.ledger_transport(written, controller):
            self.assertEqual(eden_test._open_claims(self.root, host.config), ["actual peer"])
            with self.assertRaisesRegex(RuntimeError, "managed ledger connection closed"):
                eden_test._open_claims(self.root, host.config)
        for line in written.getvalue().splitlines():
            self.assertEqual(json.loads(line), {"ledger_request": self.request("read", self.zero)})

    def test_managed_eden_test_uses_real_dispatch_and_ledger_for_one_owned_run(self):
        import eden_test
        conf = {"ledger": self.identity["path"], "host": "xps", "owner": self.identity["owner"],
                "label": "qa", "state_dir": str(self.root / "state"), "ledger_ssh": "tr-yoga"}
        (self.root / "config.json").write_text(json.dumps(conf))
        def dispatch(mode, config, execute, keep_state, evidence_dir):
            self.assertEqual((mode, config, execute, keep_state, evidence_dir),
                             ("down", conf, True, True, str(self.root / "out")))
            return eden_test._lifecycle_module.Ledger(config["ledger"], "xps", config["owner"],
                                                     self.token, "tr-yoga").inspect()
        bridge = Mock(return_value={"open": ["canonical open entry"]})
        with patch.object(eden_test._lifecycle_module, "dispatch", side_effect=dispatch), \
             eden_test.managed_peer_ledger(self.root, conf, bridge):
            self.assertEqual(eden_test.lifecycle(self.root, "down", "--keep-state", "--evidence-dir",
                                                 str(self.root / "out")), 0)
            self.assertEqual(eden_test._open_claims(self.root, conf), ["canonical open entry"])
            with self.assertRaisesRegex(ValueError, "foreign"):
                eden_test._open_claims(self.root, {**conf, "owner": "foreign"})
        self.assertEqual(bridge.call_count, 2)


class PeerTests(unittest.TestCase):
    def test_same_run_staged_inventory_and_guest_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = ['libtraining_rooms.nro', 'libssbu_hw_bridge.nro', 'libssbu_eden_connect.nro']
            images = {name: bytes(64) + hashlib.sha256(name.encode()).digest() for name in names}
            pins = [{'name': n, 'sha256': hashlib.sha256(images[n]).hexdigest()} for n in names]
            peer = object.__new__(Host)
            peer.same_run = True
            peer.expected = dict(plugin_sha256=pins[0]['sha256'], bridge_sha256=pins[1]['sha256'])
            peer.config = {'staged_plugins': {'a': pins[:2], 'b': pins[:2]}}
            for seat in ('a', 'b'):
                peer.key = seat
                folder = root / seat
                folder.mkdir()
                for name in names[:2]:
                    (folder / name).write_bytes(images[name])
                self.assertEqual(set(peer.installed_modules(folder)), set(names[:2]))
            # Same two seats, but the lifecycle now stages the guest candidate on A.
            peer.config['staged_plugins']['a'] = pins
            peer.key = 'a'
            with self.assertRaisesRegex(ValueError, 'installed plugin set differs'):
                peer.installed_modules(root / 'a')  # matches B exactly, but not its own list
            candidate = root / 'a' / names[2]
            candidate.write_bytes(images[names[2]] + b'wrong build')
            with self.assertRaisesRegex(ValueError, 'installed plugin set differs'):
                peer.installed_modules(root / 'a')
            candidate.write_bytes(images[names[2]])
            peer.modules = peer.installed_modules(root / 'a')
            peer.key = 'b'
            self.assertEqual(set(peer.installed_modules(root / 'b')), set(names[:2]))
            peer.key = 'a'
            peer.claim = Mock(); peer.reader = Mock(); peer.reader.read.return_value.block = {'boot': 'current'}
            peer.ctx = Mock(instance={'control_log': str(root / 'control.jsonl')})
            (root / 'run.json').write_text(json.dumps({'owned_pids': [{}]}))
            mounted = [{'build_id': images[n][64:].hex()} for n in names]
            peer.expected.update(owner='test', label='qa', source_commit='c'*40, executable_sha256='f'*64)
            with patch('console_peer_host.live_pid', return_value=True):
                peer.ctx.call.return_value = {'modules': mounted[:2]}
                with self.assertRaisesRegex(RuntimeError, 'runtime module differs'):
                    peer.identity('current')
                peer.ctx.call.return_value = {'modules': mounted}
                self.assertEqual(peer.identity('current')['boot'], 'current')

    def test_same_run_binding_and_live_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder).resolve(); entries = {}
            for key in ('a', 'b'):
                state = run/'state'/f'run-{key}'; state.mkdir(parents=True)
                profile = run/'work/profiles'/f'profile-{key}'; profile.mkdir(parents=True)
                entries[key] = dict(socket=str(state/'control.sock'), control_log=str(state/'control.jsonl'), profile=str(profile))
                for field in ('socket', 'control_log'): Path(entries[key][field]).touch()
            app = run/'app'; app.write_bytes(b'eden')
            seats = [dict(key=k, app=dict(path=str(app), sha256=hashlib.sha256(b'eden').hexdigest())) for k in entries]
            config = dict(instances=seats, state_dir=str(run/'state'), label=run.name, owner='test', pair_authorized=True)
            target = dict(plugin=dict(commit='c'*40, nro_sha256='a'*64), bridge_sha256='b'*64)
            (run/'rows').mkdir(); manifest = run/'rows/rows.json'; manifest.write_text(json.dumps(dict(target=target)))
            (run/'config.json').write_text(json.dumps(config)); (run/'state/instances.json').write_text(json.dumps(entries))
            ctx = Mock(on='a', runner=Mock(out=run/'out', manifest_path=manifest, instances=entries))
            with patch('console_peer_host.runner.up_check', return_value={'errors': []}), patch.object(Host, 'bind_live'), \
                 patch('console_peer_host.eden_test._open_claims', return_value=['lifecycle=test']):
                life = run/'state/lifecycle.json'; life.write_text(json.dumps(dict(token='test', phase='up', owner='test', claimed=True)))
                verify = Host.same_run_verifier(ctx, 'b', 'a'); peer = verify.__self__
                peer.reader = Mock(); peer.reader.read.return_value.block = {'boot': 'current'}
                peer.ctx = Mock(instance=entries['b']); peer.modules = {'bridge':'id'}
                peer.ctx.call.return_value = {'modules':[{'build_id':'id'}]}
                (run/'state/run-b/run.json').write_text(json.dumps(dict(owned_pids=[{}])))
                with patch('console_peer_host.live_pid', return_value=True) as pid:
                    self.assertEqual(verify('current')['owner'], 'test')
                    with self.assertRaisesRegex(RuntimeError, 'boot changed'): verify('old')
                    pid.return_value = False
                    with self.assertRaisesRegex(RuntimeError, 'process'): verify('current')
                    peer.modules['bridge'] = 'other'
                    with self.assertRaisesRegex(RuntimeError, 'module'): verify('current')
                life.write_text('{}')
                with self.assertRaisesRegex(RuntimeError, 'claim'): verify('current')
                entries['b']['socket'] = entries['a']['socket']
                with self.assertRaisesRegex(ValueError, 'binding'): Host.same_run_verifier(ctx, 'b', 'a')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = {"run": "/home/test/runs/qa", "worktree": "/home/test/pb", "ssh": "test@xps",
                       "label": "qa", "owner": "operator", "source_commit": "c"*40,
                       "plugin_sha256": "a"*64, "executable_sha256": "b"*64, "bridge_sha256": "d"*64,
                       "screenshot_target": "screen", "boot_rows": ["pretitle", "main"]}
        self.peer = Peer(self.config, Path(self.tmp.name))
        self.peer.call = Mock()

    def test_configuration_accepts_named_remote_run_and_rejects_unowned_paths(self):
        validate(self.config)
        for bad in ({"ssh": "-Fother"}, {"run": "../qa"}, {"run": "/home/test/runs/other"},
                    {"plugin_sha256": "a"*8}, {"boot_rows": []}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate({**self.config, **bad})

    def test_closed_peer_cleanup_only_in_its_accounts_run_root(self):
        home = Path(self.tmp.name)
        host = object.__new__(Host)
        host.archive = {"token": "owned", "films": {}}
        with patch.object(Path, "home", return_value=home):
            for parent in ("elsewhere", "eden-runs"):
                host.run = home / parent / "closed-peer"
                state = host.run / "state"
                state.mkdir(parents=True)
                (state / "lifecycle.json").write_text('{"token":"owned","released":true}')
                if parent == "elsewhere":
                    with self.assertRaises(ValueError):
                        host.request("archive-confirm", host.archive)
                    self.assertTrue(host.run.is_dir())
                else:
                    self.assertEqual(host.request("archive-confirm", host.archive), {"removed": str(host.run)})
                    self.assertFalse(host.run.exists())

    def test_verify_requires_every_fresh_identifier(self):
        identity = {k: self.config[k] for k in ("label", "owner", "source_commit", "executable_sha256", "plugin_sha256")}
        self.peer.call.return_value = {**identity, "boot": "one"}
        self.assertEqual(self.peer.verify("peer", "one")["boot"], "one")
        for k in identity:
            with self.subTest(key=k), self.assertRaises(RuntimeError):
                self.peer.call.return_value = {**identity, "boot": "one", k: "changed"}
                self.peer.verify("peer", "one")

    def test_native_body_keys_survive_json(self):
        self.peer.call.return_value = {"pos":{"0":{"status":12}, "4":{"status":13}}, "frame":24}
        self.assertEqual(self.peer.native("peer", ["pos"], 2, (0,4))["pos"][4]["status"], 13)
        with self.assertRaises(ValueError):
            self.peer.native("sw", ["pos"], 2, ())

    def test_remote_png_is_the_original_and_existing_output_is_preserved(self):
        data = b"\x89PNG\r\n\x1a\nraw"
        self.peer.call.return_value = {"png":base64.b64encode(data).decode(), "record":{"backend":"screen"}}
        path = Path(self.tmp.name) / "receipt.png"
        reply = self.peer.request("ui.screenshot", {"path":str(path)})
        self.assertEqual(reply["result"]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(path.read_bytes(), data)
        with self.assertRaises(FileExistsError):
            self.peer.request("ui.screenshot", {"path":str(path)})

    def test_peer_control_is_limited_to_shared_row_operations(self):
        host = object.__new__(Host)
        host.ctx = Mock()
        for name in ("game.load", "input.inject", "debug.write", "settings.set"):
            with self.subTest(method=name), self.assertRaisesRegex(ValueError, "unsupported"):
                host.request("control", {"method":name, "params":{}})


    def test_room_readbacks_are_limited_and_stay_on_the_managed_peer(self):
        tool = Mock()
        tool._frame_sources = {}
        self.peer.attach(tool)
        self.peer.call.return_value = {"name": "tr.practice", "values": {}}
        self.assertEqual(tool.peer_block("peer", "tr.practice", 4)["name"], "tr.practice")
        self.peer.call.assert_called_once_with("practice", cap=4)
        self.peer.call.reset_mock()
        with self.assertRaises(ValueError):
            tool.peer_block("peer", "tr.menu", 4)
        with self.assertRaises(ValueError):
            tool.peer_settings("sw", 4)
        self.peer.call.assert_not_called()
        tool.peer_settings("peer", 4)
        self.peer.call.assert_called_once_with("room-settings", cap=4)

    def test_host_dispatches_only_fixed_room_read_providers(self):
        from unittest.mock import patch

        host = object.__new__(Host)
        host.ctx, host.claim, host.reader = Mock(), Mock(), Mock()
        host.reader.read.return_value.block = {"name": "tr.practice"}
        self.assertEqual(host.request("practice", {"cap": 4}), {"name": "tr.practice"})
        host.reader.read.assert_called_once_with("tr.practice", 4)
        with patch("routes.room_options_observation", return_value={"source": "file"}) as read:
            self.assertEqual(host.request("room-settings", {"cap": 4}), {"source": "file"})
            read.assert_called_once_with(host.ctx, 4)
        with self.assertRaises(ValueError):
            host.request("practice", {"cap": 4, "provider": "tr.menu"})
        with self.assertRaises(ValueError):
            host.request("room-settings", {"cap": 99})
