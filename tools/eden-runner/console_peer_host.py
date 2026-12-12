"""Run one owned Linux Eden peer for a mixed console packet over SSH stdio."""
import argparse
import base64
import contextlib
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "eden-test")]
import eden_test
import routes
import runner
import still_fresh


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def live_pid(process):
    pid = process["pid"]
    if type(pid) is not int or pid <= 0:
        return False
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (Path("/proc/sys/kernel/random/boot_id").read_text().strip() == process["boot"]
                and fields[0] != "Z" and fields[19] == str(process["start"]))
    except (FileNotFoundError, IndexError):
        return False


class Host:
    @classmethod
    def same_run_verifier(cls, ctx, host, guest):
        tool = ctx.runner
        run = Path(tool.out).parent.resolve(strict=True)
        seats = {host, guest}
        if (ctx.on != guest or seats != {'a', 'b'} or set(tool.instances) != seats
                or Path(tool.out) != run/'out' or tool.manifest_path != run/'rows/rows.json'):
            raise ValueError('Join needs the other owned seat of this pair')
        config = read(run/'config.json')
        entries = read(run/'state/instances.json')
        if (config.get('pair_authorized') is not True or config['state_dir'] != str(run/'state')
                or {s['key'] for s in config['instances']} != seats or set(entries) != seats):
            raise ValueError('pair lifecycle differs')
        for key in seats:
            for field, path in [('socket', run/'state'/f'run-{key}'/'control.sock'),
                                ('control_log', run/'state'/f'run-{key}'/'control.jsonl'),
                                ('profile', run/'work/profiles'/f'profile-{key}')]:
                if path.resolve(strict=True) != path or entries[key][field] != str(path) or tool.instances[key][field] != str(path):
                    raise ValueError('pair seat binding differs: ' + field)
        seat, = (s for s in config['instances'] if s['key'] == host)
        target = read(tool.manifest_path)['target']
        peer = cls(run, dict(label=run.name, owner=config['owner'], executable_sha256=seat['app']['sha256'],
                             source_commit=target['plugin']['commit'], plugin_sha256=target['plugin']['nro_sha256'],
                             bridge_sha256=target['bridge_sha256'], screenshot_target='screen'), local_host=host)
        peer.claim()
        peer.bind_live()
        return peer.identity

    def __init__(self, run, expected, *, local_host=None):
        self.run = run.resolve(strict=True)
        self.config = config = read(run / "config.json")
        if (self.run != run or run.name != expected["label"] or config["label"] != run.name
                or config["owner"] != expected["owner"] or len(config["instances"]) != (1 if local_host is None else 2)):
            raise ValueError("peer run, owner or seat differs from the nominated claim")
        self.seat, = (s for s in config["instances"] if local_host is None or s['key'] == local_host)
        self.key = self.seat["key"]
        self.same_run = local_host is not None
        self.expected = expected
        self.ledger_identity = expected.get("ledger_authority")
        if self.ledger_identity is not None:
            identity = {"path": config["ledger"], "host": config["host"], "owner": config["owner"],
                        "label": config["label"], "exclusive_host": config.get("exclusive_host", False)}
            if (not expected.get("ledger_local") or self.ledger_identity != identity
                    or config["host"] != "xps" or self.key != "peer" or not config.get("ledger_ssh")
                    or run.parent != Path.home() / "eden-runs" or Path(config["state_dir"]) != run / "state"):
                raise ValueError("peer does not match the configured ledger authority")
        elif expected.get("ledger_local"):
            raise ValueError("ledger-local peer lacks its authority")
        self.manifest = run / "rows/rows.json"
        plugin = read(self.manifest)["target"]["plugin"]
        if (plugin["commit"], plugin["nro_sha256"], self.seat["app"]["sha256"]) != (
                expected["source_commit"], expected["plugin_sha256"], expected["executable_sha256"]):
            raise ValueError("peer build or staged application differs")
        admission = runner.up_check(self.manifest)
        if admission["errors"]:
            raise ValueError("peer packet or staged source pin did not qualify: " + str(admission["errors"]))
        if digest(Path(self.seat["app"]["path"])) != expected["executable_sha256"]:
            raise ValueError("staged Eden executable differs")
        self.tool = self.ctx = None
        self.claimed_here = False
        self.paired_film = contextlib.ExitStack()
        self.cue = None
        self.archive = None

    def ledger_transport(self, output, source):
        if self.ledger_identity is None:
            return contextlib.nullcontext()

        def relay(operation, token, stale_claim_hours, admission):
            request = {**self.ledger_identity, "operation": operation, "token": token,
                       "stale_claim_hours": stale_claim_hours, "admission": admission}
            print(json.dumps({"ledger_request": request}), file=output, flush=True)
            line = source.readline()
            if not line:
                raise RuntimeError("managed ledger connection closed")
            answer = json.loads(line)["ledger_reply"]
            if set(answer) != {"result"}:
                raise RuntimeError(answer.get("error", "invalid managed ledger reply"))
            return answer["result"]

        return eden_test.managed_peer_ledger(self.run, self.config, relay)

    def claim(self):
        state = read(self.run / "state/lifecycle.json")
        token = state.get("token")
        if (not token or state.get("phase") != "up" or state.get("owner") != self.config["owner"]
                or not state.get("claimed") or state.get("released")):
            raise RuntimeError("peer lifecycle claim is absent")
        lines = eden_test._open_claims(self.run, self.config)
        if not any(re.search(r"(?<![\w-])lifecycle=" + re.escape(token) + r"(?![\w-])", line) for line in lines):
            raise RuntimeError("host ledger no longer contains this peer claim")
        return token

    def start(self):
        if (self.run / "state/lifecycle.json").exists():
            raise RuntimeError("peer label must be fresh before Up")
        try:
            eden_test.cmd_up(self.run)
        finally:
            if self.ledger_identity is not None:
                state = self.run / "state/lifecycle.json"
                life = read(state) if state.is_file() else {}
                self.claimed_here = not life.get("released") and bool(
                    life.get("claimed") or life.get("release_pending") or life.get("cleanup_failures"))
        self.claimed_here = True
        self.claim()
        if eden_test.cmd_run(self.run, rows=",".join(self.expected["boot_rows"])):
            raise RuntimeError("peer pretitle or Main row failed")
        self.bind_live()
        return self.identity(self.reader.read("ssbu.ui", 5).block["boot"])

    def bind_live(self):
        instances = read(self.run / "state/instances.json")
        entry = instances[self.key]
        profile = Path(entry["profile"])
        if not profile.resolve().is_relative_to(self.run / "work") or profile.resolve() != profile:
            raise ValueError("peer profile is outside its private work tree")
        folder = profile / "user/sdmc/atmosphere/contents/01006A800016E000/romfs/skyline/plugins"
        self.modules = self.installed_modules(folder)
        captures = [read(path) for path in (self.run / "out").glob("bridge-run*/capture.json")]
        capture, = [c for c in captures if c["instance"] == self.key and c["transport"] == "file"]
        log = Path(capture["bridge_log"])
        if log.resolve() != log or not log.is_relative_to(self.run / "out"):
            raise ValueError("peer capture belongs to a different run")
        entry["bridge_log"] = str(log)
        entry["screenshot_target"] = self.expected["screenshot_target"]
        self.tool = runner.Runner(self.manifest, instances, self.run/"out", 15, boot_directory=self.run)
        self.tool.row_dir = self.run / "out/mixed-peer"
        self.tool.row_dir.mkdir(exist_ok=True)
        self.ctx = runner.StepContext(self.tool, self.key)
        self.frames = still_fresh.FrameSource(log)
        self.reader = routes.BridgePickerIO(self.ctx)

    def installed_modules(self, folder):
        required = {'libtraining_rooms.nro', 'libssbu_hw_bridge.nro'}
        if self.same_run:
            staged = self.config['staged_plugins'][self.key]
            pins = {p['name']: p['sha256'] for p in staged}
            if len(staged) != len(pins):
                raise ValueError('ambiguous staged plugin list')
            if 'libssbu_eden_connect.nro' in pins:
                required.add('libssbu_eden_connect.nro')
        else:
            pins = read(self.run / 'rows/card-pins.json')['plugins']
        actual, modules = {}, {}
        for path in folder.glob('*.nro'):
            with path.open('rb') as f:
                actual[path.name] = hashlib.file_digest(f, 'sha256').hexdigest()
                if path.name in required:
                    f.seek(0x40)
                    build_id = f.read(32)
                    if len(build_id) != 32 or not any(build_id):
                        raise ValueError('missing installed module build ID: ' + path.name)
                    modules[path.name] = build_id.hex()
        if (actual != pins or actual.get('libtraining_rooms.nro') != self.expected['plugin_sha256']
                or actual.get('libssbu_hw_bridge.nro') != self.expected['bridge_sha256']):
            raise ValueError("peer's actual installed plugin set differs")
        if len(set(modules.values())) != len(modules):
            raise ValueError('ambiguous installed module build ID')
        return modules

    def identity(self, boot):
        self.claim()
        actual = self.reader.read("ssbu.ui", 5).block
        journal = read(Path(self.ctx.instance["control_log"]).parent / "run.json")
        mounted = self.ctx.call("modules.list")["modules"]
        if any(sum(m.get("build_id", "").lower() == pin for m in mounted) != 1
               for pin in self.modules.values()):
            raise RuntimeError("an owned peer runtime module differs from the installed pin")
        if actual["boot"] != boot or not any(live_pid(p) for p in journal["owned_pids"]):
            raise RuntimeError("peer process or bridge boot changed")
        return {"boot": boot, **{k: self.expected[k] for k in
                ("owner", "label", "source_commit", "plugin_sha256", "executable_sha256")}}

    def request(self, op, args):
        if op == "start":
            return self.start()
        if op == "finish":
            try:
                self.paired_film.close()
            finally:
                if self.tool:
                    for client in self.tool.clients.values():
                        close = getattr(client, "close", None)
                        if close:
                            close()
                if self.claimed_here:
                    eden_test.cmd_down(self.run)
                    self.claimed_here = False
            if (self.run / "out/down-cleanup.json").is_file():
                result = read(self.run / "out/down-cleanup.json")
                if result.get("skipped") or result.get("kept"):
                    raise RuntimeError("peer Down left a claim or private stage: " + str(result))
            if not self.tool:
                return {"closed": True}
            lifecycle = read(self.run / "state/lifecycle.json")
            if not lifecycle.get("released"):
                raise RuntimeError("peer archive requires verified Down")
            self.archive = {"token": lifecycle["token"], "films": {
                path.relative_to(self.run).as_posix(): digest(path)
                for path in sorted((self.run / "out").rglob("*.mp4"))}}
            return {"closed": True, "archive": self.archive}
        if op == "archive-confirm":
            if (self.archive is None or args != self.archive
                    or self.run.parent != (Path.home() / "eden-runs")
                    or read(self.run / "state/lifecycle.json")["token"] != self.archive["token"]):
                raise ValueError("archive acknowledgement does not match this closed run")
            shutil.rmtree(self.run)
            return {"removed": str(self.run)}
        if not self.ctx:
            raise ValueError("peer has no admitted game")
        if op == "identity":
            return self.identity(args["boot"])
        if op == "ui":
            return self.reader.read("ssbu.ui", args["cap"]).block
        if op in ("practice", "room-settings"):
            if set(args) != {"cap"} or type(args["cap"]) not in (int, float) or not 1 <= args["cap"] <= 8:
                raise ValueError("invalid bounded room observation")
            self.claim()
            if op == "practice":
                return self.reader.read("tr.practice", args["cap"]).block
            return routes.room_options_observation(self.ctx, args["cap"])
        if op == "native":
            return routes.native_state(self.ctx, fresh=tuple(args["fresh"]), cap=args["cap"],
                                       roster_entries=tuple(args["roster_entries"]))
        if op == "frame":
            return self.frames.read()
        if op == "host":
            if self.cue is not None:
                raise RuntimeError("peer is already filming its native room")
            import film
            self.claim()
            if self.ctx.call("ldn.status").get("configured_backend") != "ldn_mitm":
                raise RuntimeError("peer native Local Wireless backend differs")
            with film.take(self.ctx, "owned-peer-room", 300, stop_after_body=True, backend="native") as cue:
                cue("Owned Eden peer starts from Main")
                route = routes.wireless_room(self.ctx, unpublished_create=args["unpublished_create"],
                                             fighter=args.get("fighter"))
                ui = self.reader.read("ssbu.ui", 5).block
                ldn = self.ctx.call("ldn.status")
                values = ui["values"]
                if ((values.get("screen"), values.get("ldn.role"), values.get("ldn.net.nodes"))
                        != ("ldn.waiting", "host", "1/8") or ldn.get("peers") != 0 or ldn.get("role") != "host"):
                    raise RuntimeError("native empty host room was not observed")
                cue("Native Waiting host 1/8")
            self.cue = self.paired_film.enter_context(film.take(
                self.ctx, "owned-peer-join-match", 1200, stop_after_body=True, backend="native", sample_game=True))
            self.cue("Room available to guest")
            return {"route": route, "ui": ui, "ldn": ldn}
        if op != "control":
            raise ValueError("unknown peer request")
        method, params = args["method"], args["params"]
        if method == "ui.screenshot":
            path = self.ctx.shot("physical-peer")
            picture = Path(path)
            record = self.tool.still_records[str(picture)]
            if record["status"] not in ("same", "fresh"):
                raise RuntimeError("remote screenshot failed native freshness")
            return {"png": base64.b64encode(picture.read_bytes()).decode(), "record": record}
        if method == "macro.play":
            path, sha, _ = routes.macro_file("ready-start")
            if params != {"sha256": sha}:
                raise ValueError("unqualified peer macro")
            params = {"path": str(path)}
        elif method not in {"status", "ldn.status", "input.button", "input.stick", "input.reset",
                            "macro.status", "macro.stop", "jobs.get"}:
            raise ValueError("unsupported peer control: " + method)
        return self.tool.clients[self.key].request(method, params)


def serve(run):
    host = None
    output = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        try:
            for line in sys.stdin:
                q = {}
                try:
                    q = json.loads(line)
                    if host is None:
                        if q["op"] != "configure":
                            raise ValueError("configure the peer first")
                        host = Host(run, q["args"])
                        result = {"configured": True}
                    else:
                        with host.ledger_transport(output, sys.stdin):
                            result = host.request(q["op"], q["args"])
                    response = {"ok": True, "value": result}
                except (Exception, SystemExit) as exc:
                    response = {"ok": False, "error": str(exc)}
                print(json.dumps(response), file=output, flush=True)
                if response["ok"] and (q.get("op") == "archive-confirm" or
                                       (q.get("op") == "finish" and not result.get("archive"))):
                    host = None
                    break
        finally:
            if host is not None and host.claimed_here and host.ledger_identity is None:
                host.request("finish", {})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    serve(parser.parse_args().run)
