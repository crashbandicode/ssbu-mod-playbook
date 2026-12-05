"""A session-owned Eden Local Wireless host, controlled through a single SSH stdio channel."""
import base64
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
import threading

import routes
from physical_bridge import atomic_json


def validate(config):
    if not isinstance(config, dict):
        raise ValueError("peer session configuration is required")
    if not re.fullmatch(r"(?:[A-Za-z0-9_][\w.-]*@)?[A-Za-z0-9][\w.-]*", config["ssh"]):
        raise ValueError("invalid peer SSH host")
    for key in ("worktree", "run"):
        p = PurePosixPath(config[key])
        if not p.is_absolute() or ".." in p.parts or str(p) != config[key]:
            raise ValueError("expected absolute owned peer path")
    if PurePosixPath(config["run"]).name != config["label"] or not config["owner"]:
        raise ValueError("peer label or owner differs")
    for key, size in (("source_commit", 40), ("executable_sha256", 64), ("plugin_sha256", 64), ("bridge_sha256", 64)):
        if not re.fullmatch("[a-f0-9]{%d}" % size, config[key]):
            raise ValueError("invalid peer pin: " + key)
    if not config["boot_rows"] or not all(re.fullmatch(r"[\w.-]+", row) for row in config["boot_rows"]):
        raise ValueError("peer requires pinned native pretitle and Main rows")
    if config.get("screenshot_target") != "screen":
        raise ValueError("peer needs the qualified dedicated screen capture")


class Peer:
    endpoint = "peer://owned-eden"

    def __init__(self, config, out):
        validate(config)
        self.config = config
        self.out = Path(out)
        self.lock = threading.Lock()
        self.process = self.stderr = None

    def call(self, op, **args):
        with self.lock:
            self.process.stdin.write(json.dumps({"op": op, "args": args}) + "\n")
            self.process.stdin.flush()
            data = self.process.stdout.readline()
        if not data:
            raise RuntimeError("peer SSH channel closed during " + op)
        reply = json.loads(data)
        if not reply["ok"]:
            raise RuntimeError(f"peer {op}: {reply['error']}")
        return reply["value"]

    def start(self):
        c = self.config
        self.out.mkdir(parents=True, exist_ok=True)
        self.stderr = (self.out / "eden-session.log").open("ab")
        remote = shlex.join(["/usr/bin/python3", "-I", "-B", "-u",
                             c["worktree"] + "/tools/eden-runner/console_peer_host.py", c["run"]])
        try:
            self.process = subprocess.Popen(["ssh", "-T", "-oBatchMode=yes", c["ssh"], remote],
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
                                            text=True, encoding="utf-8")
            self.call("configure", **c)
            identity = self.call("start")
            self.verify("peer", identity["boot"])
            atomic_json(self.out / "admitted.json", identity)
        except BaseException:
            self.finish()
            raise

    def verify(self, seat, boot):
        if seat != "peer":
            raise ValueError("peer verifier received another seat")
        result = self.call("identity", boot=boot)
        expected = {k: self.config[k] for k in ("label", "owner", "source_commit", "executable_sha256", "plugin_sha256")}
        if result != {**expected, "boot": boot}:
            raise RuntimeError("peer identity or current boot differs")
        return result

    def attach(self, tool):
        tool.ldn_join_journal = self.out.parent / "rig/ldn-join-dispatched"
        tool.verify_ldn_peer = self.verify
        tool.peer_ui = lambda seat, cap: self.call("ui", cap=cap) if seat == "peer" else self.wrong_seat()
        tool.peer_block = self.practice
        tool.peer_settings = self.room_settings
        tool.host_ldn_peer = lambda seat, unpublished_create, fighter=None: self.call(
            "host", unpublished_create=unpublished_create, fighter=fighter) if seat == "peer" else self.wrong_seat()
        tool.peer_native = self.native
        tool._frame_sources["peer"] = self

    @staticmethod
    def wrong_seat():
        raise ValueError("peer request addressed to another seat")

    def practice(self, seat, provider, cap):
        if seat != "peer" or provider != "tr.practice":
            raise ValueError("unsupported remote room provider")
        return self.call("practice", cap=cap)

    def room_settings(self, seat, cap):
        if seat != "peer":
            self.wrong_seat()
        return self.call("room-settings", cap=cap)

    def native(self, seat, fresh, cap, roster_entries):
        if seat != "peer":
            self.wrong_seat()
        state = self.call("native", fresh=list(fresh), cap=cap, roster_entries=list(roster_entries))
        for key in ("fighters", "pos", "roster", "items", "status_ids", "inputs"):
            if key in state:
                state[key] = {int(k): v for k, v in state[key].items()}
        return state

    def read(self):
        return self.call("frame")

    def request(self, method, params):
        if method == "macro.play":
            path, sha, _ = routes.macro_file("ready-start")
            if Path(params["path"]).resolve() != path.resolve():
                raise ValueError("unexpected peer macro")
            params = {"sha256": sha}
        if method == "ui.screenshot":
            dest = Path(params["path"])
            picture = self.call("control", method=method, params={})
            payload = base64.b64decode(picture["png"], validate=True)
            if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("invalid native peer picture")
            with dest.open("xb") as output:
                output.write(payload)
            return {"ok": True, "result": {"path": str(dest), "backend": picture["record"]["backend"],
                                          "sha256": hashlib.sha256(payload).hexdigest()}}
        return self.call("control", method=method, params=params)

    def close(self):
        # The next packet needs the same room and boot. The session owns Down.
        pass

    def finish(self):
        if self.process is None:
            if self.stderr:
                self.stderr.close()
            return
        try:
            if self.process.poll() is None:
                down = self.call("finish")
                atomic_json(self.out / "down.json", down)
                if archive := down.get("archive"):
                    self.collect(archive)
        finally:
            self.process.stdin.close()
            self.process.stdout.close()
            self.process.wait()
            self.stderr.close()
            self.process = None

    def collect(self, archive):
        """Collect through Eden's normal exclusions and verify each native film before deleting the run."""
        root = self.out / "collection"
        label = self.config["label"]
        ssh = self.config["ssh"]
        cli = Path(__file__).resolve().parents[1] / "eden-test/eden_test.py"
        subprocess.run([sys.executable, "-I", "-B", str(cli), "collect", "--films", "--label", label,
                        "--host", ssh.rsplit("@", 1)[-1], "--ssh", ssh, "--to", str(root)], check=True)
        collected = root / label
        for relative, expected in archive["films"].items():
            path = (collected / relative).resolve(strict=True)
            if not path.is_relative_to((collected / "out").resolve()) or path.suffix != ".mp4":
                raise ValueError("peer film path is outside the collected output")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise RuntimeError("collected peer film differs: " + relative)
        life = json.loads((collected / "state/lifecycle.json").read_bytes())
        if not life.get("released") or life["token"] != archive["token"]:
            raise RuntimeError("collected peer lifecycle differs from Down")
        atomic_json(self.out / "archive-confirm.json", self.call("archive-confirm", **archive))
