"""The settings in deploy/ must parse and stay in range. Runs before every pull request:
    python3 -m unittest discover -s tests
"""
import unittest
from pathlib import Path

KNOWN = {"APP_VERSION", "FAULT_ENABLED", "FAULT_ERROR_RATE", "FAULT_LATENCY_MS", "FAULT_LATENCY_JITTER_MS",
         "FAULT_RATE_LIMIT"}


def read_env(path):
    out = {}
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep:
            raise ValueError(f"{path}:{n}: not KEY=value")
        out[key.strip()] = value.strip()
    return out


class DeployConfig(unittest.TestCase):
    def setUp(self):
        self.env = read_env(Path(__file__).resolve().parent.parent / "deploy" / "inventory-api.env")

    def test_known_keys_only(self):
        self.assertEqual(set(self.env) - KNOWN, set())

    def test_fault_switch_is_a_boolean(self):
        self.assertIn(self.env.get("FAULT_ENABLED", "false"), {"true", "false"})

    def test_error_rate_in_range(self):
        self.assertTrue(0.0 <= float(self.env.get("FAULT_ERROR_RATE", "0")) <= 1.0)

    def test_latency_not_negative(self):
        self.assertGreaterEqual(int(self.env.get("FAULT_LATENCY_MS", "0")), 0)


if __name__ == "__main__":
    unittest.main()
