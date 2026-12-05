from pathlib import Path
import tempfile
from contextlib import nullcontext
import unittest
from unittest.mock import Mock, patch

import console_provider_smoke as smoke
import console_session as session

BOOT = "0x0123456789abcdef"


def state(values):
    return {"boot": BOOT, "values": values}


class ProviderChecks(unittest.TestCase):
    def test_new_ldn_fields_may_be_unknown_but_all_must_be_exported(self):
        ui = {key: "unknown" for key in smoke.JOIN_FIELDS}
        providers = {key: {"version": "1"} for key in smoke.REQUIRED_PROVIDERS}
        self.assertEqual(smoke.missing_exports(ui, providers), [])
        ui.pop("ldn.prompt.ready")
        providers.pop("tr.practice")
        self.assertEqual(smoke.missing_exports(ui, providers),
                         ["provider tr.practice", "ssbu.ui.ldn.prompt.ready"])

    def test_provider_list_fence_requires_exact_boot_and_count(self):
        obs = Mock(boot=BOOT)

        def reply(_, consume):
            self.assertIsNone(consume("[Bridge] provider name=ssbu.ui version=1"))
            return consume(f"[Bridge] req providers result=ok count=1 boot={BOOT}")

        obs.request.side_effect = reply
        self.assertEqual(list(smoke.providers(obs)), ["ssbu.ui"])
        obs.request.side_effect = lambda _, consume: consume(
            "[Bridge] req providers result=ok count=0 boot=0x1234")
        with self.assertRaisesRegex(RuntimeError, "boot"):
            smoke.providers(obs)
        obs.request.side_effect = lambda _, consume: consume(
            f"[Bridge] req providers result=ok count=1 boot={BOOT}")
        with self.assertRaisesRegex(RuntimeError, "count"):
            smoke.providers(obs)

    @patch.object(smoke, "snapshot")
    @patch.object(smoke.routes, "reach_training")
    @patch.object(smoke.routes, "back_to_main")
    @patch.object(smoke.routes, "to_main", return_value={"screen": "main"})
    @patch.object(smoke.routes, "main_menu_step")
    def test_missing_fields_fail_only_after_safe_return_to_main(self, step, opening, to_main, training, snapshot):
        stable = {"ui": state({"screen.tab": "smash"}), "missing": []}
        snapshot.side_effect = [stable, {**stable, "missing": ["ssbu.ui.ldn.prompt.name"]}, stable]
        training.return_value = {"stage": 0}
        to_main.return_value = {"screen": "main"}
        obs = Mock(boot=BOOT)
        obs.positions.return_value = {
            "boot": BOOT, "bodies": {0: {"frame": "1", "kind": "8"}, 1: {"frame": "1", "kind": "2"}}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "probe.json"
            with self.assertRaisesRegex(smoke.ProviderSmokeFailed, "ldn.prompt.name"):
                smoke.probe(Mock(), obs, path, "a"*64)
            self.assertEqual(session.load(path)["state"], "FAILED")
        opening.assert_called_once()
        training.assert_called_once()
        to_main.assert_called_once()
        step.assert_not_called()

    @patch.object(smoke.routes, "to_main", return_value={"screen": "main"})
    @patch.object(smoke.routes, "reach_training", return_value={"stage": 0})
    @patch.object(smoke.routes, "back_to_main", return_value={"screen": "main"})
    @patch.object(smoke.routes, "main_menu_step", return_value={"to_focus": "smash"})
    @patch.object(smoke, "snapshot")
    def test_checkout_checks_exact_main_focus_after_a_failed_smoke(self, snapshot, step, *_):
        obs = Mock(boot=BOOT)
        obs.positions.return_value = {
            "boot": BOOT, "bodies": {0: {"frame": "1", "kind": "8"}, 1: {"frame": "1", "kind": "2"}}}
        stable = {"ui": state({"screen.tab": "smash"}), "missing": []}
        for tab, after, outcome, should_step in (
                ("games_and_more", "smash", "FAILED", True),
                ("games_and_more", "vault", "HELD", True),
                ("vault", "smash", "HELD", False),
                ("games_and_more", "smash", "PASS", False)):
            with self.subTest(tab=tab, after=after), tempfile.TemporaryDirectory() as directory:
                returned = {**stable, "ui": state({"screen.tab": tab})}
                checked = {**stable, "ui": state({"screen.tab": after})}
                missing = [] if outcome == "PASS" else ["ssbu.ui.ldn.prompt.name"]
                snapshot.side_effect = [stable, {**stable, "missing": missing}, returned, checked]
                path = Path(directory) / "probe.json"
                ctx = Mock()
                if outcome == "PASS":
                    smoke.probe(ctx, obs, path, "a"*64)
                else:
                    with self.assertRaises(RuntimeError) as result:
                        smoke.probe(ctx, obs, path, "a"*64)
                    self.assertEqual(isinstance(result.exception, smoke.ProviderSmokeFailed), outcome == "FAILED")
                self.assertEqual(session.load(path)["state"], outcome)
                if should_step:
                    step.assert_called_once_with(ctx, "left", "games_and_more", "smash")
                else:
                    step.assert_not_called()
                step.reset_mock()

    @patch.object(smoke, "snapshot", side_effect=RuntimeError("unknown stock native dialog"))
    @patch.object(smoke.routes, "to_main", return_value={"screen": "main"})
    def test_unknown_scene_cannot_be_classified_as_a_failed_provider_smoke(self, opening, snapshot):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "probe.json"
            with self.assertRaises(RuntimeError) as error:
                smoke.probe(Mock(), Mock(boot=BOOT), path, "a"*64)
            self.assertNotIsInstance(error.exception, smoke.ProviderSmokeFailed)
            self.assertEqual(session.load(path)["state"], "HELD")


class FallbackChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.candidate = Mock()
        self.candidate.config = {"bridge_fallback": {
            "session": {"packets": [{"name": "ordinary"}]},
            "paired_not_run": [{"packet": "join", "rows": ["ldn-native-join"]}]},
            "packets": []}
        self.fallback = Mock()
        self.fallback.done.return_value = False

    def test_split_up_switches_to_the_same_verified_fallback_until_down(self):
        from contextlib import ExitStack
        self.candidate.out = self.out
        self.candidate.history = []
        self.fallback.history = []
        self.candidate.up.side_effect = smoke.ProviderSmokeFailed("missing field")
        self.candidate.done.side_effect = lambda phase: phase == "released"
        session.atomic_json(self.out / "bridge-provider-smoke.json", {
            "state": "FAILED", "bridge_sha256": session.EDEN_JOIN_BRIDGE[0]})
        with ExitStack() as stack, patch.object(session, "verify_prepared"), patch.object(
                session, "fallback_session", return_value=nullcontext(self.fallback)):
            owner = session.PhaseOwner(self.candidate, stack)
            self.assertEqual(owner.phase("up"), 0)
            self.candidate.finish.assert_called_once()
            self.fallback.up.assert_called_once()
            self.assertEqual(owner.phase("run"), 0)
            self.fallback.run_rows.assert_called_once()
            self.candidate.run_rows.assert_not_called()
            self.assertEqual(owner.phase("down"), 0)
            self.fallback.recover.assert_called_once()

    def test_split_up_unknown_screen_cannot_launch_fallback(self):
        self.candidate.history = []
        self.candidate.up.side_effect = RuntimeError("unknown screen")
        with patch.object(session, "fallback_session") as create:
            owner = session.PhaseOwner(self.candidate, None)
            with self.assertRaisesRegex(RuntimeError, "unknown screen"):
                owner.phase("up")
            create.assert_not_called()
            self.candidate.finish.assert_called_once()

    def test_fallback_only_after_verified_candidate_release(self):
        self.candidate.run.side_effect = smoke.ProviderSmokeFailed("wrong provider")
        self.candidate.done.side_effect = lambda phase: phase == "released"
        session.atomic_json(self.out / "bridge-provider-smoke.json", {
            "state": "FAILED", "bridge_sha256": session.EDEN_JOIN_BRIDGE[0]})
        with patch.object(session, "fallback_session", return_value=nullcontext(self.fallback)) as create:
            session.run_session(self.candidate, self.out)
        create.assert_called_once()
        self.fallback.run.assert_called_once()
        data = session.load(self.out / "bridge-fallback.json")
        self.assertEqual(data["state"], "active")
        self.assertIn("wrong provider", data["reason"])

    def test_failed_checkout_and_unknown_dialog_do_not_start_fallback(self):
        for error in (smoke.ProviderSmokeFailed("missing"), RuntimeError("held dialog")):
            with self.subTest(error=error):
                self.candidate.run.side_effect = error
                self.candidate.done.return_value = False
                with patch.object(session, "fallback_session") as create:
                    with self.assertRaises(type(error)):
                        session.run_session(self.candidate, self.out)
                create.assert_not_called()
                self.assertFalse((self.out / "bridge-fallback.json").exists())

    def test_wrong_pin_failure_receipt_cannot_start_fallback(self):
        self.candidate.run.side_effect = smoke.ProviderSmokeFailed("wrong provider")
        self.candidate.done.return_value = True
        session.atomic_json(self.out / "bridge-provider-smoke.json", {
            "state": "FAILED", "bridge_sha256": session.parity_ftp.CANDIDATE_SHA})
        with patch.object(session, "fallback_session") as create:
            with self.assertRaisesRegex(RuntimeError, "nominated bridge"):
                session.run_session(self.candidate, self.out)
        create.assert_not_called()

    def test_recover_never_restarts_candidate_when_fallback_is_active(self):
        child = self.out / "fallback"
        child.mkdir()
        session.atomic_json(child / "session-journal.json", {})
        session.atomic_json(self.out / "bridge-fallback.json", {
            "state": "active", "reason": "failed", "bridge_sha256": session.parity_ftp.CANDIDATE_SHA})
        self.candidate.done.return_value = True
        with patch.object(session, "fallback_session", return_value=nullcontext(self.fallback)):
            session.recover_session(self.candidate, self.out)
        self.fallback.recover.assert_called_once()
        self.candidate.recover.assert_not_called()
        self.fallback.run.assert_not_called()


    def test_report_keeps_unrun_paired_work_separate_from_fallback_grades(self):
        session.atomic_json(self.out / session.FALLBACK_MARKER, {
            "state": "active", "reason": "missing provider field",
            "bridge_sha256": session.parity_ftp.CANDIDATE_SHA,
            "paired_not_run": [{"status": "NOT-RUN", "packet": "join", "rows": ["join-host"]}]})
        session.atomic_json(self.out / "bridge-provider-smoke.json", {"state": "FAILED"})
        session.report(self.candidate.config, self.out)
        result = session.load(self.out / "results.json")
        self.assertEqual(result["bridge_provider_smoke"], "FAILED")
        self.assertEqual(result["fallback"]["paired_not_run"][0]["rows"], ["join-host"])
        self.assertEqual(sum(result["row_totals"].values()), 0)
        report = (self.out / "RESULTS.md").read_text()
        self.assertIn("join-host", report)
        self.assertIn("missing provider field", report)


    def test_a_good_smoke_starts_no_fallback(self):
        with patch.object(session, "fallback_session") as create:
            session.run_session(self.candidate, self.out)
        create.assert_not_called()
        self.assertFalse((self.out / session.FALLBACK_MARKER).exists())

    def test_admitted_solo_first_restarts_after_smoke_before_packet(self):
        first = {"name": "room"}
        rig = Mock(state={})
        pins_path = self.out / "pins.json"
        session.atomic_json(pins_path, {"plugins": {session.parity_ftp.NAME: session.EDEN_JOIN_BRIDGE[0]}})
        console = session.Console({"packets": [first], "rig": {"pins": str(pins_path)}}, self.out, rig)
        stages = []
        console.stage = lambda stage, action, **kwargs: stages.append(stage)
        with patch.object(console, "packets", side_effect=lambda: stages.append("packets")), \
                patch.object(console, "admission_config", return_value={}), \
                patch.object(console, "recover"), patch.object(session, "packet_rows", return_value=[
                    {"id": "solo-first-entry"}]):
            console.run()
        self.assertEqual(stages[-5:], ["bridge-provider-smoke", "preclose-smoke", "cold-after-smoke",
                                      "startup-after-smoke", "packets"])
