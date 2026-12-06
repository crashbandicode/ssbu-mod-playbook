"""Copy the common packet into a fresh run packet and bind its admitted instance and target."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import sys


def diagnostic_symbols(nro, elf, expected_hash):
    """Derive Eden's module id and PATH_MODAL from the exact paired release artifacts."""
    image, linked = nro.read_bytes(), elf.read_bytes()
    if hashlib.sha256(image).hexdigest() != expected_hash or image[0x10:0x14] != b"NRO0":
        raise ValueError("Release NRO differs from the packet target")
    if linked[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", linked, 18)[0] != 183:
        raise ValueError("Expected a little-endian AArch64 ELF64")
    headers = struct.unpack_from("<Q", linked, 32)[0]
    stride, count = struct.unpack_from("<HH", linked, 54)
    loads = []
    bss = []
    for index in range(count):
        kind, flags, offset, address, _, size, memory, _ = struct.unpack_from("<II6Q", linked, headers + stride * index)
        if kind != 1:
            continue
        if size:
            loads.append((address, offset, size))
        if flags & 2 and memory > size:
            bss.append((address + size, address + memory))
    if len(loads) != 3:
        raise ValueError("ELF must supply all three initialized NRO segments")
    for i, (address, offset, size) in enumerate(loads):
        start, padded = struct.unpack_from("<II", image, 0x20 + 8 * i)
        # elf2nro fills the reserved NRO header within the first segment.
        first = 0x80 if i == 0 else 0
        if (start != address or size < first or size > padded
                or offset + size > len(linked) or start + padded > len(image)
                or image[start + first:start + size] != linked[offset + first:offset + size]
                or any(image[start + size:start + padded])
                or i == 0 and (address != 0 or image[:16] != linked[offset:offset + 16])):
            raise ValueError(f"Release NRO segment {i} differs from ELF")
    # Read ELF64 .symtab directly so identical packet preparation also works
    # on the Windows runner without a compiler or binutils installation.
    shoff, = struct.unpack_from("<Q", linked, 40)
    step, count = struct.unpack_from("<HH", linked, 58)
    sections = [struct.unpack_from("<II4QII2Q", linked, shoff + i * step) for i in range(count)]
    offsets = {"PATH_MODAL": [], "INPUT_OWNERS": []}
    for _, kind, _, _, start, size, link, _, _, entry in sections:
        if kind != 2:
            continue
        if link >= count or entry != 24 or size % entry or start + size > len(linked):
            raise ValueError("Invalid ELF symbol table")
        names = sections[link]
        if names[1] != 3 or names[4] + names[5] > len(linked):
            raise ValueError("Invalid ELF symbol name table")
        strings = linked[names[4]:names[4] + names[5]]
        for pos in range(start, start + size, entry):
            name_at, info, _, section, addr, width = struct.unpack_from("<IBBHQQ", linked, pos)
            if info & 15 != 1 or width != 1 or section >= count or sections[section][1] != 8:
                continue
            if not any(lo <= addr < hi for lo, hi in bss):
                continue
            end = strings.find(b"\0", name_at)
            if end < 0:
                raise ValueError("Unterminated ELF symbol name")
            spelling = strings[name_at:end]
            match = re.search(rb"training_rooms.*(?:10(PATH_MODAL)|12(INPUT_OWNERS))(?:\.\d+)?$", spelling)
            if match and spelling.startswith((b"_ZN", b"_R")):
                offsets[(match[1] or match[2]).decode()].append(addr)
    def byte_offset(name):
        if len(offsets[name]) != 1:
            raise ValueError(f"Expected one BSS byte for the {name} symbol")
        return offsets[name][0]

    return {"path_modal_offset": byte_offset("PATH_MODAL"), "input_owners_offset": byte_offset("INPUT_OWNERS"),
            "plugin_build_id": image[0x40:0x60].hex(),
            "nro_sha256": expected_hash, "elf_sha256": hashlib.sha256(linked).hexdigest()}


def materialize(out, instance, tree, commit, nro_sha256, *, hardware=False, eden_diagnostics=False, pins=None, release_nro=None, release_elf=None, room_port=None, include_gamecube=False, packet=None, variants=()):
    if not re.fullmatch("[a-zA-Z0-9_-]+", instance):
        raise ValueError("Invalid runner instance")
    if not re.fullmatch("[0-9a-f]{40}",commit) or not re.fullmatch("[0-9a-f]{64}",nro_sha256):
        raise ValueError("Expected full source commit and released NRO SHA-256")
    if hardware and (instance != "sw" or eden_diagnostics):
        raise ValueError("Hardware requires the sw instance and shared assertions")
    src = packet.resolve() if packet is not None else Path(__file__).resolve().parent
    plan = json.loads((src/"rows.json").read_bytes())
    if hardware:
        runner_dir = str(Path(__file__).resolve().parents[3])
        if runner_dir not in sys.path:
            sys.path.insert(0, runner_dir)
        from parity_admission import require_switch_target
        require_switch_target(plan)
    optional = {row["id"] for row in plan["rows"] if row.get("variant_of")}
    requested = set(variants)
    if unknown := requested - optional:
        raise ValueError(f"Unknown variant(s): {', '.join(sorted(unknown))}")
    if optional:
        # Reconnect only the synthetic start labels for omitted variants.
        predecessor = {}
        selected = []
        for row in plan["rows"]:
            row["start"] = predecessor.get(row["start"], row["start"])
            if row["id"] in optional and row["id"] not in requested:
                predecessor[row["end"]] = row["start"]
            else:
                selected.append(row)
        plan["rows"] = selected
    plan["target"]["plugin"] = {"tree":str(tree.resolve()),"commit":commit,"nro_sha256":nro_sha256}
    if room_port is not None:
        if hardware or type(room_port) is not int or not 1 <= room_port <= 65535:
            raise ValueError("room_port must be an Eden frontend UDP port")
        plan["room_port"] = room_port
    if include_gamecube:
        rows = plan["rows"]
        index = next(i for i, row in enumerate(rows) if row["id"] == "c-one-frame-snap") + 1
        prior = {key: value for key, value in rows[index - 1].items() if key != "footprint"}
        rows.insert(index, {**prior, "id": "c-gamecube", "start": prior["end"], "end": "gamecube-observed",
                            "steps": [{"run": "smoke_snap.py:gamecube", "check": True}]})
        rows[index + 1]["start"] = "gamecube-observed"
    for row in plan["rows"]:
        row["on"] = instance
    if hardware:
        plan["session_recording"] = {"on":"sw","marks":["row-start","row-end"],"per_row_files":True}
    if eden_diagnostics:
        if not release_nro or not release_elf:
            raise ValueError("Eden diagnostics need both --release-nro and --release-elf")
        symbols = diagnostic_symbols(release_nro, release_elf, nro_sha256)
        plan["eden_diagnostics"] = True
    lineup = json.loads((pins or src/"card-pins.json").read_bytes())["plugins"]
    if (len(lineup) != 21 or lineup.get("libtraining_rooms.nro") != nro_sha256 or
            not all(re.fullmatch("[0-9a-f]{64}", sha) for sha in lineup.values())):
        raise ValueError("Staged lineup does not match the requested 21-plugin parity target")
    dependencies_path = src / "dependencies.json"
    dependencies = {}
    if dependencies_path.is_file():
        for donor, paths in json.loads(dependencies_path.read_bytes()).items():
            if not isinstance(paths, list) or donor not in ("tr-smoke", "hw-roster", "hw-recordings", "hw-saves", "hw-cpu-vis"):
                raise ValueError("Unknown shared packet dependency")
            library = Path(__file__).resolve().parent.parent / donor
            for rel in paths:
                name = Path(rel)
                source = (library / name).resolve()
                picture = name.suffix == ".png" and len(name.parts) == 2 and name.parts[0] == "refs"
                if (not source.is_relative_to(library) or name.is_absolute() or ".." in name.parts
                        or not source.is_file() or (source.suffix not in {".py", ".json"} and not picture)
                        or rel in {"rows.json", "materialize.py", "card-pins.json", "dependencies.json"}
                        or (src / name).exists() or name in dependencies):
                    raise ValueError(f"Invalid or shadowed shared packet dependency: {rel}")
                if picture:
                    source_gates = json.loads((library / "rows.json").read_bytes()).get("gates", {})
                    matching = [(key, gate) for key, gate in source_gates.items()
                                if gate["kind"] == "image" and gate["reference"] == rel]
                    gates = plan.setdefault("gates", {})
                    if len(matching) != 1 or matching[0][0] in gates:
                        raise ValueError(f"Missing or shadowed shared picture gate: {rel}")
                    gate_name, gate = matching[0]
                    if (gate.get("acquire") or gate.get("recover")
                            or hashlib.sha256(source.read_bytes()).hexdigest() != gate.get("sha256")):
                        raise ValueError(f"Unapproved shared picture reference: {rel}")
                    gates[gate_name] = gate
                dependencies[name] = source
    shutil.copytree(src,out,ignore=shutil.ignore_patterns("__pycache__","materialize.py","rows.json"))
    for name, source in dependencies.items():
        destination = out / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    if (out / "smoke_common.py").is_file() and not (out / "save_support.py").exists():
        save_support = Path(__file__).resolve().parent.with_name("hw-saves") / "save_support.py"
        shutil.copyfile(save_support, out / save_support.name)
    (out/"card-pins.json").write_text(json.dumps({"plugins":lineup},indent=2)+"\n",encoding="utf-8")
    if eden_diagnostics:
        (out/"native-symbols.json").write_text(json.dumps(symbols,indent=2)+"\n",encoding="utf-8")
    (out/"rows.json").write_text(json.dumps(plan,indent=2)+"\n",encoding="utf-8")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path)
    cli.add_argument("--packet", type=Path, help="shared row family directory (defaults to tr-smoke)")
    cli.add_argument("--variant", action="append", dest="variants", default=[], help="include a named optional row (repeatable)")
    cli.add_argument("--instance",required=True)
    cli.add_argument("--tree",type=Path,required=True)
    cli.add_argument("--commit",required=True)
    cli.add_argument("--nro-sha256",required=True)
    cli.add_argument("--release-nro",type=Path)
    cli.add_argument("--release-elf",type=Path)
    cli.add_argument("--pins",type=Path,help="Staged card-pins.json for the common 21-plugin lineup")
    cli.add_argument("--room-port", type=int, help="owned Eden frontend room UDP port")
    cli.add_argument("--include-gamecube", action="store_true", help="add the separately admitted P1 GameCube control row")
    cli.add_argument("--hardware",action="store_true")
    cli.add_argument("--eden-diagnostics",action="store_true")
    materialize(**vars(cli.parse_args()))
