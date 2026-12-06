"""Behavioral gates for the shared CPU and visualization rows."""
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import MagicMock, patch

PACKET = Path(__file__).resolve().parent / "library/packets/hw-cpu-vis"
for name in ("hw-saves", "tr-smoke", "hw-cpu-vis"):
    sys.path.insert(0, str(PACKET.with_name(name)))
import predicates

CPU_MACHINE_ROWS = {
    "cpu-clatter", "cpu-throw", "cpu-pummel", "cpu-air-dodge", "cpu-tech-roll", "cpu-autonomous-rolls",
}



def actor(frame, status=0, x=0, y=.01, *, kind=0, facing=1, situation=0, damage=0):
    return dict(frame=frame, status=status, kind=kind, x=x, y=y,
                lr=facing, situation=situation, dmg=damage)


def sample(frame, p1=0, cpu=0, *, x=9, y=.01, airborne=False, damage=0, fighter=0):
    return [actor(frame, p1, kind=fighter), actor(frame, cpu, x, y, facing=-1,
                                                 situation=2 if airborne else 0, damage=damage)]


def smash(recovery, start=50, move=53, fighter=0, after_damage=67.64):
    return [sample(10, damage=start, fighter=fighter),
            sample(45, move, 73, damage=after_damage, fighter=fighter),
            sample(95, cpu=73, y=38, airborne=True, damage=after_damage, fighter=fighter),
            sample(133, cpu=79, y=9, airborne=True, damage=after_damage, fighter=fighter),
            *[sample(frame, cpu=status, x=x, y=y, airborne=air,
                     damage=after_damage, fighter=fighter) for frame, status, x, y, air in recovery]]


class TauntControls:
    """Fake the pad and writer with separate staged and persisted native values."""

    def __init__(self, before, *, lost=False, change_epoch=None):
        self.visible = self.persisted = before
        self.boot, self.connection = "one", "open"
        self.open = self.focused = self.dirty = False
        self.ack = 1
        self.lost, self.change_epoch = lost, change_epoch
        self.sends, self.writes = [], []
        self.io = MagicMock(ctx=None)
        self.io.send.side_effect = self.send
        self.io.read.side_effect = lambda provider, cap: self.current()

    def current(self, *_):
        return SimpleNamespace(connection=self.connection,
                               block={"name": "tr.menu", "schema": "tr.menu/1", "rev": self.ack,
                                      "boot": self.boot, "filtered": False},
                               values={"scene": "training", "keyboard": "0", "open": str(int(self.open)),
                                       "page": "display_controls", "ack": str(self.ack), "ack.result": "handled",
                                       "row_id": "taunts" if self.focused else "",
                                       "list.value": "[ON]" if self.visible == [1, 0] else "[OFF]"})

    def settings(self, _ctx, **_):
        return {"taunts": self.persisted[:]}

    def open_menu(self, io, until, page, *, after):
        import routes
        routes.native_picker.same_epoch(after, self.current(), in_flight=True)
        self.open = True
        return self.current(), []

    def navigate(self, io, opened, page, path, until):
        self.focused = True
        return self.current()

    def close_menu(self, io, until, *, after):
        import routes
        routes.native_picker.same_epoch(after, self.current(), in_flight=True)
        self.open = self.focused = False
        if self.dirty:
            self.persisted = self.visible[:]
            self.writes.append(self.persisted)
            self.dirty = False
        return self.current(), []

    def send(self, macro, *, until):
        assert self.open and self.focused
        self.sends.append((macro, self.visible[:], self.persisted[:]))
        self.visible = self.visible[::-1]
        self.dirty = True
        self.ack += 1
        if self.lost and len(self.sends) == 1:
            if self.change_epoch == "boot":
                self.boot = "two"
            if self.change_epoch == "connection":
                self.connection = "changed"
            raise RuntimeError("lost ACK")

    def writer(self, *_args, **_kw):
        return SimpleNamespace(previous_writes=len(self.writes), close=MagicMock())

    def wait_writer(self, ctx, cursor, until):
        assert len(self.writes) == cursor.previous_writes + 1

    @contextmanager
    def boundary(self, routes):
        import native
        with (patch.object(routes, "BridgePickerIO", return_value=self.io),
              patch.object(routes, "_tr_current", side_effect=self.current),
              patch.object(routes, "_open_menu", side_effect=self.open_menu),
              patch.object(routes, "_navigate_menu", side_effect=self.navigate),
              patch.object(routes, "_close_menu", side_effect=self.close_menu),
              patch.object(routes, "LogCursor", side_effect=self.writer),
              patch.object(routes, "instance_path"),
              patch.object(routes, "_wait_writer", side_effect=self.wait_writer),
              patch.object(native, "settings", side_effect=self.settings)):
            yield


