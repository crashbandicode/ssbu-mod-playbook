"""Exercise staged plugin mutations against isolated bytes, including lost acknowledgments."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parity_ftp as transaction


def sha(data):
    return hashlib.sha256(data).hexdigest()


class MemoryFTP:
    def __init__(self, files):
        self.files = files
        self.mutations = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def connect(self, host, port):
        pass

    def login(self):
        pass

    def cwd(self, path):
        self.folder = PurePosixPath(path)

    def nlst(self):
        return [p.name for name in self.files if (p := PurePosixPath(name)).parent == self.folder]

    def retrbinary(self, cmd, receive):
        receive(self.files[cmd.removeprefix("RETR ")])

    def storbinary(self, cmd, stream):
        name = cmd.removeprefix("STOR ")
        assert name not in self.files
        self.mutations.append(("store", name))
        self.files[name] = stream.read()

    def rename(self, old, new):
        assert new not in self.files
        self.mutations.append(("rename", old, new))
        self.files[new] = self.files.pop(old)

    def delete(self, name):
        self.mutations.append(("delete", name))
        del self.files[name]


class TransactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.training = "libtraining_rooms.nro"
        self.base = {f"test-{i}.nro":bytes([i])*3 for i in range(19)}
        self.base[self.training] = b"stock-test-training"
        self.ftp = MemoryFTP({transaction.PLUGINS+"/"+k:v for k,v in self.base.items()})
        self.baseline = self.root / "baseline.json"
        self.baseline.write_text(json.dumps({"phase":"verified","files":{
            n:{"sha256":sha(v),"bytes":len(v)} for n,v in self.base.items()}}))
        self.bridge = self.root / "test.nro"
        self.bridge.write_bytes(b"old-test-bridge")
        self.new_bridge = self.root / "new-test.nro"
        self.new_bridge.write_bytes(b"new-test-bridge")
        for mock in (patch.object(transaction.ftplib,"FTP",return_value=self.ftp),
                     patch.object(transaction,"SHA",sha(self.bridge.read_bytes())),
                     patch.object(transaction,"CANDIDATE_SHA",sha(self.new_bridge.read_bytes())),
                     patch.object(transaction,"SIZE",self.bridge.stat().st_size)):
            mock.start()
            self.addCleanup(mock.stop)

    def args(self, mode, **values):
        args = dict(mode=mode, host="simulated", port=5000, baseline=self.baseline,
                    training_sha=sha(self.base[self.training]), out=self.root/mode,
                    source=self.bridge, current=None, bridge_sha=transaction.SHA)
        return SimpleNamespace(**{**args, **values})

    def test_add_swap_replace_remove_verify_full_lineup_and_old_bytes(self):
        add = self.args("add")
        transaction.run(add)
        source = self.root/"candidate.nro"
        source.write_bytes(b"new-test-training")
        replace = self.args("replace",current=add.out/"journal.json",source=source,
                            new_sha=sha(source.read_bytes()),new_size=source.stat().st_size)
        transaction.run(replace)
        swap = self.args("bridge-swap",current=replace.out/"journal.json",source=self.new_bridge,
                         new_sha=transaction.CANDIDATE_SHA,new_size=transaction.SIZE,training_sha=replace.new_sha)
        transaction.run(swap)
        remove = self.args("remove",current=swap.out/"journal.json",bridge_sha=transaction.CANDIDATE_SHA,
                           training_sha=replace.new_sha)
        transaction.run(remove)
        for args, counts in [(add,(20,21)),(swap,(21,21)),(replace,(21,21)),(remove,(21,20))]:
            journal=json.loads((args.out/"journal.json").read_bytes())
            self.assertEqual([len(e["files"]) for e in journal if e["phase"] in ("before","after")],list(counts))
            self.assertEqual(journal[-1]["phase"],"verified")
        original = "/ultimate/TrainingRooms/backups/pre-"+replace.new_sha[:16]+".nro"
        self.assertEqual(self.ftp.files[original],self.base[self.training])

    def test_lost_mutation_ack_reconciles_without_repeating_a_completed_write(self):
        for mode, method in (("add","rename"),("remove","delete")):
            args = self.args(mode, current=self.root/"add/journal.json" if mode=="remove" else None)
            operation = getattr(self.ftp, method)
            def disconnect(*paths):
                operation(*paths)
                raise ConnectionError("lost ACK")
            with patch.object(self.ftp, method, disconnect), self.assertRaises(ConnectionError):
                transaction.run(args)
            count = len(self.ftp.mutations)
            transaction.reconcile_session(self.ftp, args.out, json.loads(self.baseline.read_bytes())["files"],
                                          transaction.SHA, mode)
            self.assertEqual(len(self.ftp.mutations), count)
            self.assertEqual(json.loads((args.out/"journal.json").read_bytes())[-1]["phase"], "verified")

    def test_resume_after_staging_verified_before_placement(self):
        add = self.args("add")
        original = json.loads(self.baseline.read_bytes())["files"]
        live = transaction.PLUGINS + "/" + transaction.NAME
        stage = f"/ultimate/TrainingRooms/install/libssbu_hw_bridge-{transaction.SHA[:16]}.stage"
        listing = transaction.listing

        def interrupted(ftp, folder):
            if folder == transaction.PLUGINS and stage in ftp.files:
                raise ConnectionError("connection lost after verified STOR")
            return listing(ftp, folder)

        with patch.object(transaction, "listing", side_effect=interrupted), self.assertRaises(ConnectionError):
            transaction.run(add)
        read = lambda: json.loads((add.out / "journal.json").read_bytes())
        self.assertEqual([item["phase"] for item in read()][-2:], ["stage-verified", "stopped"])
        self.assertEqual((add.out / "stage-readback.nro").read_bytes(), self.bridge.read_bytes())
        self.assertEqual(self.ftp.mutations, [("store", stage)])

        good = self.ftp.files[stage]
        self.ftp.files[stage] = b"?" * len(good)
        with self.assertRaisesRegex(RuntimeError, "stage changed"):
            transaction.reconcile_session(self.ftp, add.out, original, transaction.SHA, "add")
        self.assertEqual(self.ftp.mutations, [("store", stage)])
        self.assertNotIn(live, self.ftp.files)
        self.ftp.files[stage] = good
        transaction.reconcile_session(self.ftp, add.out, original, transaction.SHA, "add")
        self.assertEqual(self.ftp.files[live], good)
        self.assertNotIn(stage, self.ftp.files)
        self.assertEqual([item["phase"] for item in read()][-3:], ["placing", "after", "verified"])
        transaction.run(self.args("remove", current=add.out / "journal.json"))
        self.assertEqual(self.ftp.files, {transaction.PLUGINS + "/" + name: value
                                          for name, value in self.base.items()})

    def test_foreign_plugin_blocks_all_mutations(self):
        self.ftp.files[transaction.PLUGINS+"/foreign.nro"] = b"foreign"
        with self.assertRaisesRegex(RuntimeError, "names differ"):
            transaction.run(self.args("add"))
        self.assertEqual(self.ftp.mutations, [])
