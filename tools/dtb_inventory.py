"""Read hardware facts from a saved FDT without importing legacy tools."""
import argparse
import hashlib
import json
import struct
from pathlib import Path


def read_nodes(data):
    magic, total, off_struct, off_strings = struct.unpack_from(">4I", data)
    if magic != 0xD00DFEED or total > len(data):
        raise ValueError("Invalid DTB header")
    strings = data[off_strings:]
    cursor = off_struct
    stack = []
    nodes = {}
    while cursor < total:
        token = struct.unpack_from(">I", data, cursor)[0]
        cursor += 4
        if token == 1:
            end = data.index(b"\0", cursor)
            stack.append(data[cursor:end].decode())
            cursor = (end + 4) & ~3
            nodes["/".join(stack) or "/"] = {}
        elif token == 2:
            stack.pop()
        elif token == 3:
            size, name_offset = struct.unpack_from(">2I", data, cursor)
            cursor += 8
            name = strings[name_offset:strings.index(b"\0", name_offset)].decode()
            nodes["/".join(stack) or "/"][name] = data[cursor:cursor + size]
            cursor = (cursor + size + 3) & ~3
        elif token == 4:
            pass
        elif token == 9:
            return nodes
        else:
            raise ValueError(f"Invalid token {token} at {cursor - 4:#x}")
    raise ValueError("Missing FDT_END")


def decode(value):
    if not value:
        return True
    if value[0] >= 32 and value.endswith(b"\0") and all(x in (0, 9, 10, 13) or 32 <= x < 127 for x in value):
        return value.rstrip(b"\0").decode().split("\0")
    if len(value) % 4 == 0:
        return [f"0x{x:x}" for x in struct.unpack(f">{len(value) // 4}I", value)]
    return value.hex()


def inventory(path):
    data = path.read_bytes()
    nodes = read_nodes(data)
    selected = {}
    for name, properties in nodes.items():
        if name == "/" or any(part in name for part in (
            "/memory", "/reserved-memory", "/chosen", "/cpus/cpu@", "interrupt-controller@", "ufs", "usb@"
        )):
            selected[name] = {key: decode(value) for key, value in properties.items()}
    return {"dtb_sha256": hashlib.sha256(data).hexdigest(), "nodes": selected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dtb", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps(inventory(args.dtb), indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result + "\n", encoding="utf-8")
    else:
        print(result)
