"""JOYCO texture set v1. Also usable from a build without Blender."""
import hashlib
import json
from pathlib import Path
import re
import struct

SCHEMA = "joyco.texture-sets"
MAPS_SCHEMA = "joyco.texture-maps"
VERSION = 1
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


def slot_name(name):
    if not name.startswith("TS."):
        raise ValueError(f"{name}: expected a TS. color code")
    return check_name(name[3:])


def typescript(data):
    """Distinct name spaces. Only runtime code may choose the shader and its sets."""
    def union(keys):
        return " | ".join(repr(check_name(k)) for k in sorted(keys)) or "never"
    return (f"export type MaterialSlot = {union(data['slots'])}\n"
            f"export type TextureSet = {union(data['sets'])}\n")


def _uses_texture(value):
    if isinstance(value, dict):
        return any(key.lower().endswith("texture") or _uses_texture(item)
                   for key, item in value.items() if key != "extras")
    if isinstance(value, list):
        return any(_uses_texture(item) for item in value)
    return False


def read_glb(path, *, require_mesh=True):
    with path.open("rb") as stream:
        magic, version, size, length, kind = struct.unpack("<4sIII4s", stream.read(20))
        if (magic, version, size, kind) != (b"glTF", 2, path.stat().st_size, b"JSON") or length > size - 20:
            raise ValueError("Incomplete GLB")
        doc = json.loads(stream.read(length))
    if require_mesh and not doc.get("meshes"):
        raise ValueError("Expected a mesh export")
    if doc.get("images") or doc.get("textures") or _uses_texture(doc.get("materials", [])):
        raise ValueError("JOYCO requires a texture-free GLB. Export maps separately.")
    return doc


def glb_slots(doc):
    slots = {}
    names = []
    for mat in doc.get("materials", []):
        name = check_name(mat.get("name", ""))
        if ("KHR_materials_unlit" not in doc.get("extensionsUsed", [])
                or mat.get("extensions", {}).get("KHR_materials_unlit") != {}):
            raise ValueError(f"{name}: expected an unlit GLB color code")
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
    if any("sets" in slot or "set" in slot for slot in slots.values()):
        raise ValueError("Choose texture sets in runtime code, not in manifest slots")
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
    validate_sets(data, root, attributes)
    for key in variants:
        name, _, obj = key.partition("/")
        if name not in slots or obj not in slots[name]["objects"]:
            raise ValueError(f"Unknown material variant {key}")


def validate_sets(data, root, attributes=None):
    for name, group in data["sets"].items():
        check_name(name)
        if group["uv"] not in UVS or not isinstance(group["maps"], dict) or not group["maps"]:
            raise ValueError(f"{name}: invalid maps or UV layer")
        channel = f"TEXCOORD_{UVS.index(group['uv'])}"
        if attributes is not None and channel not in attributes:
            raise ValueError(f"{name}: missing {group['uv']} ({channel}) in GLB")
        for map_name, path in group["maps"].items():
            check_name(map_name)
            relative_file(root, path)


def validate_maps(data, root):
    """Check the standalone maps ZIP without asserting a GLB or source hash."""
    if data["schema"] != MAPS_SCHEMA or type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("Unsupported map manifest")
    validate_sets(data, root)
    for name, slot in data["slots"].items():
        check_name(name)
        if not slot["objects"] or len(slot["color"]) != 4:
            raise ValueError(f"{name}: invalid map slot")


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--blend", type=Path)
    parser.add_argument("--variant", action="append", default=[])
    parser.add_argument("--types", type=Path, help="Write TypeScript unions after validation")
    args = parser.parse_args()
    try:
        data = json.loads(args.manifest.read_text(encoding="utf-8"))
        if data["schema"] == MAPS_SCHEMA:
            if args.blend or args.variant:
                raise ValueError("Source and variant checks require the GLB bundle")
            validate_maps(data, args.manifest.parent)
        else:
            validate(data, args.manifest.parent, args.variant, args.blend)
        if args.types:
            args.types.write_text(typescript(data), encoding="utf-8")
    except (OSError, KeyError, ValueError, TypeError, AttributeError, IndexError, struct.error) as exc:
        parser.error(str(exc))
