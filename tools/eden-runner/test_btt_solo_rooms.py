import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent / "library/packets/hw-btt"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SoloRoomPlan(unittest.TestCase):
    def test_first_room_never_admits_training_before_hitboxes_and_rename(self):
        rows = load("materialize").solo_project({"start": "admitted", "rows": []}, "offline", "first",
                                                 "combos/combo-1.json")["rows"]
        self.assertEqual([row["id"] for row in rows],
                         ["solo-first-entry", "solo-first-hitboxes", "solo-combo-rename", "solo-first-leave"])
        self.assertEqual([row["start"] for row in rows], ["admitted", *(row["end"] for row in rows[:-1])])
        self.assertEqual(rows[2]["steps"][0]["args"], {"path": "combos/combo-1.json"})

    def test_same_boot_chain_runs_big_only_after_first_native_leave(self):
        mat = load("materialize")
        plan = mat.solo_project({"start": "admitted", "rows": []}, "offline", "first",
                                follow_big=True)
        self.assertEqual(plan["setup"], [{"state": "Native Main before the first solo room",
                                         "via": "hook", "ref": plan["rows"][0]["steps"][0]["run"]}])
        rows = plan["rows"]
        self.assertEqual([row["id"] for row in rows], ["solo-first-entry", "solo-first-hitboxes",
                         "solo-first-leave", "solo-big-entry", "solo-big-course", "solo-big-leave"])
        self.assertEqual(rows[3]["start"], rows[2]["end"])
        self.assertEqual(rows[3]["steps"][0]["run"], "solo_room_effects.py:change_to_big")
        self.assertEqual(rows[-1]["steps"][0]["run"], "solo_room_effects.py:leave_and_restore")
        self.assertTrue(rows[0]["steps"][0]["args"]["follow_big"])
        with self.assertRaises(ValueError):
            mat.solo_project({"start": "admitted", "rows": []}, "offline", "big", follow_big=True)

    def test_big_battlefield_and_rename_fixture_are_distinct(self):
        mat = load("materialize")
        rows = mat.solo_project({"start": "admitted", "rows": []}, "offline", "big")["rows"]
        self.assertEqual(rows[0]["steps"][0]["args"], {"stage": 2})
        self.assertEqual(rows[1]["id"], "solo-big-course")
        with self.assertRaises(ValueError):
            mat.solo_project({"start": "admitted", "rows": []}, "offline", "first", "../combo.json")


if __name__ == "__main__":
    unittest.main()
