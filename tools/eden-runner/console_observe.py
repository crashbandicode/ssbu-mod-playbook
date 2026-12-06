"""Fresh, boot-scoped observations through the runner's single capture process."""
import hashlib
import re
import time
from pathlib import Path

import physical_bridge
import state_gate
import switch_hw


class FileEvidenceConflict(RuntimeError):
    """A positive native file digest disagreed with the transfer mirror."""

    def __init__(self, name, native_sha256):
        super().__init__("mirrored file changed: " + name)
        self.native_sha256 = native_sha256


class Observations:
    def __init__(self, run, boot, cap=6):
        self.run = Path(run)
        self.log = self.run / "bridge.log"
        self.boot = boot
        self.cap = cap

    def request(self, command, complete):
        """Consume only complete lines appended after this request; no second TCP client."""
        with self.log.open("rb") as stream:
            stream.seek(0, 2)
            if command == "pos":
                (self.run / "bridge" / "diag-pos.req").touch()
            elif command.startswith("file "):
                spool = self.run / "bridge" / "bridge-file.req"
                tmp = spool.with_suffix(".session.tmp")
                tmp.write_text(command[5:] + "\n", encoding="ascii")
                tmp.replace(spool)
            else:
                switch_hw.bridge_v2(self.run, command)
            deadline = time.monotonic() + self.cap
            fragment = b""
            while time.monotonic() < deadline:
                tail = stream.read(65536)
                if not tail:
                    time.sleep(.01)
                    continue
                lines = (fragment + tail).split(b"\n")
                fragment = lines.pop()
                for raw in lines:
                    line = raw.decode("utf-8", errors="replace")
                    if line.startswith("[Bridge] hello ") and physical_bridge.fields(line).get("boot") != self.boot:
                        raise RuntimeError("bridge boot changed during request")
                    result = complete(line)
                    if result is not None:
                        return result
        raise RuntimeError("missing fresh reply for " + command)

    def state(self, name):
        lines = []

        def read(line):
            if line.startswith(f"[Bridge] state begin name={name} "):
                lines.clear()
                lines.append(line)
            elif lines:
                lines.append(line)
            if not line.startswith(f"[Bridge] state end name={name} "):
                return None
            block = state_gate.latest("\n".join(lines), name)
            if not block or block["boot"] != self.boot or block["filtered"] or block["schema"] != name + "/1":
                raise RuntimeError("provider block failed CRC, schema or boot check: " + name)
            return block

        return self.request("state " + name, read)

    def positions(self, entries=(0, 1), after_arm=None):
        """One Frame: execute a step only after its actual pos ACK, then require fighter callbacks."""
        wanted = set(entries)
        mask = sum(1 << entry for entry in wanted)
        fence, bodies = None, {}

        def read(line):
            nonlocal fence
            fields = physical_bridge.fields(line)
            if line.startswith("[Bridge] req pos "):
                if fields.get("result") != "ok" or int(fields["entries"], 0) & mask != mask or fence is not None:
                    raise RuntimeError("ambiguous or refused fighter fence")
                fence = int(fields["frame"])
                if after_arm is not None:
                    after_arm()
                return None
            if fence is None or not line.startswith("[TrainingRooms] state pos "):
                return None
            entry, frame = int(fields["entry"]), int(fields["frame"])
            if frame < fence or entry not in wanted:
                return None
            bodies[entry] = fields
            if bodies.keys() == wanted:
                return {"boot": self.boot, "fence": fence, "frame": frame, "bodies": bodies}
            return None

        return self.request("pos", read)

    def file_digest(self, relative, *, allow_absent=False):
        from console_fixtures import components
        components(relative)
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,96}", relative):
            raise ValueError("unsupported bridge file name")
        # The capture prioritizes this file mirror request and independently checks file_end's hash.
        path = self.run / "bridge" / "bridge-file.req"
        if path.exists():
            raise RuntimeError("another file read is outstanding")
        def read(line):
            fields = physical_bridge.fields(line)
            if fields.get("name") != relative:
                return None
            if line.startswith("[Bridge] req file ") and fields.get("result") != "ok":
                if allow_absent and physical_bridge.absent_file_reply(line, relative):
                    return {"absent": True}
                raise RuntimeError("file read refused: " + relative)
            if not line.startswith("[Bridge] file_end "):
                return None
            if fields.get("result") != "ok" or fields.get("mirrored") != "true":
                raise RuntimeError("file was not mirrored: " + relative)
            native_sha = fields.get("sha256", "")
            size = fields.get("bytes", "")
            if not re.fullmatch(r"[0-9a-f]{64}", native_sha) or not re.fullmatch(r"[0-9]+", size):
                raise RuntimeError("invalid native file receipt: " + relative)
            mirror = self.run / "bridge" / "files" / relative
            try:
                with mirror.open("rb") as contents:
                    digest = hashlib.file_digest(contents, "sha256").hexdigest()
                local_size = mirror.stat().st_size
            except OSError as error:
                raise FileEvidenceConflict(relative, native_sha) from error
            if local_size != int(size) or digest != native_sha:
                raise FileEvidenceConflict(relative, native_sha)
            return digest

        observed = self.request("file " + relative, read)
        return None if observed == {"absent": True} else observed
