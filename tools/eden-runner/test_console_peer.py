import base64
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from console_peer import Peer, validate
from console_peer_host import Host


class PeerTests(unittest.TestCase):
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
