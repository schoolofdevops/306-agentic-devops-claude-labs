from pathlib import Path

import yaml

RULES_FILE = Path(__file__).resolve().parents[1] / "config" / "shipping.yaml"


def load_rules(path: Path = RULES_FILE) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def quote(rules: dict, zone: str, weight_kg: float) -> float:
    rate = rules["zones"][zone]
    return round(rate["base"] + rate["per_kg"] * weight_kg, 2)
