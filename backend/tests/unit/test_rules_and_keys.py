import pytest
from pydantic import ValidationError

from app.schemas import FlagCreateRequest, FlagSettingUpdateRequest, RuleSchema
from app.security import generate_api_key, hash_api_key


def test_generate_api_key_returns_high_entropy_key_sha256_hash_and_prefix() -> None:
    raw_key, key_hash, prefix = generate_api_key()
    assert len(raw_key) >= 40
    assert len(prefix) == 8
    assert raw_key.startswith(prefix)
    assert len(key_hash) == 64
    assert key_hash == hash_api_key(raw_key)
    assert raw_key != key_hash


def test_valid_rules_and_rollout_accepted() -> None:
    payload = FlagSettingUpdateRequest(
        enabled=True,
        rollout_percent="33.33",
        rules=[
            RuleSchema(attribute="country", operator="equals", value="IN", serve=True),
            RuleSchema(attribute="plan", operator="in", value=["pro", "team"], serve=True),
            RuleSchema(attribute="beta", operator="not_equals", value=True, serve=False),
            RuleSchema(attribute="tier", operator="equals", value=2, serve=True),
        ],
        expected_version=1,
    )
    assert float(payload.rollout_percent) == 33.33
    assert len(payload.rules) == 4


def test_invalid_rules_and_rollout_rejected() -> None:
    with pytest.raises(ValidationError):
        RuleSchema(attribute="country", operator="contains", value="IN", serve=True)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        RuleSchema(attribute="plan", operator="in", value="pro", serve=True)

    with pytest.raises(ValidationError):
        RuleSchema(attribute="plan", operator="in", value=[], serve=True)

    with pytest.raises(ValidationError):
        RuleSchema(attribute="plan", operator="in", value=[f"v{i}" for i in range(51)], serve=True)

    with pytest.raises(ValidationError):
        RuleSchema(attribute="country", operator="equals", value=["IN"], serve=True)

    with pytest.raises(ValidationError):
        RuleSchema(attribute="country", operator="equals", value="IN", serve="yes")  # type: ignore[arg-type]

    rules_21 = [
        RuleSchema(attribute="country", operator="equals", value="IN", serve=True)
        for _ in range(21)
    ]
    with pytest.raises(ValidationError):
        FlagSettingUpdateRequest(
            enabled=True,
            rollout_percent=50,
            rules=rules_21,
            expected_version=1,
        )

    for bad_rollout in (-1, 100.01, "12.345", True):
        with pytest.raises(ValidationError):
            FlagSettingUpdateRequest(
                enabled=True,
                rollout_percent=bad_rollout,
                rules=[],
                expected_version=1,
            )

    with pytest.raises(ValidationError):
        FlagSettingUpdateRequest(expected_version=1)

    with pytest.raises(ValidationError):
        FlagSettingUpdateRequest(enabled=None, expected_version=1)

    partial = FlagSettingUpdateRequest(enabled=True, expected_version=1)
    assert partial.enabled is True
    assert partial.rollout_percent is None
    assert partial.rules is None


def test_invalid_flag_key_patterns_rejected() -> None:
    for bad_key in ("ab", "Bad_Key", "has space", "a" * 101, "bad.key"):
        with pytest.raises(ValidationError):
            FlagCreateRequest(key=bad_key)

    valid = FlagCreateRequest(key="new_checkout-v2")
    assert valid.key == "new_checkout-v2"
