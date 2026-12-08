import time

import jwt
import pytest

from remelec_core.service_auth import AuthenticationError, ServiceAuth


KEY = b"a" * 32
OTHER_KEY = b"b" * 32


@pytest.fixture
def auth():
    return ServiceAuth(KEY, issuer="issuer", audience="station")


def signed_claims(**changes):
    now = int(time.time())
    claims = {
        "iss": "issuer",
        "aud": "station",
        "sub": "scheduler",
        "iat": now,
        "nbf": now,
        "exp": now + 60,
        "scopes": ["station:read"],
    }
    claims.update(changes)
    return jwt.encode(claims, KEY, algorithm="HS256")


def test_round_trip_and_exact_scope_permissions(auth):
    token = auth.issue_token("scheduler", ["station:read", "station:write"], 60)
    claims = auth.verify_token(token, ["station:read", "station:write"])
    assert claims["sub"] == "scheduler"
    assert claims["scopes"] == ["station:read", "station:write"]
    with pytest.raises(AuthenticationError):
        auth.verify_token(token, ["station"])


def test_registry_read_and_write_scopes_are_distinct(auth):
    token = auth.issue_token("registry-client", {"laboratories:read"}, 60)
    auth.verify_token(token, {"laboratories:read"})
    with pytest.raises(AuthenticationError):
        auth.verify_token(token, {"laboratories:write"})


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": int(time.time()) - 1},
        {"aud": "other-station"},
        {"aud": ["station", "other-station"]},
        {"iss": "other-issuer"},
        {"iat": int(time.time()) + 3600},
        {"nbf": int(time.time()) + 3600},
        {"exp": int(time.time()) + 600},
        {"iat": "not-a-date"},
        {"iat": True},
        {"nbf": None},
        {"exp": []},
        {"sub": ""},
        {"scopes": "station:read"},
        {"scopes": []},
        {"scopes": ["station:read", 1]},
    ],
)
def test_invalid_claims_fail_closed(auth, changes):
    with pytest.raises(AuthenticationError):
        auth.verify_token(signed_claims(**changes), ["station:read"])


@pytest.mark.parametrize("missing", ["iss", "aud", "sub", "iat", "nbf", "exp", "scopes"])
def test_required_claims_are_present(auth, missing):
    token = signed_claims()
    claims = jwt.decode(token, KEY, algorithms=["HS256"], options={"verify_aud": False})
    del claims[missing]
    with pytest.raises(AuthenticationError):
        auth.verify_token(jwt.encode(claims, KEY, algorithm="HS256"), ["station:read"])


def test_wrong_key_and_altered_signature_are_rejected(auth):
    token = auth.issue_token("scheduler", ["station:read"], 60)
    with pytest.raises(AuthenticationError):
        ServiceAuth(OTHER_KEY, "issuer", "station").verify_token(token, ["station:read"])
    header, payload, _ = token.split(".")
    other_signature = jwt.encode({"fake": True}, OTHER_KEY, algorithm="HS256").split(".")[2]
    with pytest.raises(AuthenticationError):
        auth.verify_token(f"{header}.{payload}.{other_signature}", ["station:read"])


def test_verifier_applies_its_own_lifetime_limit():
    issuer = ServiceAuth(KEY, "issuer", "station")
    verifier = ServiceAuth(KEY, "issuer", "station", max_lifetime_seconds=10)
    token = issuer.issue_token("scheduler", ["station:read"], 60)
    with pytest.raises(AuthenticationError):
        verifier.verify_token(token, ["station:read"])


def test_reversed_time_interval_is_rejected(auth):
    now = int(time.time())
    with pytest.raises(AuthenticationError):
        auth.verify_token(signed_claims(iat=now - 20, nbf=now - 30), ["station:read"])


@pytest.mark.parametrize("algorithm,key", [("HS384", KEY), ("none", "")])
def test_unapproved_algorithms_are_rejected(auth, algorithm, key):
    token = jwt.encode({"sub": "scheduler"}, key, algorithm=algorithm)
    with pytest.raises(AuthenticationError):
        auth.verify_token(token, ["station:read"])


@pytest.mark.parametrize("key", [None, "", b"short", "x" * 31, 123])
def test_key_must_be_explicit_and_long_enough(key):
    with pytest.raises(ValueError):
        ServiceAuth(key, "issuer", "station")


@pytest.mark.parametrize("issuer,audience", [("", "station"), ("issuer", ""), (" issuer", "station")])
def test_trust_boundary_must_be_explicit(issuer, audience):
    with pytest.raises(ValueError):
        ServiceAuth(KEY, issuer, audience)


@pytest.mark.parametrize("seconds", [0, -1, 301, True, 1.5])
def test_issue_rejects_invalid_lifetime(auth, seconds):
    with pytest.raises(ValueError):
        auth.issue_token("scheduler", ["station:read"], seconds)


@pytest.mark.parametrize("limit", [0, -1, 301, True, 1.5])
def test_configuration_rejects_invalid_lifetime_limits(limit):
    with pytest.raises(ValueError):
        ServiceAuth(KEY, "issuer", "station", max_lifetime_seconds=limit)


@pytest.mark.parametrize("scopes", [[], "station:read", [""], ["a b"], [None]])
def test_empty_or_malformed_scopes_are_never_permitted(auth, scopes):
    with pytest.raises(ValueError):
        auth.issue_token("scheduler", scopes, 60)
    with pytest.raises(ValueError):
        auth.verify_token(signed_claims(), scopes)


@pytest.mark.parametrize("token", ["", "not-a-jwt", "x" * 8193, None])
def test_malformed_tokens_fail_closed(auth, token):
    with pytest.raises(AuthenticationError):
        auth.verify_token(token, ["station:read"])
