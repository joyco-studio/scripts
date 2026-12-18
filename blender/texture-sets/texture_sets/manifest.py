"""JOYCO texture set v1. Also usable from a build without Blender."""
import hashlib
import json
from pathlib import Path
import re
import struct

SCHEMA = "joyco.texture-sets"
VERSION = 1
ROLES = ("color", "orm", "normal", "lightmap")
UVS = ("Bake0", "Bake1")


def blend_hash(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()[:12]


def stamp(value):
    return {"schema": SCHEMA, "version": VERSION, "blendHash": value}


def check_name(name):
    if not re.fullmatch('[a-z][a-z0-9-]*', name):
        raise ValueError(f"Invalid name {name!r}. Use lowercase letters, digits and hyphens, starting with a letter")
    return name


def read_glb(path):
    with path.open("rb") as stream:
        magic, version, size, length, kind = struct.unpack("<4sIII4s", stream.read(20))
        if (magic, version, size, kind) != (b"glTF", 2, path.stat().st_size, b"JSON") or length > size - 20:
            raise ValueError("Incomplete GLB")
        doc = json.loads(stream.read(length))
    if not doc.get("meshes") or doc.get("images") or doc.get("textures"):
        raise ValueError("Expected a mesh export without textures")
    return doc


def glb_slots(doc):
    slots = {}
    names = []
    for mat in doc.get("materials", []):
        name = check_name(mat.get("name", ""))
        if name in slots:
            raise ValueError(f"Duplicate GLB slot {name}")
        names.append(name)
        color = mat.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])
        slots[name] = {"color": color, "objects": set()}
    for node in doc["nodes"]:
        if "mesh" not in node:
            continue
        for prim in doc["meshes"][node["mesh"]]["primitives"]:
            if "material" not in prim or not node.get("name"):
                raise ValueError("Manifest requires named objects with assigned material slots")
            if "TEXCOORD_0" not in prim["attributes"]:
                raise ValueError(f"{node['name']}: missing Bake0 in GLB")
            slots[names[prim["material"]]]["objects"].add(node["name"])
    for slot in slots.values():
        slot["objects"] = sorted(slot["objects"])
    return slots


def relative_file(root, name):
    path = (root / name).resolve()
    if not name or Path(name).is_absolute() or '\\' in name or not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"Missing or invalid relative file: {name}")
    return path


def validate(data, root, variants=(), blend=None):
    """Validate exported data or a downstream atlas rewrite, including optional code variants."""
    if data["schema"] != SCHEMA or type(data["version"]) is not int or data["version"] != VERSION:
        raise ValueError("Unsupported texture sets schema or version")
    source = data["source"]
    if not isinstance(source["blend"], str) or not source["blend"].lower().endswith(".blend"):
        raise ValueError("Expected the source .blend filename")
    if not source["glb"].lower().endswith(".glb"):
        raise ValueError("Expected a .glb filename")
    digest = source["blendHash"]
    if not re.fullmatch('[0-9a-f]{12}', digest) or (blend and blend_hash(blend) != digest):
        raise ValueError("Invalid or stale blendHash")
    doc = read_glb(relative_file(root, source["glb"]))
    joyco = doc["asset"].get("extras", {}).get("joyco", {})
    if any(joyco.get(k) != v for k, v in stamp(digest).items()):
        raise ValueError("GLB and manifest have different source metadata")
    slots = data["slots"]
    expected = glb_slots(doc)
    if slots.keys() != expected.keys():
        raise ValueError("GLB and manifest slots differ")
    for name, slot in slots.items():
        if slot["color"] != expected[name]["color"] or sorted(slot["objects"]) != expected[name]["objects"]:
            raise ValueError(f"{name}: color or objects differ from GLB")
        if not (0 <= slot["uvCoverage"] <= 1 and 0 <= slot["area"] < float('inf')):
            raise ValueError(f"{name}: invalid slot metrics")
    # Sets have no fixed slot assignment. Check the channels actually used
    # by mesh nodes without requiring every mesh to provide every channel.
    attributes = {key for node in doc["nodes"] if "mesh" in node
                  for prim in doc["meshes"][node["mesh"]]["primitives"] for key in prim["attributes"]}
    for name, group in data["sets"].items():
        check_name(name)
        if group["uv"] not in UVS or not group["maps"] or set(group["maps"]).difference(ROLES):
            raise ValueError(f"{name}: invalid maps or UV layer")
        channel = f"TEXCOORD_{UVS.index(group['uv'])}"
        if channel not in attributes:
            raise ValueError(f"{name}: missing {group['uv']} ({channel}) in GLB")
        for path in group["maps"].values():
            relative_file(root, path)
    for key in variants:
        name, _, obj = key.partition("/")
        if name not in slots or obj not in slots[name]["objects"]:
            raise ValueError(f"Unknown material variant {key}")


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--blend", type=Path)
    parser.add_argument("--variant", action="append", default=[])
    args = parser.parse_args()
    try:
        data = json.loads(args.manifest.read_text(encoding="utf-8"))
        validate(data, args.manifest.parent, args.variant, args.blend)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, IndexError, struct.error) as exc:
        parser.error(str(exc))
