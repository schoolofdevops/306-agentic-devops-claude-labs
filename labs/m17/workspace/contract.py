"""The operating contract: one TOML file per agent (contracts/<agent>.toml), checked against contracts/contract.schema.json.

The validator below understands the parts of JSON Schema that file uses (type, required, properties,
additionalProperties, enum, minimum, maximum, pattern, minLength, items, minItems), so it needs only Python 3.11+.
One rule is not expressible in that schema and is checked here: the next level must be above the current one.
"""
import json
import re
import tomllib
from pathlib import Path

SCHEMA = Path(__file__).resolve().parent / "contracts" / "contract.schema.json"
LEVELS = ["L0", "L1", "L2", "L3", "L4"]
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}


def load(path):
    with open(path, "rb") as f:
        return tomllib.load(f)


def _check(value, schema, where, errors):
    t = schema.get("type")
    if t and not (isinstance(value, TYPES[t]) and not (t in ("integer", "number") and isinstance(value, bool))):
        errors.append(f"{where}: should be {t}, is {type(value).__name__}")
        return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where}: {value!r} is not one of {', '.join(map(str, schema['enum']))}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{where}: {value} is below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{where}: {value} is above {schema['maximum']}")
    if isinstance(value, str):
        if len(value.strip()) < schema.get("minLength", 0):
            errors.append(f"{where}: too short")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{where}: {value!r} is not allowed here")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{where}: needs at least {schema['minItems']} entries")
        for i, item in enumerate(value):
            _check(item, schema.get("items", {}), f"{where}[{i}]", errors)
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errors.append(f"{where + '.' if where else ''}{k}: missing")
        for k, v in value.items():
            if k in props:
                _check(v, props[k], f"{where + '.' if where else ''}{k}", errors)
            elif schema.get("additionalProperties") is False:
                errors.append(f"{where + '.' if where else ''}{k}: not a contract field")


def validate(data, schema=None):
    schema = schema or json.loads(SCHEMA.read_text())
    errors = []
    _check(data, schema, "", errors)
    cur, nxt = data.get("level"), (data.get("next_level") or {}).get("level")
    if cur in LEVELS and nxt in LEVELS and LEVELS.index(nxt) <= LEVELS.index(cur):
        errors.append(f"next_level.level: {nxt} is not above the current level {cur}")
    return errors


def validate_file(path):
    try:
        data = load(path)
    except (tomllib.TOMLDecodeError, OSError) as e:
        return [f"{Path(path).name}: not valid TOML: {e}"]
    errors = validate(data)
    if data.get("agent") and Path(path).stem != data["agent"]:
        errors.append(f"agent: {data['agent']!r} but the file is {Path(path).name}")
    return errors
