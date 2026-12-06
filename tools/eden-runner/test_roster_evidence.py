"""Regression witnesses for overnight roster procedures. No device IO."""
import json
import sys
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "library/packets/hw-roster"), str(HERE / "library/packets/tr-smoke")]
import original_climbers
import preload
import roster
import switch_hw


class RosterEvidence(unittest.TestCase):
    def test_identity_cycle_declarations_grade_the_native_hook_and_propagate_failure(self):
        import runner

        packet = HERE / "library/packets/hw-roster"
        plan = json.loads((packet / "rows.json").read_bytes())
        names = {"cycle-player-enabled", "cycle-player-numbered", "cycle-cpu-singleton",
                 "cycle-cpu-solo", "cycle-player-solo"}
        rows = {row["id"]: row for row in plan["rows"] if row["id"] in names}
        self.assertEqual(set(rows), names)
        for key, row in rows.items():
            with self.subTest(row=key):
                tool = object.__new__(runner.Runner)
                tool.plan, tool.base, tool.current_row = plan, packet, row
                tool.instances, tool.row_dir = {"offline": {}}, packet
                tool.effects_passed, tool.empty_effect_hooks, tool.unverified_hooks = [], [], []
                step, = row["steps"]
                good = {"restored_fighters": {"frame": 777}, "settings_after_sha256": "original"}
                with patch.object(runner, "load_step", return_value=Mock(return_value=good)):
                    tool._step_run("offline", step)
                self.assertEqual(tool.passed_status({}), "PASS")
                tool.effects_passed.clear()
                with patch.object(runner, "load_step", return_value=Mock(side_effect=RuntimeError("wrong fighter"))):
                    with self.assertRaisesRegex(RuntimeError, "wrong fighter"):
                        tool._step_run("offline", step)
                self.assertFalse(tool.effects_passed)

    def test_numbered_cycle_refuses_wrong_opposite_fighter_on_either_seat(self):
        for seat in (0, 1):
            expected = roster.seat_kinds(seat, 75)
            wrong = list(expected)
            wrong[1 - seat] = 1
            sample = {"positions": {i: {"kind": kind} for i, kind in enumerate(wrong)}}
            with self.subTest(seat=seat), patch.object(roster.routes, "fenced_positions", return_value=sample), \
                    patch.object(roster.time, "monotonic", side_effect=[0, 0, 0, 0, 29]), \
                    patch.object(roster.time, "sleep"):
                with self.assertRaisesRegex(RuntimeError, "Expected the settled native roster"):
                    roster.cycle(Mock(), seat, 75)

    def test_setup_declares_settings_and_events_before_the_first_pick(self):
        import console_rows

        rows = json.loads((HERE / "library/packets/hw-roster/rows.json").read_bytes())["rows"]
        setup = rows[0]
        self.assertEqual(setup["id"], "roster-training")
        self.assertEqual({item["path"]: item["restore"] for item in console_rows.footprint(setup)},
                         {"settings.json": "baseline", "events.log": "baseline"})

    def test_cpu_edits_stop_before_the_first_cell_when_the_role_tap_is_unconfirmed(self):
        ctx = Mock()
        with (patch.object(roster, "open_grid", return_value={"ack": "12"}) as opened,
              patch.object(roster, "menu", side_effect=RuntimeError("unconfirmed role tap")) as read,
              patch.object(roster, "touch") as pulse,
              patch.object(roster, "cell") as cell):
            with self.assertRaisesRegex(RuntimeError, "unconfirmed role tap"):
                roster.modify_list(ctx, 1, [("a", "All")])
        opened.assert_called_once_with(ctx, "player_roster")
        read.assert_called_once_with(ctx, open=1, page="fighters_stages", depth=1,
                                     ack=13, **{"ack.result": "handled"})
        pulse.assert_called_once_with(ctx, "zr")
        cell.assert_not_called()

    def test_restore_lists_does_not_reset_the_untouched_custom_player_roster(self):
        catalog = roster.routes.tables()["roster_catalog"]

        def packed(order, forms=None):
            ranks = {name: i for i, name in enumerate(order, 1)}
            return [0, *(ranks.get(f["name"], 0) for f in catalog),
                    *((forms or {}).get(f["name"], 0) for f in catalog)]

        wanted = {"player_roster": packed(["Olimar"], {"Olimar": 2}),
                  "cpu_roster": packed(["Mario", "Link"])}
        defaults = {"player_roster": packed(["Mario"]), "cpu_roster": wanted["cpu_roster"]}
        live = {**wanted, "cpu_roster": packed(["Ness"])}

        def settings(_ctx):
            return json.dumps({"menu": live, "defaults_menu": defaults}).encode()

        baseline = json.dumps({"menu": wanted, "defaults_menu": defaults}).encode()
        ctx = Mock(roster_entry=baseline, roster_edits={"cpu_roster": live["cpu_roster"].copy()})
        with (patch.object(roster, "settings", side_effect=settings),
              patch.object(roster, "root_row", return_value={"ack": "100"}),
              patch.object(roster, "menu_tap", side_effect=lambda *_a, **_kw: live.update(defaults)) as reset,
              patch.object(roster.routes, "tr_close"),
              patch.object(roster, "modify_list",
                           side_effect=lambda _ctx, seat, ops: live.update({roster.ROLE_ROSTERS[seat]: packed(
                               [name for press, name in ops if press == "a" and name != "All"])})) as edit):
            roster.restore_lists(ctx, baseline)
        reset.assert_not_called()
        edit.assert_called_once_with(ctx, 1, [("a", "All"), ("a", "Mario"), ("a", "Link")])
        self.assertEqual(live, wanted)

    def test_numbered_player_failure_preserves_another_roster_selection(self):
        catalog = roster.routes.tables()["roster_catalog"]
        factory = [1] + [0] * (2 * len(catalog))

        def packed(names):
            if names == ["All"]:
                return factory.copy()
            ranks = {name: i for i, name in enumerate(names, 1)}
            return [0, *(ranks.get(f["name"], 0) for f in catalog), *([0] * len(catalog))]

        for foreign_seat in (0, 1):
            with self.subTest(foreign_seat=foreign_seat), ExitStack() as stack:
                ctx = Mock()
                live = {key: factory.copy() for key in roster.ROLE_ROSTERS}
                live["trio_practice"] = [0, 1]
                affected = roster.ROLE_ROSTERS[foreign_seat]
                foreign = packed(["Yoshi"])
                writes = []

                def select(_ctx, seat, operations):
                    writes.append((seat, operations))
                    choices = [name for button, name in operations if button == "a" and name != "All"]
                    live[roster.ROLE_ROSTERS[seat]] = packed(choices or ["All"])

                def interrupt(*_):
                    live[affected] = foreign.copy()
                    raise RuntimeError("lost cycle reply after another selection")

                stack.enter_context(patch.object(roster, "settings", side_effect=lambda _: json.dumps({"menu": live}).encode()))
                stack.enter_context(patch.object(roster, "modify_list", side_effect=select))
                stack.enter_context(patch.object(roster, "cycle", side_effect=interrupt))
                for name in ("state", "menu", "settled", "pick", "swapping"):
                    stack.enter_context(patch.object(roster, name))
                stack.enter_context(patch.object(roster.film, "take", return_value=nullcontext(Mock())))
                stack.enter_context(patch.object(roster.routes, "tr_close"))
                reset = stack.enter_context(patch.object(roster, "menu_tap"))
                with self.assertRaisesRegex(RuntimeError, "lost cycle reply") as error:
                    roster.player_switch(ctx, numbered=True)
                reset.assert_not_called()
                self.assertEqual(live[affected], foreign)
                self.assertTrue(any("stopped checkout" in note for note in error.exception.__notes__))
                self.assertEqual([seat for seat, _ in writes], [0] if foreign_seat == 0 else [0, 0])
                if foreign_seat == 1:
                    self.assertEqual(live["player_roster"], factory)

    def test_form_rows_restore_after_a_lost_ack_post_selection(self):
        for row in ("palette", "members"):
            with self.subTest(row=row), ExitStack() as stack:
                ctx = Mock()
                live = [8, 2]
                baseline = b"admitted settings"
                result = {}
                failure = RuntimeError("selection applied, ACK lost")
                stack.enter_context(patch.object(roster, "evidence_start", return_value=(baseline, result)))
                stack.enter_context(patch.object(roster.film, "take", return_value=nullcontext(Mock())))
                stack.enter_context(patch.object(roster.course_io, "file_bytes", return_value=b""))
                stack.enter_context(patch.object(roster, "state"))
                stack.enter_context(patch.object(roster, "menu"))
                stack.enter_context(patch.object(roster.routes, "tr_close"))
                stack.enter_context(patch.object(roster, "pick_grid"))
                stack.enter_context(patch.object(roster, "advance_preview"))

                def pick(_ctx, seat, name):
                    live[seat] = {"Hero": 83, "Pikachu": 8}[name]
                    if name == "Hero":
                        raise failure

                def apply(_ctx, _tile):
                    live[0] = 36
                    raise failure

                stack.enter_context(patch.object(roster, "pick", side_effect=pick))
                stack.enter_context(patch.object(roster, "apply", side_effect=apply))
                end = stack.enter_context(patch.object(roster, "evidence_end"))
                with self.assertRaises(RuntimeError) as raised:
                    if row == "palette":
                        roster.palette(ctx, "Hero", 0, [0, 1, 2, 3])
                    else:
                        roster.members(ctx, "PokemonTrainer", [36, 37, 38])
                self.assertIs(raised.exception, failure)
                self.assertEqual(live, [8, 2])
                end.assert_called_once_with(ctx, baseline, result)

    def test_singleton_restores_after_a_failed_cycle_and_keeps_the_failure(self):
        ctx = Mock()
        ctx.runner.parity_boots = {ctx.on: "boot"}
        original = b"fixture"
        failure = RuntimeError("wrong CPU after chord")
        with (patch.object(roster, "evidence_start", return_value=(original, {})),
              patch.object(roster, "parked_cpu", return_value=22),
              patch.object(roster, "set_list"), patch.object(roster, "cycle", side_effect=failure),
              patch.object(roster, "state"), patch.object(roster, "menu"),
              patch.object(roster.routes, "tr_close") as close,
              patch.object(roster, "pick") as pick, patch.object(roster, "restore_lists") as lists,
              patch.object(roster, "evidence_end"),
              patch.object(roster.film, "take", return_value=nullcontext(Mock()))):
            with self.assertRaises(RuntimeError) as raised:
                roster.singleton(ctx)
        self.assertIs(raised.exception, failure)
        close.assert_called_once_with(ctx)
        pick.assert_called_once_with(ctx, 1, "Link")
        lists.assert_called_once_with(ctx, original)

    def test_disabled_control_rejects_a_delayed_fighter_change(self):
        samples = [{"positions": {0: {"kind": kind}, 1: {"kind": 2}}} for kind in (0, 1)]
        with (patch.object(roster.routes, "fenced_positions", side_effect=samples),
              patch.object(roster.time, "sleep")):
            with self.assertRaisesRegex(RuntimeError, "Disabled Player Swapping changed"):
                roster.unchanged_roster(Mock(), [0, 2])

    def test_root_row_waits_for_handled_navigation_before_detecting_wrap(self):
        import fake_clock
        import test_setup_blocks

        with TemporaryDirectory() as tmp:
            ctx = SimpleNamespace(runner=SimpleNamespace(setup_metrics=None), row_dir=tmp, on="offline",
                                  instance={"bridge_log": str(Path(tmp) / "bridge.log")}, check_stop=lambda: None,
                                  clock=fake_clock.install(self, roster.routes, roster.routes.native_picker))
            io = test_setup_blocks.RowsIO(ctx)
            names = ["player_character", "cpu_character", "player_roster", "solo_popo_original", "player_kirby_hats"]
            io.page_rows = [(name, name.replace("_", " "), name) for name in names]
            io.page_index = 1
            io.update_focus()
            io.menu["list.value"] = "fixture value"
            read = io.read
            pending = False

            def send(direction, until=None):
                nonlocal pending
                if io.menu["row_id"] == "player_kirby_hats":
                    pending = True
                else:
                    test_setup_blocks.RowsIO.send(io, direction, until)

            def observe(provider, cap):
                nonlocal pending
                sample = read(provider, cap)
                if provider == "tr.menu" and pending:
                    pending = False
                    test_setup_blocks.RowsIO.send(io, "main-menu-down")
                return sample

            io.send, io.read = send, observe
            with patch.object(roster.routes, "BridgePickerIO", return_value=io), \
                    patch.object(roster, "touch", side_effect=lambda *args: send("main-menu-down")), \
                    patch.object(roster, "menu", side_effect=lambda *args, **kwargs: observe("tr.menu", 1).values):
                result = roster.root_row(ctx, "player_character")
            self.assertEqual(result["row_id"], "player_character")
            self.assertEqual(result["list.value"], "fixture value")
            self.assertEqual(io.actions, ["main-menu-down"] * 4)

    def test_singleton_uses_stock_css_seat_from_this_boot(self):
        with TemporaryDirectory() as tmp:
            setup = Path(tmp) / "roster-training"
            setup.mkdir()
            (setup / "routes-reach-training.json").write_text(json.dumps({
                "bridge_boot": "ab12", "phases": {"enter_training": {"roster": {"0": {"kind": 8}, "1": {"kind": 22}}}}}))
            ctx = SimpleNamespace(runner=SimpleNamespace(out=tmp))
            self.assertEqual(roster.parked_cpu(ctx, "ab12"), 22)
            with self.assertRaisesRegex(RuntimeError, "boot"):
                roster.parked_cpu(ctx, "different")

    def test_cycle_solo_uses_the_native_default_for_each_untouched_role(self):
        for seat, key in enumerate(("solo_popo_player_cycle", "solo_popo_cpu")):
            with self.subTest(seat=seat), ExitStack() as stack:
                ctx = Mock()
                other = roster.SOLO[1 - seat]
                live = {other: [1, 0], "trio_practice": [0, 1]}
                original = json.dumps({"menu": live}).encode()

                def press(_ctx, button):
                    self.assertEqual(button, "y")
                    live[key] = [0, 1] if live.get(key) == [1, 0] else [1, 0]

                def stub(obj, name, **kwargs):
                    return stack.enter_context(patch.object(obj, name, **kwargs))

                for name in ("set_list", "swapping", "pick", "partner", "partner_pair",
                             "cycle", "restore_lists", "close_grid", "evidence_end", "menu"):
                    stub(roster, name)
                stub(roster, "cell", return_value={"ack": "18"})
                stub(roster, "settings", side_effect=lambda _ctx: json.dumps({"menu": live}).encode())
                stub(roster, "evidence_start", return_value=(original, {}))
                grid = stub(roster, "roster_grid")
                buttons = stub(roster, "touch", side_effect=press)
                stub(roster.routes, "fighter_entry", return_value={"kind": 75, "tile": 15})
                stub(roster.film, "take", return_value=nullcontext(Mock()))
                stub(roster.routes, "_save", side_effect=lambda ctx, name, value: value)

                roster.solo(ctx, seat, False)
                grid.assert_not_called()
                result = roster.climber_cycle(ctx, seat)
                self.assertEqual([case["marked"] for case in result["cases"]], [True, False])
                self.assertEqual([call.args[1] for call in grid.call_args_list], [seat, seat])
                self.assertEqual(buttons.call_count, 2)
                self.assertEqual(live[key], [0, 1])
                self.assertEqual(live[other], [1, 0])

    def test_climber_warm_comparison_accepts_only_its_new_serialized_off_flag(self):
        def native(menu):
            return json.dumps({"menu": menu}, indent=2).encode()

        for seat, key in enumerate(("solo_popo_player_cycle", "solo_popo_cpu")):
            baseline = native({"solo_popo_original": [0, 1]})
            menu = {"solo_popo_original": [0, 1], key: [0, 1]}
            with self.subTest(seat=seat), patch.object(roster, "settled"):
                receipt = {}
                with patch.object(roster, "settings", return_value=native(menu)):
                    roster.evidence_end(None, baseline, receipt, solo_seat=seat)
                    self.assertEqual(receipt["settings_after_sha256"], roster.digest(native(menu)))
                    self.assertEqual(receipt["serialized_default_off"], key)
                    with self.assertRaisesRegex(RuntimeError, "original settings bytes"):
                        roster.evidence_end(None, baseline, {})
                with patch.object(roster, "settings", return_value=baseline):
                    roster.evidence_end(None, native(menu), {}, solo_seat=seat)
                for unexpected in (native({"solo_popo_original": [0, 1], roster.SOLO[1-seat]: [0, 1]}),
                                   native({**menu, "unrelated_flag": [0, 1]}),
                                   native({**menu, key: [1, 0]}),
                                   native({**menu, key: [False, True]}),
                                   native({**menu, roster.SOLO[1-seat]: [0, 1]}),
                                   native({**menu, "solo_popo_original": [1, 0]}),
                                   native(menu) + b"\n"):
                    with self.subTest(unexpected=unexpected), patch.object(roster, "settings", return_value=unexpected):
                        with self.assertRaisesRegex(RuntimeError, "original settings bytes"):
                            roster.evidence_end(None, baseline, {}, solo_seat=seat)

    def test_cycle_solo_requires_the_explicit_toggle_write(self):
        with ExitStack() as stack:
            for name in ("roster_grid", "cell", "menu_tap", "close_grid"):
                stack.enter_context(patch.object(roster, name))
            stack.enter_context(patch.object(roster.routes, "fighter_entry", return_value={"tile": 15}))
            stack.enter_context(patch.object(roster, "settings", side_effect=[
                b'{"menu":{"solo_popo_cpu":[1,0]}}', b'{"menu":{}}']))
            with self.assertRaisesRegex(RuntimeError, "Solo mark did not change"):
                roster.solo(Mock(), 1, False)

    def test_original_climbers_visible_uses_the_controlled_rosters_and_settled_partner(self):
        ctx = Mock()
        ctx.runner.plan = {"target": {"plugin": {"commit": "22126d5d"}}}
        baseline = b'{"menu":{"solo_popo_original":[0,1],"trio_practice":[0,1]}}'
        # On XPS the first callback after Solo On was paired. A later callback reported Solo.
        samples = [(87000, True), (87200, True), (87382, True), (87692, False),
                   (88000, False), (88500, True)]
        with ExitStack() as stack:
            def stub(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))

            stub(roster, "evidence_start", return_value=(baseline, {}))
            for name in ("pick_grid", "advance_preview", "apply", "settled", "restore_lists", "evidence_end"):
                stub(roster, name)
            lists = stub(roster, "set_list")
            swap = stub(roster, "swapping")
            stub(original_climbers, "enter")
            stub(original_climbers, "preference")
            stub(roster.routes, "fighter_entry", return_value={"kind": 75, "tile": 15})
            stub(roster.film, "take", return_value=nullcontext(Mock()))
            stub(roster.routes, "_save", side_effect=lambda ctx, name, value: value)
            stub(roster.routes.time, "sleep")
            state = stub(roster.routes, "native_state", side_effect=[
                {"roster": {0: {"kind": 75, "nana": nana}}, "roster_frames": {0: frame}}
                for frame, nana in samples])
            result = original_climbers.run(ctx, owned=False)
        self.assertEqual([call.args[1:] for call in lists.call_args_list],
                         [(0, ["Mr. Game & Watch", "Palutena", "Pikachu", "Kirby"]),
                          (1, ["Pikachu", "Kirby", "Bowser"])])
        self.assertEqual([call.args[1] for call in swap.call_args_list], [True, False])
        self.assertEqual([c["partner"]["frame"] for c in result["changes"]], [87692, 88500])
        self.assertTrue(all(call.kwargs["roster_entries"] == (0,) for call in state.call_args_list))

    def test_solo_requires_the_climber_on_the_selected_seat(self):
        with patch.object(roster.routes, "native_state", return_value={
                "roster": {1: {"kind": 2, "nana": False}}, "roster_frames": {1: 362245}}):
            with self.assertRaisesRegex(RuntimeError, "climber"):
                roster.partner(object(), 1, False)

    def test_wire_keeps_frame_on_request_for_numbered_pair(self):
        lines = ["[Bridge] req roster result=ok entries=0x2 frame=362244 wall=110",
                 "[Bridge] roster entry=1 kind=75 nana=false frame=362245 wall=120"]
        self.assertEqual(switch_hw.roster_response(lines, (1,), with_frames=True),
                         {1: {"kind": 75, "nana": False, "frame": 362245}})

    def test_climber_pair_requires_two_independent_frames(self):
        body = {"kind": 75, "nana": True}
        samples = [{"roster": {1: body}, "roster_frames": {1: frame}} for frame in (363986, 363986, 364045)]
        with patch.object(roster.routes, "native_state", side_effect=samples):
            self.assertEqual([s["frame"] for s in roster.partner_pair(object(), 1, True)], [363986, 364045])

    def test_preload_choice_walks_clamped_options_in_both_directions(self):
        for key, choices in preload.CHOICES.items():
            cases = [(len(choices) - 1, 0), (0, len(choices) - 1)]
            if key == "cycle_preload_ready_fighters":
                cases.append((choices.index("10"), choices.index("8")))
            for start, target in cases:
                with self.subTest(key=key, start=start, target=target), ExitStack() as mocks:
                    rows = list(preload.CHOICES)
                    row = -2   # Respawn, Loading group header, then its expanded rows.
                    index = start
                    ack = 438
                    actions = []
                    replies = []

                    def touch(_ctx, button):
                        nonlocal row, index, ack
                        if button == "down":
                            row += 1
                        else:
                            self.assertEqual(rows[row], key)
                            actions.append(button)
                            index = max(0, min(len(choices)-1, index + {"left": -1, "right": 1}[button]))
                        ack += 1

                    def menu(_ctx, **expected):
                        observed = {"open": "1", "depth": "0", "page": "fighters_stages", "ack": str(ack),
                                    "ack.result": "handled", "row_id": rows[row] if row >= 0 else "",
                                    "focus": "fighters_stages/-/20/row" if row == -1 else f"row/{row}",
                                    "list.value": f"<  {choices[index]}  >"}
                        for name, wanted in expected.items():
                            self.assertEqual(observed.get(name), str(wanted))
                        if "ack" in expected:
                            replies.append((expected["ack"], expected.get("ack.result")))
                        return observed

                    def settings(_ctx):
                        return json.dumps({"menu": {key: [int(i == index) for i in range(len(choices))]}}).encode()

                    for fn, effect in (("touch", touch), ("menu", menu), ("settings", settings)):
                        mocks.enter_context(patch.object(roster, fn, side_effect=effect))
                    mocks.enter_context(patch.object(roster, "root_row"))
                    mocks.enter_context(patch.object(preload.routes, "tr_close"))
                    preload.loading_choice(Mock(), key, target)
                    self.assertEqual(index, target)
                    self.assertEqual(actions, ["left" if target < start else "right"] * abs(target - start))
                    self.assertEqual(replies, [(n, "handled") for n in range(ack-len(actions)+1, ack+1)])

    def test_preload_grades_actual_prepress_cohort(self):
        for header, body, expected in [("Fighters", "Ready 8/8", "resident"),
                                      ("Fighters", "Loading 7/8", "refill"),
                                      ("CPU Character", "CPU fighter applied", "unconfirmed"),
                                      ("Fighters", "Ready 4/4", "unconfirmed")]:
            self.assertEqual(preload.prepress_class({"notice.header": header, "notice.body": body}), expected)

    def test_palette_comes_from_the_last_applied_costume(self):
        pattern = roster.palette_pattern("22126d5d", "p1", 0x53, 2, 1)
        line = "100 hw=1 path=form.palette build=22126d5d role=p1 kind=53 costume=02 from="
        self.assertIsNotNone(pattern.fullmatch(line + "01"))
        self.assertIsNone(pattern.fullmatch(line + "00"))

    def test_palette_applies_all_costumes_and_films_restored_zero(self):
        ctx = Mock()
        ctx.runner.plan = {"target": {"plugin": {"commit": "22126d5d"}}}
        cue = Mock()
        with ExitStack() as stack:
            def stub(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))
            for name in ("pick", "pick_grid", "advance_preview", "settled", "evidence_end"):
                stub(roster, name)
            stub(roster, "evidence_start", return_value=(b"{}", {}))
            stub(roster.course_io, "file_bytes", return_value=b"")
            stub(roster, "observed_palette", return_value="wire")
            stub(roster.routes, "fighter_entry", return_value={"tile": 76, "kind": 0x53})
            stub(roster.routes, "_save", side_effect=lambda ctx, name, value: value)
            stub(roster.film, "take", return_value=nullcontext(cue))
            stub(roster.time, "sleep")
            apply = stub(roster, "apply")
            result = roster.palette(ctx, "Hero", 0, [0, 1, 2, 3])
        self.assertEqual([a["costume"] for a in result["applications"]], [0, 1, 2, 3])
        self.assertEqual(apply.call_count, 5)
        self.assertEqual(result["restored_palette"]["costume"], 0)
        self.assertEqual(len([c for c in cue.call_args_list if "HUD" in c.args[0]]), 5)
        self.assertLessEqual(ctx.shot.call_count, 3)

    def test_cpu_palettes_start_from_c00_and_restore_css_c02(self):
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            ctx = Mock()
            ctx.runner.out = Path(tmp)
            ctx.runner.plan = {"target": {"plugin": {"commit": "22126d5d"}}}
            colours = {"Olimar": [0, 4], "Pikachu": [0, 6]}
            ids = {"Bowser Jr.": 0x3a, "Olimar": 0x2b, "Pikachu": 8, "Link": 2}
            live = {"name": "Link", "colour": 2, "group": 0}
            events, spent = [], set()

            def assign(name, group):
                old = live["colour"]
                if name == "Link":
                    colour = 2  # Ordinary return to this role's stock CSS palette.
                elif name == "Bowser Jr.":
                    colour = group  # Its native groups are singletons.
                elif name == "Pikachu":
                    colour = colours[name][group]
                else:
                    colour = 4 * group + old % 4
                key = name, group
                if name != "Link" and key not in spent:
                    events.append(f"{100 + len(events)} hw=1 path=form.palette build=22126d5d role=cpu "
                                  f"kind={ids[name]:02x} costume={colour:02x} from={old:02x}")
                    spent.add(key)
                live.update(name=name, colour=colour, group=group)

            def pick_cpu(_ctx, seat, name):
                self.assertEqual(seat, 1)
                assign(name, 0)
                return {"positions": {1: {"kind": ids[name]}}}

            def find_event(_ctx, before, pattern):
                hits = [line for line in events[len(before):] if pattern.fullmatch(line)]
                if len(hits) != 1:
                    raise RuntimeError(f"No new release event matched {pattern.pattern}; saw {events}")
                return hits[0]

            def stub(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))

            stub(roster, "evidence_start", return_value=(b"{}", {"ui": {"boot": "fresh-boot"}}))
            stub(roster, "pick", side_effect=pick_cpu)
            stub(roster, "pick_grid")
            stub(roster, "advance_preview", side_effect=lambda *_: live.update(group=(live["group"] + 1) % 2))
            stub(roster, "apply", side_effect=lambda *_: assign(live["name"], live["group"]))
            stub(roster, "settled")
            stub(roster, "evidence_end", side_effect=lambda *_: self.assertEqual((live["name"], live["colour"]), ("Link", 2)))
            stub(roster.routes, "fighter_entry", side_effect=lambda name: {"kind": ids[name], "tile": ids[name]})
            stub(roster.routes, "_save", side_effect=lambda ctx, name, value: value)
            stub(roster.course_io, "file_bytes", side_effect=lambda *_args, **_kw: "\n".join(events).encode())
            stub(roster.course_io, "new_event", side_effect=find_event)
            stub(roster.film, "take", return_value=nullcontext(Mock()))
            stub(roster.time, "sleep")
            for fighter in ("Olimar", "Pikachu"):
                ctx.row_dir = Path(tmp) / fighter
                ctx.row_dir.mkdir()
                result = roster.palette(ctx, fighter, 1, colours[fighter])
                self.assertTrue(result["applications"][0]["event"].endswith("costume=00 from=00"))
                self.assertTrue(result["cpu_palette_fixture"]["event"].endswith("kind=3a costume=00 from=02"))
            self.assertEqual(sum("kind=3a" in line for line in events), 1)

    def test_singleton_cycles_to_registered_original_twice(self):
        ctx = Mock()
        ctx.on = "offline"
        ctx.runner.parity_boots = {"offline": "physical-boot"}
        with ExitStack() as stack:
            def stub(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))
            stub(roster, "evidence_start", return_value=(b"{}", {}))
            original = stub(roster, "parked_cpu", return_value=22)
            for name in ("set_list", "pick", "restore_lists", "evidence_end"):
                stub(roster, name)
            cycle = stub(roster, "cycle", side_effect=lambda ctx, seat, kind: {"sample": kind})
            stub(roster.film, "take", return_value=nullcontext(Mock()))
            stub(roster.routes, "_save", side_effect=lambda ctx, name, value: value)
            result = roster.singleton(ctx)
        original.assert_called_once_with(ctx, "physical-boot")
        self.assertEqual([c.args[2] for c in cycle.call_args_list], [8, 22, 8, 22])
        self.assertEqual(result["css_original_cpu"], 22)

    def test_prior_event_cannot_qualify_a_new_apply(self):
        ctx = Mock()
        ctx.runner.plan = {"target": {"plugin": {"commit": "22126d5d"}}}
        old = "100 hw=1 path=form.palette build=22126d5d role=p1 kind=53 costume=02 from=01"
        with patch.object(roster.course_io, "new_event", side_effect=RuntimeError("No new release event matched")):
            with self.assertRaisesRegex(RuntimeError, "fresh guest"):
                roster.observed_palette(ctx, [old], "p1", 0x53, 2, 1)

    def test_prime_samples_the_five_seconds_from_dispatch_including_transient_ready(self):
        now = [100.]
        from threading import Event
        calls = []
        pressed = Event()
        def press(ctx):
            calls.append(now[0])
            pressed.set()

        def bodies(ctx):
            pressed.wait()
            now[0] += .5
            return {"frame": int(now[0] * 60), "positions": {0: {"kind": "8"}, 1: {"kind": "6"}}}

        def menu(ctx, **fields):
            if now[0] == 104.5:
                return {"notice.header": "Fighters", "notice.body": "Ready 8/8"}
            return {"notice.header": "CPU Character", "notice.body": "CPU fighter applied"}

        with patch.object(preload.time, "monotonic", side_effect=lambda: now[0]), \
                patch.object(preload, "press_cpu", side_effect=press), \
                patch.object(preload.routes, "fenced_positions", side_effect=bodies), \
                patch.object(preload.roster, "menu", side_effect=menu):
            trial = preload.prime_cpu(None, 6)
        self.assertEqual(calls, [100.])
        self.assertEqual(trial["press_monotonic"], 100.)
        self.assertEqual(trial["samples"][-1]["elapsed_s"], 5.)
        self.assertEqual([sample["elapsed_s"] for sample in trial["samples"]
                          if preload.prepress_class(sample["notice"]) == "resident"], [4.5])
        self.assertEqual(preload.prepress_class(trial["notice_after"]), "unconfirmed")

    def test_matched_presses_preserve_refill_cases(self):
        def notice(body):
            return {"notice.header": "Fighters", "notice.body": body}
        ctx = Mock()
        ctx.runner.parity_boots = {ctx.on: "owned-boot"}
        base = {"menu": {key: [1, 0] for key in (*preload.CHOICES, "trio_practice")}}
        with ExitStack() as stack:
            def stub(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))
            stub(roster, "evidence_start", return_value=(json.dumps(base).encode(), {}))
            actions = []
            stub(roster, "parked_cpu", return_value=2)
            for name in ("set_list", "pick"):
                stub(roster, name, side_effect=lambda ctx, *args, method=name, **kwargs:
                     actions.append((method, *args)) or {"kind": args[-1]})
            for name in ("swapping", "settled", "restore_lists", "evidence_end"):
                stub(roster, name)
            stub(preload, "slots", side_effect=lambda ctx, slots: actions.append(("slots", slots)))
            stub(preload, "loading_choice")
            first = stub(preload, "residence", return_value=notice("Ready 8/8"))
            primes = iter([notice("Ready 8/8 · Ready Fighters 8/9: 1 stays cold")] * 6 + [notice("Ready 8/8")])
            def prime(ctx, kind):
                actions.append(("cycle", 1, kind))
                seen = next(primes)
                return {"samples": [{"notice": seen}, {"notice": notice("")}], "notice_after": seen}
            stub(preload, "prime_cpu", side_effect=prime)
            stub(roster, "menu", side_effect=[notice(s) for s in (
                "Loading 7/8", "Loading 7/8", "Ready 8/8", "", "", "", "")])
            stub(preload, "measured", side_effect=lambda ctx, previous, kind, cue:
                 {"expected": kind, "observed_upper_seconds": .3})
            stub(preload.film, "take", return_value=nullcontext(Mock()))
            stub(preload.routes, "_save", side_effect=lambda ctx, name, value: value)
            stub(preload.time, "sleep")
            result = preload.run(ctx, matched=True)
        four = ["Dark Samus", "Yoshi", "Kirby", "Fox"]
        self.assertEqual(actions[:15], [
            ("slots", 0), ("set_list", 0, ["Pikachu"]), ("set_list", 1, four + ["Pikachu"]),
            ("pick", 1, "Samus"), ("slots", 5), *(("cycle", 1, kind) for kind in (4, 5, 6, 7, 8, 2)),
            ("set_list", 1, four), ("pick", 1, "Samus"), ("cycle", 1, 4), ("pick", 1, "Samus")])
        self.assertEqual(len(result["five_name_preparatory"]), 6)
        self.assertEqual(preload.prepress_class(result["five_name_preparatory"][-1]["notice_after"]), "unconfirmed")
        first.assert_called_once()
        self.assertEqual([row["cohort"] for row in result["native_pairs"]],
                         ["resident", "refill", "refill", "resident"])
