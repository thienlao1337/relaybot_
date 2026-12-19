"""Telegram Mini App initData validation (security.validate_init_data).

The fixtures sign data exactly the way Telegram does, so these tests pin the
algorithm itself: a regression here would let a forged request act as any user.
"""

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import config
from security import MAX_AGE_SECONDS, validate_init_data


def sign(fields: dict[str, str], token: str = config.BOT_TOKEN) -> str:
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret, data_check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": digest})


def fields(**overrides: str) -> dict[str, str]:
    base = {
        "auth_date": str(int(time.time())),
        "query_id": "AAH-test",
        "user": json.dumps({"id": 42, "first_name": "Ivan", "language_code": "uk"}),
    }
    return {**base, **overrides}


def test_valid_init_data_is_accepted_and_user_is_decoded():
    result = validate_init_data(sign(fields()))
    assert result is not None
    assert result["user"]["id"] == 42
    assert "hash" not in result


def test_tampered_field_is_rejected():
    signed = sign(fields())
    forged = signed.replace("%22id%22%3A+42", "%22id%22%3A+1")
    assert forged != signed
    assert validate_init_data(forged) is None


def test_signature_from_another_bot_token_is_rejected():
    assert validate_init_data(sign(fields(), token="999:OTHER-BOT")) is None


def test_stale_init_data_is_rejected():
    old = str(int(time.time()) - MAX_AGE_SECONDS - 5)
    assert validate_init_data(sign(fields(auth_date=old))) is None


def test_missing_hash_and_empty_input_are_rejected():
    assert validate_init_data("") is None
    assert validate_init_data(urlencode(fields())) is None


def test_malformed_user_json_is_rejected_even_when_signed():
    assert validate_init_data(sign(fields(user="{not json"))) is None


def test_init_data_without_auth_date_is_rejected():
    """Unsigned freshness would let a leaked initData string be replayed forever."""
    no_date = fields()
    del no_date["auth_date"]
    assert validate_init_data(sign(no_date)) is None
