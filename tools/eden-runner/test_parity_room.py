"""Replay native solo-host evidence and substitute Windows UDP/process observations offline."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "library/packets/tr-smoke"))
import smoke_room as room
import routes


class SoloRoomTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ctx = SimpleNamespace(instance={"hardware": True, "socket": "usb://dummy"},
                                   runner=SimpleNamespace(plan={}, out=self.root / "out"), play=Mock())
        self.gold = json.loads((HERE / "fixtures/physical-parity/solo-room.json").read_bytes())

    def test_packet_appends_room_after_f_and_pins_stock_macros(self):
        packet = HERE / "library/packets/tr-smoke"
        plan = json.loads((packet/"rows.json").read_bytes())
        last_f, arrows, last = plan["rows"][-3:]
        self.assertEqual(last_f["id"], "f-one-frame-save")
        self.assertEqual((arrows["id"], arrows["start"]), ("shared-arrows", last_f["end"]))
        self.assertEqual((last["id"], last["start"], last["end"]), ("solo-room-motion", arrows["end"], "stock-main-after-room"))
        self.assertEqual(last["steps"][0]["run"], "smoke_room.py:proof")
        for name in ("ldn-leave-stock", "ldn-rooms-back"):
            segment = plan["segments"][name]
            self.assertEqual(hashlib.sha256((packet / segment["file"]).read_bytes()).hexdigest(), segment["sha256"])

    def test_physical_never_uses_frontend_or_eden_network(self):
        with patch.object(routes, "frontend_room", side_effect=AssertionError), patch.object(routes, "host_network", side_effect=AssertionError):
            self.assertEqual(room.boot_network(self.ctx)["backend"], "physical")
            self.assertEqual(room.frontend(self.ctx)["backend"], "physical")

    def test_eden_needs_explicit_verified_port_and_one_member(self):
        self.ctx.instance = {"socket": "/fake"}
        self.ctx.runner.plan["room_port"] = 38412
        for result, good in (({"port_verified": True, "port": 38412, "member_count": 1}, True),
                             ({"port_verified": False, "port": 38412, "member_count": 1}, False),
                             ({"port_verified": True, "port": 38412, "member_count": 2}, False),
                             ({"port_verified": True, "port": 38411, "member_count": 1}, False)):
            with patch.object(routes, "frontend_room", return_value=result):
                if good:
                    self.assertEqual(room.frontend(self.ctx), result)
                else:
                    with self.assertRaises(RuntimeError):
                        room.frontend(self.ctx)

    def test_boot_network_qualifies_interface_persists_and_refuses_changed_readback(self):
        sys.path.insert(0, str(HERE.parent / "eden-test"))
        import eden_test
        self.ctx.instance = {"socket": "/fake"}
        self.ctx.runner.plan["room_port"] = 38412
        (self.root / "config.json").write_text(json.dumps({"network_interface":"Ethernet"}))
        with patch.object(eden_test, "host_interface_problem", return_value="is down"), patch.object(routes,"host_network") as setup:
            with self.assertRaisesRegex(RuntimeError,"is down"):
                room.boot_network(self.ctx)
            setup.assert_not_called()
        for volume, powered, ok in (("0",False,True),("1",False,False),("0",True,False)):
            responses = {"settings.save":{}, "status":{"powered_on":powered}}
            def call(method, params=None):
                if method == "settings.get":
                    return {"value":volume if params["key"] == "core.volume" else "Ethernet"}
                return responses[method]
            self.ctx.call = call
            with (patch.object(eden_test,"host_interface_problem",return_value=None),
                  patch.object(routes,"host_network",return_value={"room":True}) as setup,
                  patch.object(room.common,"save",side_effect=lambda ctx,name,data:data)):
                if ok:
                    self.assertEqual(room.boot_network(self.ctx)["room_port"],38412)
                else:
                    with self.assertRaises(RuntimeError):
                        room.boot_network(self.ctx)
                setup.assert_called_once_with(self.ctx,interface="Ethernet",room=True,lan_online=False,ldn_mitm=False)

    def test_gold_host_replay_rejects_changed_room_and_wrong_scene(self):
        def state(ctx, provider, expected, **kwargs):
            result = self.gold["screen" if provider == "ssbu.ui" else "menu"]
            for k, v in expected.items():
                self.assertEqual(result["values"][k], str(v))
            return result
        native = self.gold["native"]
        native["fighters"] = {int(k):v for k,v in native["fighters"].items()}
        def read(ctx, matches, **kwargs):
            if not matches(native):
                raise RuntimeError("scene changed")
            return native
        with patch.object(room.editor, "state", state), patch.object(routes, "wait_native", read):
            keep = room.waiting(self.ctx, stock=True)["identity"]
            with self.assertRaisesRegex(RuntimeError, "changed room"):
                room.waiting(self.ctx, {**keep, "ldn.net.key":"11111111"})
            native["stage"] = 1
            with self.assertRaisesRegex(RuntimeError, "scene changed"):
                room.waiting(self.ctx, keep)

    def test_stock_leave_fences_room_list_or_direct_main_and_refuses_changed_boot(self):
        self.ctx.instance = {"socket": "/fake"}
        @contextmanager
        def take(*args, **kwargs):
            yield lambda _: None
        owner = room.identity(self.gold["screen"])
        for screen, boot, ok in (("ldn.room_list", owner["boot"], True), ("main_menu",owner["boot"],True),
                                 ("ldn.room_list","foreign",False)):
            def state(ctx, provider, expected=None, **kw):
                div = expected.get("screen") if expected else screen
                return {"boot":boot,"values":{"screen":div,"observation.active":"yes"}}
            self.ctx.play.reset_mock()
            with (patch.object(room.common, "take", take), patch.object(room, "waiting"), patch.object(room.common, "still"),
                  patch.object(routes,"tr_menu_in_room"), patch.object(room.editor,"state",state)):
                if ok:
                    out = room.leave(self.ctx,owner)
                    self.assertEqual(out["main_after_leave"]["values"]["screen"], "main_menu")
                else:
                    with self.assertRaisesRegex(RuntimeError,"boot changed"):
                        room.leave(self.ctx,owner)
                played=[c.args[0] for c in self.ctx.play.call_args_list]
                self.assertEqual(played, ["ldn-leave-stock"] + (["ldn-rooms-back"] if ok and screen=="ldn.room_list" else []))

    def test_physical_leave_requires_host_callback_and_never_plays_stock_macro(self):
        @contextmanager
        def take(*args, **kwargs):
            yield lambda _: None
        owner = room.identity(self.gold["screen"])
        witness = {"screen": self.gold["screen"], "identity": owner}
        final = {"boot": owner["boot"], "values": {"screen": "main_menu", "observation.active": "yes"}}
        callback = Mock(return_value={"main": final})
        with (patch.object(room.common, "take", take), patch.object(room, "waiting", return_value=witness),
              patch.object(room.common, "still"), patch.object(routes, "tr_menu_in_room"),
              patch.object(room.editor, "state")):
            with self.assertRaisesRegex(RuntimeError, "ordered"):
                room.leave(self.ctx, owner)
            self.ctx.runner.ldn_ordered_leave = callback
            self.assertEqual(room.leave(self.ctx, owner)["main_after_leave"], final)
            callback.assert_called_once_with(self.ctx, "host", owner)
        self.ctx.play.assert_not_called()

    def test_windows_owned_udp_port_rejects_foreign_absent_and_reused_pid(self):
        owned = {"pid":91,"start":"100001","image":"C:/sandbox/eden.exe"}
        (self.root/"run.json").write_text(json.dumps({"owned_pids":[owned]}))
        ctx = SimpleNamespace(instance={"control_log":str(self.root/"control.jsonl")})
        for listeners, pid_start, error in (([91],"100001",None), ([92],"100001",routes.RoomPortDisproved),
                                           ([],"100001",routes.RoomPortDisproved), ([91],"100002",routes.RoomPortUnverified)):
            def answer(argv, _run):
                if "Get-NetUDPEndpoint" in argv[-1]:
                    return json.dumps([{"LocalPort":38412,"LocalAddress":"0.0.0.0","OwningProcess":pid} for pid in listeners])
                return json.dumps([{**owned,"start":pid_start}])
            with patch.object(routes.host_os,"WINDOWS",True), patch.object(routes.host_os,"_run",answer):
                if error:
                    with self.assertRaises(error):
                        routes._owned_room_port(ctx,38412)
                else:
                    self.assertEqual(routes._owned_room_port(ctx,38412),[38412])