class NativeGateTests(unittest.TestCase):
    def test_physical_baseline_uses_fresh_transfer_over_stale_mirror(self):
        import native
        with TemporaryDirectory() as folder:
            stale = Path(folder) / "settings.json"
            stale.write_text('{"menu":{"di_state":[0,1]}}')
            ctx = SimpleNamespace(instance={"socket": "switch://admitted", "settings": str(stale)})
            with patch.object(native.routes, "_fetch_settings", return_value=b'{"menu":{"di_state":[1,0]}}') as fresh:
                self.assertEqual(native.settings(ctx)["di_state"], [1, 0])
            fresh.assert_called_once()

    def test_direction_focus_recognizes_only_one_native_sized_ring(self):
        from PIL import Image, ImageDraw
        import native
        source = Image.new("RGB", (1920, 1080))
        draw = ImageDraw.Draw(source)
        for x, y in ((866, 529), (1072, 529)):
            draw.rectangle((x-100, y-100, x+100, y+100), fill=(176, 48, 40))
            draw.rectangle((x-92, y-92, x+92, y+92), fill=(38, 44, 56))
            if x == 866:
                self.assertEqual(native.direction_cell(source), 8)
            else:
                with self.assertRaisesRegex(ValueError, "ambiguous"):
                    native.direction_cell(source)

    def test_direction_picture_must_fall_between_same_focus_native_samples(self):
        from hashlib import sha256
        from PIL import Image
        import native
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cell.png"
            Image.new("RGB", (640, 360)).save(path)
            ctx = MagicMock()
            ctx.shot.return_value = path
            def sample(frame, ack="9"):
                return SimpleNamespace(values={"ack": ack, "row_id": "di_state"},
                                       block={"boot": "one", "frame": frame}, connection="open")
            for frame, boot, ack, valid in ((20, "one", "9", True), (19, "one", "9", False),
                                             (23, "one", "9", False), (21, "two", "9", False),
                                             (21, "one", "10", False)):
                with self.subTest(frame=frame, boot=boot, after_ack=ack):
                    ctx.runner._still_record.return_value = {
                        "status": "fresh", "sha256": sha256(path.read_bytes()).hexdigest(),
                        "boot": boot, "frame": frame}
                    start, after = sample(20), sample(22, ack)
                    with (patch.object(native.routes, "BridgePickerIO"),
                          patch.object(native.routes, "_tr_current", side_effect=[start, after]),
                          patch.object(native, "direction_cell", return_value=8)):
                        if valid:
                            self.assertEqual(native.direction_focus(ctx, start), (8, after))
                        else:
                            with self.assertRaisesRegex(ValueError, "outside"):
                                native.direction_focus(ctx, start)

    def test_taunts_lost_press_restores_from_live_value_while_disk_still_has_baseline(self):
        from contextlib import nullcontext
        import rows_display as row
        on, off = [1, 0], [0, 1]
        for before, other in ((on, off), (off, on)):
            for change_epoch in (None, "boot", "connection"):
                with self.subTest(before=before, change_epoch=change_epoch):
                    fixture = TauntControls(before, lost=True, change_epoch=change_epoch)
                    proof = {}
                    with (fixture.boundary(row.routes),
                          patch.object(row, "taking", return_value=nullcontext((proof, lambda _: None))),
                          patch.object(row, "settings", side_effect=fixture.settings)):
                        with self.assertRaisesRegex(RuntimeError, "^lost ACK$") as error:
                            row.taunts(MagicMock())
                    first = ("main-menu-left", before, before)
                    if change_epoch:
                        self.assertIn(f"bridge {change_epoch} changed", error.exception.__notes__[0])
                        self.assertEqual(fixture.sends, [first])
                        self.assertEqual(fixture.writes, [])
                        self.assertNotIn("restore", proof)
                        self.assertEqual(fixture.visible, other)
                    else:
                        self.assertEqual(fixture.sends, [first, ("main-menu-right", other, before)])
                        self.assertEqual(fixture.writes, [before])
                        self.assertEqual(proof["restore"], before)
                        self.assertEqual(fixture.visible, before)
                        self.assertFalse(fixture.open)
                    self.assertEqual(fixture.persisted, before)
                    fixture.io.cursor.close.assert_called_once()

    def test_strip_chord_failure_restores_live_option_before_disk_catches_up(self):
        from contextlib import nullcontext
        import rows_display as row

        ctx = MagicMock()
        live = {"on": True, "open": False}
        disk = {"input_display_strip": [0, 1],
                "input_display_toggle": [int(i in (5, 9)) for i in range(16)]}
        failure = RuntimeError("lost chord ACK")

        def menu(*_args):
            return SimpleNamespace(block={"boot": "one", "rev": 1}, connection=0, values={
                "open": str(int(live["open"])), "row_id": "input_display_strip" if live["open"] else "",
                "list.value": "< Frame strip >" if live["on"] else "< Off >"})

        def chord(*_args):
            live["on"] = False
            raise failure

        def change(_io, _before, macro, *_args, **_kwargs):
            self.assertEqual(macro, "main-menu-right")
            live["on"] = True
            return menu()

        with (patch.object(row, "taking", return_value=nullcontext(({"samples": {}}, lambda _: None))),
              patch.object(row, "restoring", return_value=nullcontext(MagicMock())),
              patch.object(row, "settings", return_value=disk),
              patch.object(row, "roles"), patch.object(row, "tap_action"), patch.object(row.time, "sleep"),
              patch.object(row, "toggle_strip", side_effect=chord) as send,
              patch.object(row.routes, "BridgePickerIO"), patch.object(row.routes, "_tr_current", side_effect=menu),
              patch.object(row.routes, "tr_goto", side_effect=lambda *_a, **_kw: live.update(open=True)),
              patch.object(row.routes, "tr_close", side_effect=lambda *_a: live.update(open=False)),
              patch.object(row.routes, "_tr_input", side_effect=change) as restore,
              patch.object(row.routes, "instance_path", return_value=Path("bridge.log")),
              patch.object(row.routes, "LogCursor"), patch.object(row.routes, "_wait_writer"),
              patch.object(row, "await_setting", return_value=[0, 1])):
            with self.assertRaises(RuntimeError) as raised:
                row.input_display(ctx)
        self.assertIs(raised.exception, failure)
        self.assertTrue(live["on"])
        self.assertFalse(live["open"])
        send.assert_called_once()
        restore.assert_called_once()

    def test_stock_damage_lost_plus_ack_closes_only_the_admitted_pause(self):
        import rows_grid as row

        for same_boot, opens in ((True, True), (True, False), (False, True)):
            with self.subTest(same_boot=same_boot, opens=opens):
                ctx = MagicMock()
                live = {"pause": False, "boot": "one"}
                failure = RuntimeError("Plus confirmation lost")

                def view(*_args, **_kwargs):
                    return SimpleNamespace(block={"boot": live["boot"]}, connection=0, values=(
                        {**row.CPU_DAMAGE} if live["pause"] else
                        {"screen": "training", "screen.context": "training", "dialog": "none",
                         "input.owner": "native", "pause.open": "no"}))

                def plus(*_args):
                    if ctx.press.call_count == 1:
                        live.update(pause=opens, boot="one" if same_boot else "replacement")
                        raise failure
                    live["pause"] = False

                ctx.press.side_effect = plus
                with (patch.object(row.routes, "BridgePickerIO"),
                      patch.object(row.routes.native_picker, "wait_sample", side_effect=view),
                      patch.object(row.routes, "play") as adjust):
                    with self.assertRaises(RuntimeError) as raised:
                        row.stock_cpu_damage(ctx, lambda: sample(1), 5)
                self.assertIs(raised.exception, failure)
                adjust.assert_not_called()
                self.assertEqual(ctx.press.call_count, 2 if same_boot and opens else 1)
                self.assertEqual(live["pause"], opens and not same_boot)

    def test_grid_abort_cannot_reset_or_restore_damage_in_a_replacement_visit(self):
        from contextlib import nullcontext
        import rows_grid as row

        for replaced in (False, True):
            with self.subTest(replaced=replaced):
                ctx = MagicMock()
                proof = {}
                failure = RuntimeError("trial acknowledgement lost")
                checkpoint = MagicMock(side_effect=RuntimeError("native boot changed") if replaced else None)
                with (patch.object(row, "training_fixture", return_value=nullcontext(checkpoint)),
                      patch.object(row, "taking", return_value=nullcontext((proof, MagicMock()))),
                      patch.object(row, "restoring", return_value=nullcontext(MagicMock())),
                      patch.object(row, "quiet_options"), patch.object(row, "roles", return_value=sample(0)),
                      patch.object(row, "tech_trial", side_effect=failure),
                      patch.object(row, "play") as reset,
                      patch.object(row, "stock_cpu_damage", return_value={"restored": True}) as restore,
                      patch.object(row.time, "sleep")):
                    with self.assertRaises(RuntimeError) as raised:
                        row.grid_cpu(ctx, "getup")
                self.assertIs(raised.exception, failure)
                if replaced:
                    self.assertIn("native boot changed", failure.__notes__[-1])
                    reset.assert_not_called()
                    restore.assert_not_called()
                    self.assertNotIn("stock_damage_restore", proof)
                else:
                    reset.assert_called_once_with(ctx, "reset-lra")
                    restore.assert_called_once()
                    self.assertEqual(checkpoint.call_count, 2)
                    self.assertEqual(proof["stock_damage_restore"], {"restored": True})

    def test_uncertain_stick_send_still_releases_without_masking_its_error(self):
        import rows_display

        ctx = MagicMock()
        failure = RuntimeError("stick was sent; reply lost")
        ctx.call.side_effect = [failure, RuntimeError("neutral acknowledgement lost")]
        with self.assertRaises(RuntimeError) as raised:
            with rows_display.aimed(ctx, 1, 0, lease=150, stick="right"):
                self.fail("unconfirmed stick send reached the row action")
        self.assertIs(raised.exception, failure)
        self.assertIn("neutral acknowledgement lost", raised.exception.__notes__[-1])
        self.assertEqual([call.args[1] for call in ctx.call.call_args_list], [
            {"stick": "right", "x": 1, "y": 0, "lease_ms": 150},
            {"stick": "right", "x": 0, "y": 0, "lease_ms": 100},
        ])

    def test_direction_move_that_misses_never_toggles_another_cell(self):
        import native
        row = "di_state"
        base = [0] * 11
        target = [1, *base[1:]]
        here = SimpleNamespace(values={"row_id": row, "depth": "2", "editor.sel": "8"})
        sent = []
        def input_step(ctx, prev, button):
            sent.append(button)
            if sent.count("tap-a1") > 1:
                self.fail("toggled direction while native focus remained on neutral")
            return here
        with (patch.object(native, "settings", return_value={row: base}),
              patch.object(native.routes, "instance_path", return_value=Path("bridge.log")),
              patch.object(native.routes, "LogCursor"), patch.object(native.routes, "_wait_writer"),
              patch.object(native.routes, "tr_close"), patch.object(native.routes, "tr_goto"),
              patch.object(native, "menu", return_value=SimpleNamespace(values={"row_id": row, "depth": "1"})),
              patch.object(native, "direction_focus", return_value=(8, here)),
              patch.object(native, "tap_menu", side_effect=input_step)):
            with self.assertRaisesRegex(ValueError, "cell"):
                native.set_option(object(), native.CPU, row, "direction", target)
        self.assertEqual(sent.count("tap-a1"), 1)



    def test_cpu_entry_checks_notice_before_restoring_roster_and_rejects_a_repeat(self):
        from contextlib import ExitStack, nullcontext
        import rows_cpu as row
        events = []
        def state(ctx, provider, expected, **kwargs):
            if expected.get("notice.body"):
                events.append("notice")
                return expected
            return {**expected, "notice.header": "CPU level" if "open" in expected else ""}
        ctx = MagicMock()
        with ExitStack() as stack:
            stack.enter_context(patch("native.routes.BridgePickerIO"))
            stack.enter_context(patch("native.training_checkpoint"))
            stack.enter_context(patch("native.roles", return_value=[{"kind": 8}, {"kind": 2}]))
            stack.enter_context(patch("native.settings", return_value={
                "player_character": [0, 2], "cpu_character": [0, 1]}))
            stack.enter_context(patch("native.routes._roster_value", return_value=[0, 1]))
            for name in ("tr_close", "quit_training", "pick_fighters", "enter_training", "reach_training"):
                stack.enter_context(patch.object(row.routes, name, side_effect=lambda *a, _name=name, **kw: events.append(_name)))
            stack.enter_context(patch.object(row.routes, "fenced_positions", return_value={"frame": 1}))
            stack.enter_context(patch.object(row, "taking", return_value=nullcontext(({}, MagicMock()))))
            stack.enter_context(patch.object(row, "restoring", return_value=nullcontext(MagicMock())))
            stack.enter_context(patch.object(row, "state", side_effect=state))
            with self.assertRaisesRegex(ValueError, "repeated"):
                row.level_entry_notice(ctx)
        self.assertLess(events.index("enter_training"), events.index("notice"))
        self.assertEqual(events[-1], "reach_training")

    def test_quarter_speed_measures_cpu_game_clock_after_native_selection(self):
        from contextlib import nullcontext
        from native import speed

        ctx = MagicMock()
        boot = "0x51"

        def menu(label, revision, show=True):
            return {"boot": boot, "rev": revision, "filtered": False, "values": {
                "open": "0", "scene": "training", "notice.header": "Game speed" if show else "",
                "notice.body": f"\ue07b {label} \ue07c" if show else "",
            }}

        def practice(counter, revision, wall, identity=boot):
            return {"boot": identity, "rev": revision, "wall": wall, "filtered": False, "values": {
                "game": "none", "phase": "idle", "cpu.1.ai_thinks": str(counter),
            }}

        def position(wall, frame, include_cpu=True):
            bodies = {0: {"entry": "0", "kind": "8", "wall": str(wall), "frame": str(frame)}}
            if include_cpu:
                bodies[1] = {"entry": "1", "kind": "2", "wall": str(wall), "frame": str(frame)}
            return {"frame": frame, "positions": bodies}

        for opening, selected, closing, last_counter, last_boot, cpu_present, good in (
            (menu("x1", 1), menu("1/4", 2), menu("", 3, False), 48739, boot, True, True),
            (menu("1/2", 1), menu("1/4", 2), menu("", 3, False), 48739, boot, True, False),
            (menu("x1", 1), menu("1/2", 2), menu("", 3, False), 48739, boot, True, False),
            (menu("x1", 1), menu("1/4", 2), menu("", 3, False), 48838, boot, True, False),
            (menu("x1", 1), menu("1/4", 2), menu("", 3, False), 48739, "0x52", True, False),
            (menu("x1", 1), menu("1/4", 2), menu("", 3, False), 48739, boot, False, False),
        ):
            with self.subTest(opening=opening["values"]["notice.body"], selected=selected["values"]["notice.body"],
                              after_count=last_counter, last_boot=last_boot, cpu=cpu_present):
                responses = {"tr.menu": iter((opening, menu("2/3", 2), menu("1/2", 3),
                                             dict(selected, rev=4), dict(closing, rev=5))), "tr.practice": iter((
                    practice(48706, 4, 1000), practice(last_counter, 5, 3200, last_boot),
                ))}

                def request(on, provider, cap, judge, **_):
                    row = next(responses[provider])
                    allowed, why = judge(row)
                    if not allowed:
                        raise ValueError(why)
                    return row, why

                ctx.runner._state_block.side_effect = request
                with (patch("native.settings", return_value={"game_speed": [int(i in (5, 8)) for i in range(16)]}),
                      patch("native.held", return_value=nullcontext()),
                      patch("native.time.sleep"),
                      patch("native.routes.fenced_positions", side_effect=[
                          position(1167, 100), position(3294, 232, cpu_present),
                      ]),
                      patch("native.routes.native_state", return_value={"speed": {"ratio": 1.1693}}) as h1):
                    if good:
                        result = speed(ctx, "left", .25)
                        self.assertEqual(result["ratio"], .25)
                        self.assertEqual(result["frames"], 33)
                        self.assertEqual(result["ms"], 2200)
                        self.assertEqual(result["selected"]["values"]["notice.body"], "\ue07b 1/4 \ue07c")
                    else:
                        with self.assertRaises(ValueError):
                            speed(ctx, "left", .25)
                    h1.assert_not_called()

    def test_close_jump_uses_the_witnessed_jump_from_under_the_platform(self):
        from contextlib import nullcontext
        import rows_cpu

        ctx = MagicMock()
        start = [actor(1, x=-40, y=24.129, kind=8), actor(1, x=40, y=24.129, kind=2)]
        below = [actor(220, x=31.966, y=.01026, kind=8), actor(220, x=40, y=24.129, kind=2)]
        rise = [actor(255, x=30.18, y=31, kind=8, situation=2),
                actor(255, x=41.78, y=58.16, kind=2, status=12, situation=2)]
        proof = {"samples": {}}
        actions = []

        def sample_window(_ctx, out, _read, _seconds):
            if out is proof["samples"]["far"]:
                out.append([{**a, "frame": 164} for a in start])
            elif actions == [("jump", 155)]:
                out.append(rise)

        with (patch.object(rows_cpu, "taking", return_value=nullcontext((proof, MagicMock()))),
              patch.object(rows_cpu, "restoring", return_value=nullcontext(MagicMock())),
              patch.object(rows_cpu, "roles", return_value=below),
              patch.object(rows_cpu, "reset", return_value=start),
              patch.object(rows_cpu, "observe", side_effect=sample_window),
              patch.object(rows_cpu, "tap_action", side_effect=lambda _, action, ms: actions.append((action, ms)))):
            self.assertEqual(rows_cpu.close_jump(ctx)["gate"]["height_gain"], 58.16 - 24.129)
        self.assertEqual(actions, [("jump", 155)])

    def test_jab_to_cpu_grab_uses_physical_catch_spacing(self):
        from contextlib import nullcontext
        import rows_cpu

        for response, catch_gap in (("throw", 9.219557), ("pummel", 9.202493)):
            with self.subTest(response=response):
                ctx = MagicMock()
                proof = {"samples": {}}

                def approach(_ctx, _read, distance=10, *, spacing=2):
                    # The wider setup admitted a real whiff at 11.257. Each
                    # physical catch began at a gap of approximately 9.2.
                    gap = catch_gap if abs(catch_gap - distance) <= spacing < abs(11.257 - distance) else 11.257
                    return sample(42, x=gap)

                def grade(samples, actual_response):
                    self.assertEqual(actual_response, response)
                    self.assertAlmostEqual(samples[0][1]["x"] - samples[0][0]["x"], catch_gap)
                    return {"caught": True}

                with (patch.object(rows_cpu, "taking", return_value=nullcontext((proof, MagicMock()))),
                      patch.object(rows_cpu, "restoring", return_value=nullcontext(MagicMock())),
                      patch.object(rows_cpu, "reset"),
                      patch.object(rows_cpu, "approach", side_effect=approach),
                      patch.object(rows_cpu, "observe"),
                      patch.object(rows_cpu, "tap_action") as attack,
                      patch.object(rows_cpu.p, "grab_response", side_effect=grade)):
                    self.assertEqual(rows_cpu.grab_response(ctx, response)["gate"], {"caught": True})
                attack.assert_called_once_with(ctx, "attack", 60)
                ctx.shot.assert_called_once_with(f"after-cpu-{response}")

    def test_hidden_jab_setup_matches_the_observed_first_gap(self):
        from contextlib import nullcontext
        import rows_cpu

        ctx = MagicMock()
        proof = {"samples": {}}
        old_gaps = iter((10.689905, 11.256516, 11.769093))
        starting_frame = iter((10, 20, 30))

        def approach(_ctx, _read, distance=10, *, spacing=2):
            gap = next(old_gaps)
            return sample(next(starting_frame), x=gap if abs(gap - distance) <= spacing
                          else distance)

        def jab(_ctx, proof, _mark, label, baseline, _seconds):
            _, cpu = baseline
            hidden = label == "Hidden Jab"
            trial = [baseline, sample(cpu["frame"] + 1, p1=39, cpu=0 if hidden else 71,
                                      x=cpu["x"], damage=0 if hidden else 1.764)]
            proof["samples"][label] = trial
            return trial

        with (patch.object(rows_cpu, "taking", return_value=nullcontext((proof, MagicMock()))),
              patch.object(rows_cpu, "restoring", return_value=nullcontext(MagicMock())),
              patch.object(rows_cpu, "reset"),
              patch.object(rows_cpu, "approach", side_effect=approach),
              patch.object(rows_cpu, "jab_from", side_effect=jab)):
            self.assertEqual(rows_cpu.hidden_cpu(ctx)["gate"], {"first_hit": 11, "restored_hit": 31})
        ctx.shot.assert_called_once_with("hidden-cpu-after-jab")

    def test_short_cpu_windows_use_fenced_action_reads_after_roster_setup(self):
        from contextlib import nullcontext
        import rows_cpu

        for method, key, duration, amount in (
            (rows_cpu.attack_angle, "angle_attack", 1.5, 2),
            (rows_cpu.autonomous_rolls, "roll_cycles", 8.3, 2),
        ):
            with self.subTest(method=method.__name__):
                ctx = MagicMock()
                proof = {"samples": {}}
                baseline = [actor(1, kind=2), actor(1)]
                fresh = [actor(4, kind=2), actor(4)]
                def observe(_ctx, out, read, seconds):
                    self.assertEqual(seconds, duration)
                    out.append(read())

                with (patch.object(rows_cpu, "taking", return_value=nullcontext((proof, MagicMock()))),
                      patch.object(rows_cpu, "restoring", return_value=nullcontext(MagicMock())),
                      patch.object(rows_cpu, "training_fixture"),
                      patch.object(rows_cpu, "reset", return_value=baseline),
                      patch.object(rows_cpu, "approach", return_value=baseline),
                      patch.object(rows_cpu, "tap_action"),
                      patch.object(rows_cpu, "roles", side_effect=AssertionError("slow action read")),
                      patch.object(rows_cpu, "action_positions", return_value=fresh) as read,
                      patch.object(rows_cpu, "observe", side_effect=observe),
                      patch.object(rows_cpu.p, key)):
                    method(ctx)
                self.assertEqual(read.call_count, amount)
                read.assert_called_with(ctx, baseline)
                ctx.shot.assert_called_once()

    def test_grid_recordings_fit_native_mp4_limit(self):
        from film import NATIVE_MP4_MAX_SECONDS
        from rows_grid import grid_cpu

        stop = RuntimeError("stop after recorder request")
        ctx = object()
        with (patch("rows_grid.training_fixture"),
              patch("rows_grid.taking", side_effect=stop) as taking):
            for comparator in ("di", "air-dodge", "getup", "hide"):
                with self.subTest(comparator=comparator):
                    with self.assertRaisesRegex(RuntimeError, str(stop)):
                        grid_cpu(ctx, comparator)
                    _, name, seconds = taking.call_args.args
                    self.assertEqual(name, f"cpu-grid-{comparator}")
                    self.assertLessEqual(seconds, NATIVE_MP4_MAX_SECONDS)
                    self.assertGreaterEqual(seconds, .1)

    def test_display_speed_setup_restores_only_a_witnessed_normal_start(self):
        import native

        for opened in (False, True):
            with self.subTest(opened=opened):
                def partial_change(ctx, direction, expected, *, on_observed):
                    if opened:
                        on_observed({"boot": "speed-boot"})
                    raise RuntimeError("popup changed during setup")

                with (patch.object(native, "speed", side_effect=partial_change),
                      patch.object(native, "normal_speed") as restore):
                    with self.assertRaisesRegex(RuntimeError, "popup changed"):
                        with native.recorded_quarter(None, {}, "normal"):
                            self.fail("partial setup entered the gameplay trial")
                    if opened:
                        restore.assert_called_once_with(None, restore=True, boot="speed-boot")
                    else:
                        restore.assert_not_called()

    def test_ganondorf_enables_saved_windbox_slot_then_clears_it(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, call
        from rows_display import ganondorf_wind

        ctx, adjust = Mock(), Mock()
        proof = {"samples": {}}
        with (patch("rows_display.training_fixture"),
              patch("rows_display.taking", return_value=nullcontext((proof, Mock()))),
              patch("rows_display.restoring", return_value=nullcontext(adjust)),
              patch("rows_display.quiet_options"),
              patch("rows_display.routes.native_state", return_value={"speed": {"ratio": 1}}),
              patch("rows_display.recorded_quarter"), patch("rows_display.reset"),
              patch("rows_display.roles"), patch("rows_display.idle", side_effect=["on-idle", "off-idle"]),
              patch("rows_display.time.sleep"),
              patch("rows_display.tap_action"), patch("rows_display.observe"),
              patch("rows_display.p.wind_whiffs")):
            ganondorf_wind(ctx)
        self.assertEqual(proof["samples"], {"Windboxes On": ["on-idle"], "Windboxes Off": ["off-idle"]})
        self.assertEqual(adjust.call_args_list, [
            call("hitbox_vis", (5,), "checklist", "display_controls"),
            call("hitbox_vis", (), "checklist", "display_controls"),
        ])


    def test_mario_dodge_observes_inside_the_300_ms_stick_pulse(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        from rows_display import mario_legend

        ctx = Mock()
        proof = {"samples": {}}
        active_stick = None
        samples_under_stick = []

        def report(method, payload):
            nonlocal active_stick
            if method == "input.stick":
                active_stick = (payload["x"], payload["y"], payload["lease_ms"])

        ctx.call.side_effect = report
        ctx.stick.side_effect = lambda *_args: report("input.stick", {"x": 0, "y": 0, "lease_ms": 100})
        def observe(*_args):
            samples_under_stick.append(active_stick)

        with (patch("rows_display.training_fixture"),
              patch("rows_display.taking", return_value=nullcontext((proof, Mock()))),
              patch("rows_display.restoring", return_value=nullcontext(Mock())),
              patch("rows_display.quiet_options"), patch("rows_display.reset"),
              patch("rows_display.idle"), patch("rows_display.action_button", return_value="zl"),
              patch("rows_display.time.sleep"), patch("rows_display.observe", side_effect=observe),
              patch("rows_display.p.action")):
            mario_legend(ctx, "dodge")
        self.assertEqual(samples_under_stick, [(0, -1, 300), (0, 0, 100),
                                               (1, 0, 300), (0, 0, 100)])

    def test_respawn_needs_a_ko_then_the_selected_revival(self):
        from rows_items_respawn import respawn_result
        def pair(frame, status, y, situation):
            return [actor(frame, status, y=y, situation=situation), actor(frame, kind=2)]
        ko = pair(10, 470, -145.30588, 5)
        on = [ko, pair(15, 182, 70, 2), pair(18, 182, 70, 2)]
        off = [ko, pair(15, 14, 169.715, 2), pair(18, 22, 47.199, 0), pair(22, 0, 47.199, 0)]
        self.assertEqual(respawn_result(on, True)['rest']['frame'], 18)
        self.assertEqual(respawn_result(off, False)['rest']['y'], 47.199)
        for trace, enabled in [(on[1:], True), (on[:2], True), (on, False), (off, True), (off[:3], False)]:
            with self.subTest(trace=trace, enabled=enabled), self.assertRaises(ValueError):
                respawn_result(trace, enabled)

    def test_action_positions_use_the_fenced_role_pair_and_reject_mismatches(self):
        from native import action_positions
        from unittest.mock import Mock

        ctx = Mock()
        proof = sample(12, fighter=8)
        proof[1]["kind"] = 2
        frames = {"frame": 47, "positions": {
            i: {**{key: str(value) for key, value in actor.items()}, "frame": "48"}
            for i, actor in enumerate(proof)
        }}
        with patch("native.routes.fenced_positions", return_value=frames) as native:
            sample_now = action_positions(ctx, proof)
            self.assertEqual([(a["kind"], a["frame"]) for a in sample_now], [(8, 48), (2, 48)])
            native.assert_called_once_with(ctx, cap=2)
            frames["positions"][1]["frame"] = "49"
            with self.assertRaisesRegex(ValueError, "one native frame"):
                action_positions(ctx, proof)
            frames["positions"][1]["frame"] = "48"
            frames["positions"][1]["kind"] = "43"
            with self.assertRaisesRegex(ValueError, "fighter roles"):
                action_positions(ctx, proof)


    def test_action_positions_rearms_a_split_without_combining_requests(self):
        from native import action_positions
        from unittest.mock import Mock

        ctx = Mock()
        proof = [actor(44, kind=8), actor(44, kind=2)]
        split = {"frame": 47, "positions": {0: actor(48, kind=8), 1: actor(49, kind=2)}}
        fresh = {"frame": 51, "positions": {0: actor(52, kind=8), 1: actor(52, kind=2)}}
        with patch("native.routes.fenced_positions", side_effect=[split, fresh]) as native:
            self.assertEqual(action_positions(ctx, proof), list(fresh["positions"].values()))
            self.assertEqual(native.call_count, 2)
            self.assertGreater(native.call_args.kwargs["cap"], 0)
            self.assertLessEqual(native.call_args.kwargs["cap"], 2)

        for invalid, message in [
            ({"frame": 49, "positions": split["positions"]}, "fence"),
            ({"frame": 47, "positions": {0: actor(48, kind=8), 1: actor(49, kind=43)}},
             "fighter roles"),
        ]:
            with self.subTest(message=message):
                with patch("native.routes.fenced_positions", side_effect=[invalid, fresh]) as native:
                    with self.assertRaisesRegex(ValueError, message):
                        action_positions(ctx, proof)
                    native.assert_called_once()


    def test_stock_damage_restores_the_initial_stock_pause_focus(self):
        import rows_grid as row
        from unittest.mock import Mock, call

        ctx = Mock()
        read = Mock(side_effect=[sample(1), sample(2, damage=5)])
        states = [row.STOCK_TRAINING, row.CPU_COUNT, row.CPU_DAMAGE, row.CPU_DAMAGE,
                  row.CPU_DAMAGE, row.CPU_COUNT, row.STOCK_TRAINING]
        with (patch.object(row.routes, "BridgePickerIO"),
              patch.object(row.routes.native_picker, "wait_sample", side_effect=[
                  SimpleNamespace(values=value, block={"boot": "one"}, connection=0) for value in states]),
              patch.object(row, "play") as move, patch.object(row.routes, "play") as adjust):
            result = row.stock_cpu_damage(ctx, read, 5)
        self.assertEqual(result["after"][1]["dmg"], 5)
        self.assertEqual(move.call_args_list, [call(ctx, "main-menu-down"), call(ctx, "main-menu-up")])
        adjust.assert_called_once_with(ctx, "main-menu-right", among=("main-menu-right", "main-menu-left"))
        self.assertEqual(result["changes"][0]["focus_restore"]["after"]["focus.id"], "cpu_count")
        self.assertEqual(ctx.press.call_args_list, [call("plus", 100), call("plus", 100)])

    def test_same_report_physical_smash_uses_only_the_measured_attack_bit(self):
        from rows_grid import smash_segment
        from hashlib import file_digest, sha256

        spec = importlib.util.spec_from_file_location("cpu_vis_test_materializer", PACKET / "materialize.py")
        materializer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(materializer)

        with TemporaryDirectory() as folder:
            output = Path(folder)
            (output / "segments").mkdir()
            plan = {"segments": {f"cpu-smash-{axis}": {
                "file": f"segments/cpu-smash-{axis}.edenmacro.json", "cap": 8,
                "sha256": sha256((PACKET / f"segments/cpu-smash-{axis}.edenmacro.json").read_bytes()).hexdigest(),
            } for axis in ("right", "up")}}
            materializer.smash_segments(PACKET, output, plan)
            self.assertEqual(len(plan["segments"]), 18)
            for axis, sticks in (("up", [0, 1, 0, 0]), ("right", [1, 0, 0, 0])):
                for button, mask in (("x", 4), ("r", 128), ("zr", 512), ("a", 1)):
                    name = smash_segment(axis, button)
                    item = plan["segments"][name]
                    path = output / item["file"]
                    doc = json.loads(path.read_bytes())
                    self.assertEqual(doc["events"][0]["frame"], 0)
                    self.assertEqual(doc["events"][0]["sticks"], sticks)
                    self.assertEqual(doc["events"][0]["buttons"], mask)
                    self.assertEqual(doc["events"][1]["frame"], 6)
                    self.assertEqual(doc["events"][1]["buttons"], 0)
                    with path.open("rb") as stream:
                        self.assertEqual(file_digest(stream, "sha256").hexdigest(), item["sha256"])
            broken = {"segments": {key: dict(value) for key, value in plan["segments"].items()}}
            broken["segments"]["cpu-smash-up"]["sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "source hash differs"):
                materializer.smash_segments(PACKET, output, broken)
        with self.assertRaisesRegex(ValueError, "Attack"):
            smash_segment("up", "plus")


    def test_save_notice_uses_qualified_numbered_slot_and_restores_even_if_notice_is_missing(self):
        from contextlib import contextmanager, nullcontext
        import rows_display as row

        for result in ({"notice.body": "Saved"}, RuntimeError("no native notice")):
            events = []
            proof = {}
            old = {"save-1": {"name": "Save 1"}}

            @contextmanager
            def numbered(ctx, records, original, *, prepare, after_chord):
                self.assertEqual((records, original), (old, "save-1"))
                events.append("admit")
                prepare()
                events.append("save")
                after_chord()
                events.append("verified files")
                try:
                    yield "save-2", "digest"
                finally:
                    events.append("restore")

            def notice(ctx, provider, fields, cap):
                self.assertEqual((provider, fields, cap), ("tr.menu", {"open": "0", "notice.header": "Save State",
                                                                       "notice.body": "Saved"}, 3))
                events.append("notice")
                if isinstance(result, Exception):
                    raise result
                return result

            with (self.subTest(result=str(result)), patch.object(row, "settings", return_value={"save_state_enable": [1, 0]}),
                  patch.object(row, "taking", return_value=nullcontext((proof, lambda _: None))),
                  patch.object(row, "reset", side_effect=lambda *_: events.append("reset")),
                  patch.object(row, "state", side_effect=notice), patch("cloud.saves", return_value=old),
                  patch("cloud.index", return_value={"bound_save": "save-1"}), patch("cloud.numbered_save", numbered)):
                if isinstance(result, Exception):
                    with self.assertRaisesRegex(RuntimeError, "no native notice"):
                        row.save_notice(None)
                else:
                    self.assertEqual(row.save_notice(None)["binding_after"], "save-1")
                self.assertEqual(events, ["admit", "reset", "save", "notice", "verified files", "restore"])
                self.assertEqual(proof["saved_files"], {"saves/save-2.json": "digest"})

    def test_floor_requires_landed_up_smash_order_and_crossing_roll(self):
        real = smash([(151, 104, 15, .01, False), (173, 104, -12, .01, False)])
        self.assertEqual(predicates.floor_recovery(real, "roll")["recovery_frames"], [151, 173])
        for invalid in [
            smash([(151, 104, 15, .01, False), (173, 104, 12, .01, False)]),
            smash([(151, 104, 15, .01, False), (173, 104, -12, .01, False)], move=43),
            smash([(151, 104, 15, .01, False), (173, 104, -12, .01, False)], after_damage=50),
            [real[0], real[1], real[-2], real[-1]],
            [*real[:-1], sample(173, cpu=104, x=-12, damage=67.64, fighter=2)],
            [*real[:-1], sample(45, cpu=104, x=-12, damage=67.64)],
        ]:
            with self.subTest(invalid=invalid[-1]), self.assertRaises(ValueError):
                predicates.floor_recovery(invalid, "roll")

    def test_mistech_requires_getup_attack_after_airborne_hit(self):
        good = smash([(151, 89, 23, .01, False)])
        self.assertEqual(predicates.floor_recovery(good, "getup")["recovery_frames"], [151])
        for status, airborne in [(88, False), (89, True), (104, False)]:
            with self.subTest(status=status, airborne=airborne), self.assertRaises(ValueError):
                predicates.floor_recovery(smash([(151, status, 23, .01, airborne)]), "getup")

    def test_autonomous_rolls_require_neutral_cycles_direction_and_duration(self):
        good = [sample(1, x=20), sample(24, cpu=32, x=20), sample(62, x=10),
                sample(85, cpu=32, x=10), sample(113, x=0), sample(469, x=0)]
        self.assertEqual(predicates.roll_cycles(good, True)["completed_roll_frames"], [24, 85])
        for bad in [good[:-1], [*good[:2], good[3], *good[4:]],
                    [*good[:4], sample(113, x=30), good[-1]]]:
            with self.assertRaises(ValueError):
                predicates.roll_cycles(bad, True)
        with self.assertRaises(ValueError):
            predicates.roll_cycles(good, False)

    def test_air_dodge_compares_same_native_move_neutral_and_up(self):
        neutral = smash([(155, 34, 19, 11.8, True), (189, 0, 19, .01, False)], start=40, after_damage=57.64)
        up = smash([(155, 34, 20, 61.8, True), (188, 34, 22, 66, True)], start=40, after_damage=57.64)
        self.assertEqual(predicates.air_dodge(neutral, up)["first_height_delta"], 50.0)
        for bad in [neutral, up[:-1], smash([(155, 34, 20, 61.8, True), (188, 34, 22, 66, True)],
                                           start=40, after_damage=62)]:
            with self.subTest(bad=bad[-1]), self.assertRaises(ValueError):
                predicates.air_dodge(neutral, bad)

    def test_di_single_launch_compares_same_horizontal_progress(self):
        def launch(height, x=190, damage=98.64548):
            return [sample(10, damage=80), sample(51, p1=47, damage=80),
                    sample(84, p1=47, cpu=73, x=133, y=height, airborne=True, damage=damage),
                    sample(115, cpu=73, x=x, y=height, airborne=True, damage=damage),
                    sample(152, cpu=79, x=202, y=8, airborne=True, damage=damage)]
        self.assertEqual(predicates.di_launch(launch(45), launch(91, 191))["height_delta"], 46)
        for bad in [launch(45), launch(91, 165), launch(91, damage=104)]:
            with self.subTest(bad=bad[3]), self.assertRaises(ValueError):
                predicates.di_launch(launch(45), bad)

    def test_link_mario_requires_real_hit_before_tilt(self):
        before = sample(10, fighter=2)
        jab = sample(45, 39, 71, damage=3.78, fighter=2)
        tilt = sample(88, 22, 42, damage=3.78, fighter=2)
        self.assertEqual(predicates.angle_attack([before, jab, tilt]), {"hit_frame": 45, "tilt_frame": 88})
        for wrong in [[before, tilt, jab], [before, tilt],
                      [before, sample(45, 39, 71, fighter=2), tilt],
                      [before, jab, sample(88, 22, 43, damage=3.78, fighter=2)]]:
            with self.subTest(wrong=wrong[-1]), self.assertRaises(ValueError):
                predicates.angle_attack(wrong)

    def test_ganondorf_requires_matched_whiffs(self):
        start = sample(10, fighter=24, x=54)
        start[0]["lr"] = -1
        tilt = sample(45, 43, fighter=24, x=54)
        settle = sample(150, fighter=24, x=54)
        self.assertEqual(predicates.wind_whiffs([start, tilt, settle], [start, tilt, settle]), [45, 45])
        for bad in [[start, settle], [start, sample(45, 43, fighter=24, x=54, damage=1), settle],
                    [sample(10, fighter=24, x=54), tilt, settle]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                predicates.wind_whiffs([start, tilt, settle], bad)


    def test_partial_stock_roster_setup_restores_bodies_and_both_native_selectors(self):
        from contextlib import ExitStack
        import native
        import rows_cpu
        import rows_display
        import rows_timing
        import rows_grid

        cases = [rows_display.hit_grab, rows_display.fireball, rows_display.ganondorf_wind,
                 lambda ctx: rows_grid.grid_cpu(ctx, "air-dodge"),
                 lambda ctx: rows_grid.grid_cpu(ctx, "di"), lambda ctx: rows_grid.grid_cpu(ctx, "getup"),
                 lambda ctx: rows_grid.grid_cpu(ctx, "hide"), rows_cpu.attack_angle, rows_cpu.autonomous_rolls,
                 rows_display.olimar, lambda ctx: rows_display.mario_legend(ctx, "wind"),
                 lambda ctx: rows_display.slow_grab_shape(ctx, "Samus"), rows_timing.tether]
        for entry in cases:
            with self.subTest(row=entry), ExitStack() as stack:
                ctx = object()
                prior = {"player_character": [0, 2], "cpu_character": [0, 1]}
                current = prior.copy()
                calls = []

                def setup(*args):
                    current["cpu_character"] = [1, 0]
                    calls.append("CSS")
                    raise RuntimeError("setup acknowledgement lost")

                def return_route(*args, **kwargs):
                    self.assertEqual((kwargs["stage"], kwargs["p1"], kwargs["cpu"]),
                                     ("Battlefield", "Pikachu", "Link"))
                    calls.append("Training")

                def restore_cpu(ctx, name):
                    self.assertEqual(name, "Link")
                    current["cpu_character"] = prior["cpu_character"]

                def roles(*args):
                    calls.append("baseline pair")
                    return [{"kind": 8}, {"kind": 2}]

                stack.enter_context(patch.object(native, "select_train", side_effect=setup))
                stack.enter_context(patch.object(native.routes, "BridgePickerIO"))
                stack.enter_context(patch.object(native, "training_checkpoint"))
                stack.enter_context(patch.object(native, "roles", side_effect=roles))
                stack.enter_context(patch.object(native, "settings", side_effect=lambda _: current.copy()))
                stack.enter_context(patch.object(native.routes, "_roster_value",
                                                 return_value=prior["cpu_character"]))
                stack.enter_context(patch.object(native.routes, "reach_training", side_effect=return_route))
                setter = stack.enter_context(patch.object(native.routes, "set_cpu", side_effect=restore_cpu))
                with self.assertRaisesRegex(RuntimeError, "setup acknowledgement lost"):
                    entry(ctx)
                self.assertEqual(calls, ["baseline pair", "CSS", "Training", "baseline pair", "baseline pair"])
                setter.assert_called_once_with(ctx, "Link")
                self.assertEqual(current, prior)

    def test_unrestorable_cpu_selector_refuses_before_setup_and_foreign_player_change_refuses_handback(self):
        import native

        ctx = object()
        prior = {"cpu_character": [0, 1], "player_character": [0, 2]}
        with (patch.object(native.routes, "BridgePickerIO"), patch.object(native, "training_checkpoint"),
              patch.object(native, "roles", return_value=[{"kind": 8}, {"kind": 2}]),
              patch.object(native, "settings", return_value=prior) as settings,
              patch.object(native.routes, "_roster_value") as selector,
              patch.object(native, "select_train") as setup,
              patch.object(native.routes, "reach_training") as restore,
              patch.object(native.routes, "set_cpu") as set_cpu):
            selector.return_value = [0, 2]
            with self.assertRaisesRegex(ValueError, "cannot restore"):
                with native.training_fixture(ctx, "Training", ("Mario", "Mario")):
                    self.fail("invalid fixture was admitted")
            setup.assert_not_called()
            restore.assert_not_called()
            selector.return_value = prior["cpu_character"]
            changed = {**prior, "player_character": [1, 0]}
            settings.side_effect = [prior, changed, changed]
            with self.assertRaisesRegex(ValueError, "selectors"):
                with native.training_fixture(ctx, "Training", ("Mario", "Mario")):
                    pass
            set_cpu.assert_not_called()

    def test_training_fixture_rejects_replacement_boot_without_more_inputs(self):
        import native

        ctx = MagicMock()
        failure = RuntimeError("partial selection lost its acknowledgement")

        def ui(boot, screen):
            return SimpleNamespace(block={"boot": boot}, connection=0, values={
                "observation.active": "yes", "input.owner": "native", "dialog": "none",
                "screen.context": "training", "screen": screen, "pause.open": "no",
            })

        start = ui("entry", "training")
        for boot, connection in (("replacement", 0), ("entry", 1)):
            with self.subTest(boot=boot, connection=connection):
                after = ui(boot, "css.training")
                after.connection = connection
                with (patch.object(native.routes, "BridgePickerIO"),
                      patch.object(native.routes.native_picker, "wait_sample", side_effect=[start, start, after]),
                      patch.object(native, "roles", return_value=[{"kind": 8}, {"kind": 2}]),
                      patch.object(native, "settings", return_value={
                          "player_character": [0, 2], "cpu_character": [0, 1]}),
                      patch.object(native.routes, "_roster_value", return_value=[0, 1]),
                      patch.object(native, "select_train", side_effect=failure),
                      patch.object(native.routes, "reach_training") as restore,
                      patch.object(native.routes, "set_cpu") as set_cpu):
                    with self.assertRaises(RuntimeError) as raised:
                        with native.training_fixture(ctx, "Training", ("Mario", "Mario")):
                            self.fail("partial setup reached the row body")
                self.assertIs(raised.exception, failure)
                self.assertRegex(raised.exception.__notes__[-1], "boot changed|connection changed")
                restore.assert_not_called()
                set_cpu.assert_not_called()

    def test_recorded_quarter_preserves_body_error_when_speed_restore_refuses(self):
        import native

        failure = RuntimeError("native effect failed")
        def speed(ctx, direction, expected, *, on_observed):
            on_observed({"boot": "measured-boot"})
            return {"ratio": .25}

        with (patch.object(native, "speed", side_effect=speed),
              patch.object(native, "normal_speed", side_effect=RuntimeError("replacement boot")) as recover):
            with self.assertRaises(RuntimeError) as raised:
                with native.recorded_quarter(None, {}, "normal"):
                    raise failure
        self.assertIs(raised.exception, failure)
        self.assertIn("replacement boot", raised.exception.__notes__[-1])
        recover.assert_called_once_with(None, restore=True, boot="measured-boot")

    def test_getup_and_hide_refuse_inherited_cpu_selector_before_input(self):
        import native
        import rows_grid

        for action in ("getup", "hide"):
            for actual in ([0, 2], [1, 1]):
                with (self.subTest(action=action, actual=actual),
                      patch.object(native.routes, "BridgePickerIO"),
                      patch.object(native, "training_checkpoint"),
                      patch.object(native, "roles", return_value=[{"kind": 8}, {"kind": 2}]),
                      patch.object(native, "settings", return_value={"player_character": [0, 2],
                                                                    "cpu_character": actual}),
                      patch.object(native.routes, "tables", return_value={"roster_catalog": [
                          {"kind": 8}, {"kind": 2}]}),
                      patch.object(native, "select_train") as enter,
                      patch.object(native.routes, "reach_training") as leave):
                    with self.assertRaisesRegex(ValueError, "CPU selector .*expected Link alone at value 1"):
                        rows_grid.grid_cpu(object(), action)
                    enter.assert_not_called()
                    leave.assert_not_called()

    def test_followup_restores_partial_speed_selection_only_after_identifying_x1(self):
        from contextlib import nullcontext
        import rows_cpu

        start = sample(10)
        for identified in (False, True):
            def fail_speed(ctx, direction, expected, *, on_observed=None):
                if identified and on_observed:
                    on_observed({"boot": "native-before"})
                raise RuntimeError("speed popup readback lost")

            with (self.subTest(identified=identified),
                  patch.object(rows_cpu, "taking", return_value=nullcontext(({}, MagicMock()))),
                  patch.object(rows_cpu, "restoring", return_value=nullcontext(MagicMock())),
                  patch.object(rows_cpu.routes, "native_state", return_value={"speed": {"ratio": 1}}),
                  patch.object(rows_cpu, "jab_trial", return_value=[start]),
                  patch.object(rows_cpu.p, "jab_air_observations", return_value={"jump_frame": None}),
                  patch.object(rows_cpu, "reset"), patch.object(rows_cpu, "approach", return_value=start),
                  patch("native.speed", side_effect=fail_speed),
                  patch("native.normal_speed") as restore):
                with self.assertRaisesRegex(RuntimeError, "speed popup readback lost"):
                    rows_cpu.followup(None)
                if identified:
                    restore.assert_called_once_with(None, restore=True, boot="native-before")
                else:
                    restore.assert_not_called()

    def test_ordinary_followup_record_keeps_the_unobserved_jump_explicit(self):
        parts = [sample(10), sample(21, 39, 71, damage=1.764),
                 sample(29, 39, 54, y=23, airborne=True, damage=1.764)]
        self.assertEqual(predicates.jab_air_observations(parts), {
            "hit_frame": 21, "jump_frame": None, "aerial_frame": 29,
        })
        with self.assertRaisesRegex(ValueError, "jump"):
            predicates.jab_air(parts)
        with self.assertRaisesRegex(ValueError, "aerial"):
            predicates.jab_air_observations(parts[:-1])

    def test_followup_requires_air_attack_after_native_jump(self):
        trial = [sample(10), sample(16, 39, 71, damage=1.764),
                 sample(25, cpu=10, airborne=True, damage=1.764),
                 sample(31, cpu=54, airborne=True, damage=1.764)]
        self.assertEqual(predicates.jab_air(trial)["aerial_frame"], 31)
        with self.assertRaises(ValueError):
            predicates.jab_air([trial[0], trial[1], trial[-1]])

    def test_dodge_requires_time_stationary_actor_and_repeated_status(self):
        trial = [sample(frame, cpu=31, x=40) for frame in range(10, 371, 40)]
        self.assertEqual(predicates.repeated_dodge(trial)["dodge_samples"], 10)
        for bad in [trial[:-1], [*trial[:-1], sample(370, cpu=31, x=36)],
                    [sample(frame, cpu=0, x=40) for frame in range(10, 371, 40)]]:
            with self.assertRaises(ValueError):
                predicates.repeated_dodge(bad)

    def test_close_requires_far_control_and_clean_jump(self):
        far = [sample(frame, x=80, y=24.129) for frame in range(1, 155, 20)]
        far.append(sample(152, x=80, y=24.129))
        near = [sample(160, x=11, y=24.129), sample(185, cpu=10, x=11, y=57, airborne=True)]
        self.assertGreater(predicates.distance_jump(far, near)["height_gain"], 30)
        for bad in [[sample(160, x=80, y=24), sample(185, cpu=10, x=80, y=57, airborne=True)],
                    [near[0], sample(185, cpu=10, x=11, y=57, airborne=True, damage=2)]]:
            with self.assertRaises(ValueError):
                predicates.distance_jump(far, bad)

    def test_crouch_requires_on_off_stationary(self):
        poses = [sample(10, x=40), sample(20, cpu=18, x=40), sample(30, x=40)]
        self.assertEqual(predicates.crouch(poses)["status"], [0, 18, 0])
        with self.assertRaises(ValueError):
            predicates.crouch([*poses[:2], sample(30, x=42)])

    def test_matched_sdi_and_hidden_control_reject_contact_in_wrong_arm(self):
        visible = [sample(10), sample(22, 39, 71, damage=1.764), sample(90, x=20, damage=6)]
        hidden = [sample(100), sample(112, 39), sample(180)]
        restored = [sample(190), sample(202, 39, 71, damage=1.764), sample(270, x=20, damage=6)]
        self.assertEqual(predicates.hide_contact(visible, hidden, restored)["restored_hit"], 202)
        with self.assertRaises(ValueError):
            predicates.hide_contact(visible, visible, restored)
        high = [*restored[:2], sample(270, x=26, damage=4)]
        self.assertGreater(predicates.sdi_comparison(visible, high)["separation_gain"][1], 16)
        with self.assertRaises(ValueError):
            predicates.sdi_comparison(visible, hidden)

    def test_clatter_does_not_count_a_missed_grab_or_reversed_comparison(self):
        def grab(release):
            return [sample(10), sample(20, 55), sample(30, 56, 65), sample(release, 62, 68)]
        self.assertEqual(predicates.clatter(grab(121), grab(49))["captured_game_frames"], [91, 19])
        for bad in [grab(31)[:2], grab(102)]:
            with self.assertRaises(ValueError):
                predicates.clatter(grab(80), bad)

    def test_pummel_uses_capture_damage_not_later_ordinary_hit(self):
        a = sample(20, 39, 71, damage=1.764)
        hold = sample(30, 65, 56, damage=1.764)
        first = sample(52, 67, 61, damage=1.764)
        first[0]["dmg"] = 1.638
        second = sample(88, 67, 61, damage=1.764)
        second[0]["dmg"] = 3.058
        trial = [sample(10), a, hold, first, second]
        self.assertAlmostEqual(predicates.grab_response(trial, "pummel")["pummel_damage"][1], 3.058)
        second[0]["status"] = 71
        with self.assertRaises(ValueError):
            predicates.grab_response(trial, "pummel")

    def test_reset_requires_both_positions_and_zero_damage(self):
        before = sample(10, x=40)
        after_jab = sample(40, 39, 71, x=41.2, damage=1.764)
        after_reset = sample(75, x=40)
        self.assertEqual(predicates.reset_exchange(before, after_jab, after_reset)["prior_damage"], 1.764)
        after_reset[0]["x"] = 4
        with self.assertRaises(ValueError):
            predicates.reset_exchange(before, after_jab, after_reset)

    def test_catalog_exposes_clauses_and_does_not_award_physical_credit(self):
        catalog = json.loads((PACKET / "catalog.json").read_bytes())
        plan = json.loads((PACKET / "rows.json").read_bytes())
        rows = {row["id"]: row for row in plan["rows"]}
        self.assertEqual(len({p["procedure"] for p in catalog["procedures"]}), len(catalog["procedures"]))
        for item in catalog["procedures"]:
            with self.subTest(procedure=item["procedure"]):
                if item["physical"] in ("pass", "carried"):
                    self.assertRegex(item["physical_receipt"], r"^artifacts/phase23/hw-console/rows/[\w-]+/verdict\.json$")
                    self.assertTrue(item["row"] or item.get("dependency"))
                if item["coverage"] != "full":
                    self.assertTrue(item["remaining"])
                if item["row"] is not None:
                    self.assertTrue(item["review"])
                    linked = rows[item["row"]]
                    if item["row"] in CPU_MACHINE_ROWS | {"display-taunts", "fighters-respawn",
                                                          "input-delay-frames", "dodge-staling-reset"}:
                        self.assertNotIn("outcome", linked)
                        self.assertTrue(linked["steps"][0]["effect"])
                    else:
                        self.assertEqual(linked["outcome"], "visual")
                    self.assertTrue(linked["reads"])


class InputDelayTests(unittest.TestCase):
    def test_numeric_delay_moves_back_to_its_saved_value(self):
        import native

        for start, end in ((0, 18), (18, 0), (30, 0), (0, 30), (18, 17)):
            with self.subTest(start=start, end=end):
                value = start
                labels = tuple(map(str, range(31)))
                def selected(index):
                    return [int(i == index) for i in range(len(labels))]
                def menu():
                    return SimpleNamespace(values={"row_id": "input_delay", "list.value": str(value)})
                def move(ctx, here, button):
                    nonlocal value
                    value = max(0, min(30, value + {"main-menu-right": 1, "main-menu-left": -1}[button]))
                    return menu()
                with (patch.object(native, "settings", side_effect=lambda ctx, **_: {"input_delay": selected(value)}),
                      patch.object(native.routes, "tr_close"), patch.object(native.routes, "tr_goto"),
                      patch.object(native, "menu", side_effect=lambda ctx: menu()),
                      patch.object(native, "tap_menu", side_effect=move)):
                    receipt = native.set_option(None, native.DISPLAY, "input_delay", "number", selected(end), labels)
                self.assertEqual(receipt["after"], selected(end))

    def test_delay_must_be_distinguishable_from_the_zero_control(self):
        import rows_timing

        for observations, passes in (
                ([[1, 2], [2, 3], [20, 21], [19, 20]], True),
                ([[1, 3]] * 3 + [[19, 21]] * 3, False),
                ([[1, 1], [1, 1]], False),
                ([[1, 1], [18, 18]], False)):
            with self.subTest(observations=observations), patch.object(
                    rows_timing, "jab_interval", side_effect=observations):
                if passes:
                    proof = rows_timing.count_input(None, MagicMock(), None, "normal")
                    self.assertEqual(proof["extra_frames"], [18, 18])
                else:
                    with self.assertRaises(ValueError):
                        rows_timing.count_input(None, MagicMock(), None, "normal")

    def test_lost_selector_ack_restores_live_setting_even_while_disk_is_stale(self):
        import native

        labels = tuple(map(str, range(31)))
        for original in (17, 30):
            live = disk = original
            opened = False
            moves = 0
            def selected(index):
                return [int(i == index) for i in range(31)]
            def here():
                return SimpleNamespace(values={"row_id": "input_delay", "list.value": str(live)})
            def enter(*args, **kwargs):
                nonlocal opened
                opened = True
            def close(_ctx):
                nonlocal opened
                opened = False
            def press(ctx, prior, button):
                nonlocal live, disk, moves
                self.assertTrue(opened)
                live += 1 if button == "main-menu-right" else -1
                moves += 1
                if moves in (2, 3):
                    raise RuntimeError("lost acknowledgment")
                if moves > 3:
                    disk = live
                return here()
            with (self.subTest(original=original),
                  patch.object(native, "settings", side_effect=lambda _: {"input_delay": selected(disk)}),
                  patch.object(native.routes, "tr_close", side_effect=close),
                  patch.object(native.routes, "tr_goto", side_effect=enter),
                  patch.object(native, "menu", side_effect=lambda _: here()),
                  patch.object(native, "tap_menu", side_effect=press),
                  self.assertRaisesRegex(RuntimeError, "lost acknowledgment"),
                  native.restoring(None, {"settings": []}) as adjust):
                adjust("input_delay", (0,), "number", native.DISPLAY, labels)
            self.assertEqual((live, disk, opened), (original, original, False))

    def test_refuses_unmatched_numeric_baseline_without_editing_it(self):
        import native

        with (patch.object(native, "settings", return_value={"input_delay": [0, 1, 0]}),
              patch.object(native.routes, "tr_close"), patch.object(native.routes, "tr_goto"),
              patch.object(native, "menu", return_value=SimpleNamespace(values={"row_id": "input_delay", "list.value": "2"})),
              patch.object(native, "tap_menu") as edit, self.assertRaisesRegex(ValueError, "baseline differ"),
              native.restoring(None, {"settings": []}) as adjust):
            adjust("input_delay", (0,), "number", native.DISPLAY, ("0", "1", "2"))
        edit.assert_not_called()

    def test_mash_trigger_checklist_uses_only_the_shared_setter_for_navigation(self):
        import native

        previous, target = [1, 1, 0], [1, 0, 0]
        with (patch.object(native.routes, "tr_goto") as goto,
              patch.object(native, "menu") as menu,
              patch.object(native.routes, "tr_set", return_value={"verified": target}) as setter):
            result = native.edit_option(None, native.CPU, "mash_triggers", "checklist", previous, target, None, False)
        self.assertEqual(result, target)
        setter.assert_called_once_with(None, page=native.CPU, path=["mash_triggers"], kind="checklist", value=target)
        goto.assert_not_called()
        menu.assert_not_called()

    def test_delay_tick_requires_the_correct_native_list_and_preserves_range_handles(self):
        import native

        row = "fast_fall_delay"
        original, target = [0, 0, 1], [1, 0, 0]
        for wrong in (False, True):
            current = {"row_id": row}
            ticks = original.copy()
            def press(ctx, here, button):
                nonlocal current
                if "list" not in current:
                    current = {"list": f"popup/{row}", "list.count": "5", "list.index": "0"}
                elif button == "main-menu-down":
                    current["list.index"] = str((int(current["list.index"]) + 1) % 5)
                    if wrong:
                        current["list"] = "popup/throw_delay"
                elif button == "tap-a1":
                    index = int(current["list.index"])
                    self.assertLess(index, 3)
                    ticks[index] ^= 1
                return SimpleNamespace(values=current.copy())
            with (self.subTest(wrong=wrong),
                  patch.object(native, "settings", side_effect=lambda _, **kwargs: {row: ticks.copy()}),
                  patch.object(native.routes, "tr_close"), patch.object(native.routes, "tr_goto"),
                  patch.object(native.routes, "LogCursor"), patch.object(native.routes, "instance_path"),
                  patch.object(native.routes, "_wait_writer"),
                  patch.object(native, "menu", return_value=SimpleNamespace(values={"row_id": row})),
                  patch.object(native, "tap_menu", side_effect=press)):
                if wrong:
                    with self.assertRaisesRegex(ValueError, "wrong native delay list"):
                        native.set_option(None, native.CPU, row, "checklist", target)
                    self.assertEqual(ticks, [1, 0, 1])
                else:
                    native.set_option(None, native.CPU, row, "checklist", target)
                    self.assertEqual(ticks, target)
        for ticks, limits in (([2, 0, 1], []), (original, [5, 10])):
            with (patch.object(native, "settings", return_value={row: ticks, row + "_range": limits}),
                  patch.object(native.routes, "tr_goto") as enter, self.assertRaisesRegex(ValueError, "range or weights")):
                native.set_option(None, native.CPU, row, "checklist", target)
            enter.assert_not_called()

    def test_fast_fall_admits_the_release_encoding_for_an_unset_range(self):
        from contextlib import nullcontext
        import rows_timing

        for limits in ({}, {"fast_fall_delay_range": []}, {"fast_fall_delay_range": [0, 10]}):
            config = {"fast_fall_delay": [0] * 31, **limits}
            with (patch.object(rows_timing, "taking", return_value=nullcontext(({"samples": {}}, MagicMock()))),
                  patch.object(rows_timing, "restoring", return_value=nullcontext(MagicMock())),
                  patch.object(rows_timing, "normal_speed"), patch.object(rows_timing, "quarter", return_value=nullcontext()),
                  patch.object(rows_timing, "settings", return_value=config), patch.object(rows_timing, "jump") as jump):
                if limits.get("fast_fall_delay_range"):
                    with self.assertRaisesRegex(ValueError, "inherited range"):
                        rows_timing.fast_fall(None)
                    jump.assert_not_called()
                else:
                    rows_timing.fast_fall(None)
                    self.assertEqual(jump.call_count, 4)

    def test_partial_speed_change_restores_only_after_normal_is_identified(self):
        import rows_timing

        for admitted in (True, False):
            def fail(ctx, direction, expected, on_observed):
                if admitted:
                    on_observed({"boot": "native-before"})
                raise RuntimeError("missing speed readback")
            with (patch("native.speed", side_effect=fail),
                  patch("native.normal_speed") as restore, self.assertRaises(RuntimeError),
                  rows_timing.quarter(None)):
                self.fail("partial speed setup entered the trial")
            if admitted:
                restore.assert_called_once_with(None, restore=True, boot="native-before")
            else:
                restore.assert_not_called()

    def test_restore_speed_reads_each_remaining_native_step(self):
        from contextlib import nullcontext
        import native

        for start, label in enumerate(native.SPEED_LABELS):
            def plate(value):
                return {"values": {"notice.body": value}}
            normal = native.SPEED_LABELS.index("x1")
            step = 1 if start < normal else -1
            remaining = [native.SPEED_LABELS[i] for i in range(start + step, normal + step, step)]
            replies = [plate(label), *(plate(value) for value in remaining), plate("")]
            ctx = MagicMock()
            with (patch.object(native, "speed_chord", return_value=nullcontext()),
                  patch.object(native.time, "sleep"),
                  patch.object(native, "speed_popup", side_effect=replies) as popup):
                native.normal_speed(ctx, restore=True)
            self.assertEqual([call.args[1] for call in popup.call_args_list], [native.SPEED_LABELS, *remaining, None])
            self.assertEqual([call.args for call in ctx.press.call_args_list], [("right" if step == 1 else "left", 108)] * len(remaining))

    def test_switch_settings_use_a_fresh_bridge_file(self):
        import native

        with (patch.object(native.routes, "on_switch", return_value=True),
              patch.object(native.routes, "_fetch_settings", side_effect=[b'{"menu":{"x":[1]}}', b'{"menu":{"x":[2]}}'])):
            self.assertEqual([native.settings(None)["x"] for _ in range(2)], [[1], [2]])

    def test_constant_on_slowdown_cannot_pass_for_progressive_staling(self):
        from contextlib import nullcontext
        import rows_timing

        for late in (30, 45):
            fresh = [(10, 14)] * 6
            on = [(28, 32)] * 3 + [(late - 2, late + 2)] * 3
            with (patch.object(rows_timing, "taking", return_value=nullcontext(({"samples": {}}, MagicMock()))),
                  patch.object(rows_timing, "restoring", return_value=nullcontext(MagicMock())),
                  patch.object(rows_timing, "reset"), patch.object(rows_timing, "witness_dodge_reset"),
                  patch.object(rows_timing, "dodge_series", side_effect=[fresh, on, fresh])):
                if late == 30:
                    with self.assertRaisesRegex(ValueError, "late On dodges"):
                        rows_timing.dodge_staling(None)
                else:
                    rows_timing.dodge_staling(None)



class PhysicalAdapterTests(unittest.TestCase):
    def test_taunts_records_machine_effect_only_for_real_native_outcomes_on_both_backends(self):
        from contextlib import nullcontext
        import runner

        spec = importlib.util.spec_from_file_location("cpu_vis_taunts_materializer", PACKET / "materialize.py")
        maker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(maker)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pins = root / "pins.json"
            plugins = {f"fixture{i}.nro": "0" * 64 for i in range(19)}
            plugins.update({"libtraining_rooms.nro": maker.TRAINING, "libssbu_hw_bridge.nro": maker.BRIDGE})
            pins.write_text(json.dumps({"plugins": plugins}))
            for instance, hardware in (("offline", False), ("sw", True)):
                packet = root / instance
                plan = maker.materialize(packet, instance, root, root, pins, hardware=hardware)
                manifest = packet / "rows.json"
                row = next(row for row in plan["rows"] if row["id"] == "display-taunts")
                step = row["steps"][0]
                cases = (([0, 1], None), ([1, 0], None), ([1, 0], "first"), ([0, 1], "last"))
                for index, (before, failure) in enumerate(cases):
                    with self.subTest(instance=instance, before=before, failure=failure):
                        # Drive the materialized hook and receipt with separate staged and stored values.
                        hook = runner.load_step(packet, step["run"])
                        proof = {}
                        fixture = TauntControls(before)
                        statuses = [0, int(failure == "first") * 471, 0, 0, 0, 0, 0,
                                    0 if failure == "last" else 471]
                        frames = [sample(i + 1, status) for i, status in enumerate(statuses)]
                        out = root / f"{instance}-taunts-{index}"
                        engine = runner.Runner(manifest, {instance: {"socket": "fake"}}, out, 15,
                                               client_factory=lambda _: MagicMock())
                        presses = []

                        def press(ctx, button, hold):
                            wanted = [0, 1] if len(presses) < 3 else [1, 0]
                            self.assertFalse(fixture.open)
                            self.assertEqual(fixture.visible, wanted)
                            self.assertEqual(fixture.persisted, wanted)
                            presses.append((button, hold))

                        with (fixture.boundary(hook.__globals__["routes"]),
                              patch("runner.load_step", return_value=hook),
                              patch.object(runner.StepContext, "press", press),
                              patch.dict(hook.__globals__, {
                                  "taking": MagicMock(return_value=nullcontext((proof, MagicMock()))),
                                  "settings": fixture.settings,
                                  "roles": MagicMock(return_value=frames[0]),
                                  "action_positions": MagicMock(side_effect=frames),
                              }),
                              patch.object(engine, "session_start"),
                              patch.object(engine, "session_mark"),
                              patch.object(engine, "session_stop"),
                              patch.object(engine, "collect_failure_evidence", return_value=[]),
                              patch.object(engine, "stop_input")):
                            if failure is None:
                                engine.run(only={"display-taunts"})
                            else:
                                with self.assertRaisesRegex(ValueError, "Taunt or idle control"):
                                    engine.run(only={"display-taunts"})
                        receipt = json.loads((out / "display-taunts.json").read_bytes())
                        if failure is None:
                            self.assertEqual(receipt["status"], "PASS")
                            self.assertEqual(receipt["effects_passed"], ["run:rows_display.py:taunts"])
                            self.assertEqual(receipt["blockers"], [])
                            self.assertGreater(proof["on-up"]["after"][0]["frame"], proof["on-up"]["before"][0]["frame"])
                        else:
                            self.assertEqual(receipt["status"], "FAILED")
                            self.assertIn("Taunt or idle control", receipt["error"])
                            self.assertFalse(receipt.get("effects_passed"))
                        self.assertNotIn("visual_read", receipt)
                        self.assertEqual(presses, [("up", 80)] if failure == "first" else
                                         [(key, 80) for key in ("up", "left", "down", "up")])
                        self.assertEqual(proof["restore"], before)
                        self.assertEqual(fixture.persisted, before)
                        self.assertEqual(fixture.visible, before)
                        self.assertFalse(fixture.open)


    def test_respawn_checks_both_native_revivals_and_rejects_missing_off_ko(self):
        from contextlib import nullcontext
        import runner

        def p1(frame, status=0, x=0, y=0, situation=0):
            return [{"kind": 8, "frame": frame, "status": status, "x": x, "y": y,
                     "situation": situation, "dmg": 0, "lr": 1}]

        spec = importlib.util.spec_from_file_location("cpu_vis_respawn_materializer", PACKET / "materialize.py")
        maker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(maker)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pins = root / "pins.json"
            plugins = {f"fixture{i}.nro": "0" * 64 for i in range(19)}
            plugins.update({"libtraining_rooms.nro": maker.TRAINING, "libssbu_hw_bridge.nro": maker.BRIDGE})
            pins.write_text(json.dumps({"plugins": plugins}))
            for instance, hardware in (("offline", False), ("sw", True)):
                packet = root / instance
                plan = maker.materialize(packet, instance, root, root, pins, hardware=hardware)
                row = next(row for row in plan["rows"] if row["id"] == "fighters-respawn")
                hook = runner.load_step(packet, row["steps"][0]["run"])
                for off_ko in (False, True):
                    with self.subTest(backend=instance, off_ko=off_ko):
                        baseline = p1(100, x=-40, y=24.129)
                        on = [p1(180, 470, -146, -145.306, 1), p1(200, 182, 0, 70, 1),
                              p1(221, 182, 0, 70, 1)]
                        off = [p1(300, 470 if off_ko else 14, -146, -145.306, 1),
                               p1(310, 14, 0, 55, 1), p1(321, 22, 0, 47.199), p1(333, 0, 0, 47.199)]
                        proof = {"samples": {}}
                        adjust, calls = MagicMock(), MagicMock()

                        def observe(_ctx, output, _read, seconds):
                            if seconds == 5:
                                output.extend(on if output is proof["samples"]["on"] else off)

                        out = root / f"{instance}-respawn-{off_ko}"
                        engine = runner.Runner(packet / "rows.json", {instance: {"socket": "fake"}}, out, 15,
                                               client_factory=lambda _: MagicMock())
                        with (patch.object(runner, "load_step", return_value=hook),
                              patch.object(runner.StepContext, "call", calls),
                              patch.dict(hook.__globals__, {
                                  "taking": MagicMock(return_value=nullcontext((proof, MagicMock()))),
                                  "restoring": MagicMock(return_value=nullcontext(adjust)),
                                  "reset": MagicMock(return_value=baseline),
                                  "action_positions": MagicMock(return_value=baseline),
                                  "observe": observe,
                              }), patch.object(hook.__globals__["routes"], "tr_close"),
                              patch.object(engine, "session_start"),
                              patch.object(engine, "session_mark"),
                              patch.object(engine, "session_stop"),
                              patch.object(engine, "collect_failure_evidence", return_value=[]),
                              patch.object(engine, "stop_input")):
                            if off_ko:
                                engine.run(only={row["id"]})
                            else:
                                with self.assertRaisesRegex(ValueError, "no fenced P1 blast-zone KO"):
                                    engine.run(only={row["id"]})
                        receipt = json.loads((out / (row["id"] + ".json")).read_text())
                        self.assertEqual(receipt["status"], "PASS" if off_ko else "FAILED")
                        self.assertNotIn("visual_read", receipt)
                        self.assertEqual(receipt.get("effects_passed", []),
                                         ["run:rows_items_respawn.py:respawn"] if off_ko else [])
                        self.assertEqual([call.args[1]["lease_ms"] for call in calls.call_args_list],
                                         [1550, 135, 1350, 100] * 2)

    def test_taunts_require_fresh_idle_controls_and_an_actual_up_taunt(self):
        import rows_display
        for status, frame, valid in ((0, 8, False), (471, 7, False), (471, 8, True)):
            with self.subTest(status=status, frame=frame):
                inputs = MagicMock()
                select_taunts, confirm_closed = MagicMock(), MagicMock()
                samples = [sample(i + 1) for i in range(7)] + [sample(frame, status)]
                with (patch.object(rows_display, "roles", return_value=samples[0]),
                      patch.object(rows_display, "action_positions", side_effect=samples)):
                    if valid:
                        rows_display.gameplay_taunts(inputs, {}, MagicMock(), select_taunts, confirm_closed)
                    else:
                        with self.assertRaisesRegex(ValueError, "Taunt or idle"):
                            rows_display.gameplay_taunts(inputs, {}, MagicMock(), select_taunts, confirm_closed)
                self.assertEqual([call.args for call in inputs.press.call_args_list],
                                 [(key, 80) for key in ("up", "left", "down", "up")])
                self.assertEqual([call.args[0] for call in select_taunts.call_args_list], [[0, 1], [1, 0]])
                self.assertEqual(confirm_closed.call_count, 4)

    def test_card_virtual_jump_uses_the_r_binding(self):
        import native

        with patch.object(native.routes, "on_switch", return_value=False):
            self.assertEqual(native.action_button(None, "jump"), "r")

    def test_approach_adjusts_a_gap_outside_requested_match_window(self):
        from native import approach

        ctx = MagicMock()
        wide = sample(1, x=11.769093)
        matched = sample(2, x=10.8)
        states = iter((wide, wide, matched))
        with patch("native.time.sleep"):
            self.assertEqual(approach(ctx, lambda: next(states), distance=10.689905, spacing=1), matched)
        ctx.stick.assert_called_once_with(.55, 0, 65)

    def test_approach_verifies_side_platform_before_qualifying_contact(self):
        import native
        p1_under = actor(10, x=31.467415, y=.010259508, kind=8)
        cpu = actor(10, x=40.71685, y=24.129, kind=2)
        p1_landed = dict(p1_under, y=cpu["y"], frame=66)
        states = iter(([p1_under, cpu], [p1_under, cpu], [p1_landed, dict(cpu, frame=66)]))
        with patch.object(native, "tap_action") as press, patch.object(native.time, "sleep"):
            self.assertEqual(native.approach(None, lambda: next(states))[0], p1_landed)
            press.assert_called_once_with(None, "jump", 145)

    def test_gameplay_binding_requires_current_boot_and_native_witness(self):
        import native
        with TemporaryDirectory() as directory:
            run = Path(directory)
            runner = SimpleNamespace(out=run / "exports" / "out", session_checks=SimpleNamespace(directory=run))
            ctx = SimpleNamespace(runner=runner, instance={"hardware": True, "socket": "switch://owned",
                                                           "bridge_log": str(run / "transport" / "bridge.log")})
            (run / "journal.json").write_text(json.dumps({"physical_identity": {"boot": "current"}}))
            path = run / "control-mapping.json"
            receipt = {"boot": "current", "bindings": {"attack": "x"}, "buttons": {"x": {"action": "attack"}}}
            path.write_text(json.dumps(receipt))
            self.assertEqual(native.action_button(ctx, "attack"), "x")
            with self.assertRaisesRegex(RuntimeError, "no measured"):
                native.action_button(ctx, "special")
            receipt["boot"] = "former"
            path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(RuntimeError, "different physical boot"):
                native.action_button(ctx, "attack")
            receipt["boot"] = "current"
            receipt["buttons"]["x"]["action"] = "jump"
            path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(RuntimeError, "no measured"):
                native.action_button(ctx, "attack")

    def test_physical_take_uses_existing_row_without_eden_calls(self):
        import native
        with TemporaryDirectory() as directory:
            root = Path(directory)
            row = "cpu-crouch"
            marks = []
            runner = SimpleNamespace(session_checks=True, current_row={"id": row},
                                     session_file={"row": row, "path": "owned-crouch.mp4", "file_rec_ms": 100})

            def call(method, params):
                self.assertEqual(method, "recording.session_mark")
                marks.append(params["label"])
                return {"active": True, "rec_ms": 100 + len(marks)}

            ctx = SimpleNamespace(instance={"hardware": True}, row_dir=str(root), runner=runner, call=call)
            with patch.object(native.film.time, "sleep"):
                with native.taking(ctx, "crouch", 120) as (witness, mark):
                    mark("CPU crouches")
            self.assertEqual(marks, ["cpu-crouch:crouch:take-start", "cpu-crouch:crouch:CPU crouches",
                                     "cpu-crouch:crouch:take-end"])
            receipt = witness["capture"]
            self.assertTrue(receipt["pending_finalization"])
            self.assertEqual(receipt["source"], "owned-crouch.mp4")
            self.assertEqual(witness["cues"], [{"label": "CPU crouches"}])
            runner.session_file["path"] = "different-file.mp4"
            self.assertFalse(native.film.session_row_receipt(ctx, receipt))



class CpuMachineOutcomeTests(unittest.TestCase):
    def test_machine_rows_acknowledge_only_passing_native_gates_on_both_backends(self):
        import runner

        def grab(released):
            return [sample(10), sample(20, 55), sample(30, 56, 65), sample(released, 62, 68)]

        caught = [sample(10), sample(20, 39, 71, damage=1.764), sample(30, 65, 56, damage=1.764)]

        def throw(delay):
            result = sample(30 + delay, 70, 64, damage=1.764)
            result[0].update(x=16, dmg=6.93)
            return predicates.grab_response([*caught, result], "throw")

        def pummel(repeated):
            first, second = [sample(frame, 67, 61, damage=1.764) for frame in (52, 88)]
            first[0]["dmg"] = 1.638
            second[0]["dmg"] = 3.058 if repeated else 1.638
            return predicates.grab_response([*caught, first, second], "pummel")

        neutral = smash([(155, 34, 19, 11.8, True), (189, 0, 19, .01, False)],
                        start=40, after_damage=57.64)
        up_recovery = [(155, 34, 20, 61.8, True), (188, 34, 22, 66, True)]

        def tech(crossed):
            trace = smash([(151, 104, 15, .01, False), (173, 104, -12 if crossed else 12, .01, False)])
            return predicates.floor_recovery(trace, "roll")

        def rolls(recovered):
            forward = [sample(1, x=20), sample(24, cpu=32, x=20), sample(62, x=10),
                       sample(85, cpu=32, x=10), sample(113, x=0), sample(469, x=0)]
            backward = [sample(1, x=0), sample(24, cpu=33, x=0), sample(62, x=10),
                        sample(85, cpu=33, x=10), sample(113, x=20), sample(469, x=20)]
            if not recovered:
                forward = [sample(frame, cpu=32, x=20) for frame in (1, 24, 62, 85, 113, 469)]
            return {"Forwards": predicates.roll_cycles(forward, True),
                    "Backwards": predicates.roll_cycles(backward, False)}

        native_results = {
            "cpu-clatter": lambda passed: predicates.clatter(grab(121), grab(49 if passed else 122)),
            "cpu-throw": lambda passed: throw(60 if passed else 52),
            "cpu-pummel": pummel,
            "cpu-air-dodge": lambda passed: predicates.air_dodge(
                neutral, smash(up_recovery, start=40, after_damage=57.64 if passed else 57.7576)),
            "cpu-tech-roll": tech,
            "cpu-autonomous-rolls": rolls,
        }
        self.assertEqual(set(native_results), CPU_MACHINE_ROWS)

        spec = importlib.util.spec_from_file_location("cpu_machine_materializer", PACKET / "materialize.py")
        maker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(maker)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pins = root / "pins.json"
            plugins = {f"fixture{i}.nro": "0" * 64 for i in range(19)}
            plugins.update({"libtraining_rooms.nro": maker.TRAINING, "libssbu_hw_bridge.nro": maker.BRIDGE})
            pins.write_text(json.dumps({"plugins": plugins}))
            for instance, hardware in (("offline", False), ("sw", True)):
                packet = root / instance
                plan = maker.materialize(packet, instance, root, root, pins, hardware=hardware)
                for row in plan["rows"]:
                    row_id = row["id"]
                    if row_id not in CPU_MACHINE_ROWS:
                        continue
                    step = row["steps"][0]
                    for passed in (False, True):
                        with self.subTest(row=row_id, backend=instance, passed=passed):
                            out = root / f"{instance}-{row_id}-{passed}"
                            engine = runner.Runner(packet / "rows.json", {instance: {"socket": "fake"}},
                                                   out, 15, client_factory=lambda _: MagicMock())

                            def hook(_ctx, **_args):
                                # Retain the row's native predicate. Supply the checked position traces instead of IO.
                                return {"gate": native_results[row_id](passed)}

                            with (patch.object(runner, "load_step", return_value=hook),
                                  patch.object(engine, "session_start"), patch.object(engine, "session_mark"),
                                  patch.object(engine, "session_stop"), patch.object(engine, "stop_input"),
                                  patch.object(engine, "collect_failure_evidence", return_value=[])):
                                if passed:
                                    engine.run(only={row_id})
                                else:
                                    with self.assertRaises(ValueError):
                                        engine.run(only={row_id})
                            receipt = json.loads((out / f"{row_id}.json").read_bytes())
                            self.assertEqual(receipt["status"], "PASS" if passed else "FAILED")
                            self.assertNotIn("visual_read", receipt)
                            self.assertEqual(receipt.get("effects_passed", []),
                                             [f"run:{step['run']}"] if passed else [])
                            if passed:
                                self.assertEqual(receipt["blockers"], [])


if __name__ == "__main__":
    unittest.main()
