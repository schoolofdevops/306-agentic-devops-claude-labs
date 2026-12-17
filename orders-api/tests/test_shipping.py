from src.shipping import quote, load_rules


def test_rules_load_from_repository_file():
    rules = load_rules()
    assert "domestic" in rules["zones"]


def test_quote_adds_per_kilo_cost():
    rules = {"zones": {"domestic": {"base": 5.0, "per_kg": 1.5}}}
    assert quote(rules, "domestic", 2.0) == 8.0


def test_quote_unknown_zone_raises():
    import pytest
    with pytest.raises(KeyError):
        quote({"zones": {}}, "mars", 1.0)
