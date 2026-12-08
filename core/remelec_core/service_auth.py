"""Short-lived, explicitly configured service-to-service credentials."""

import re
import time
from collections.abc import Iterable
from dataclasses import dataclass

import jwt

_ALGORITHM = "HS256"
_SCOPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._/-]*$")
_MAX_TOKEN_LENGTH = 8192
_MAX_NUMERIC_DATE = 2**53 - 1


class AuthenticationError(ValueError):
    """A token is invalid or does not grant the required permissions."""


def _nonempty_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{name} must be a non-empty, trimmed string")
    return value


def _scopes(value: Iterable[str]) -> frozenset[str]:
    if isinstance(value, (str, bytes)):
        raise ValueError("scopes must be a non-empty collection of scope strings")
    try:
        scopes = list(value)
    except TypeError as exc:
        raise ValueError("scopes must be a non-empty collection of scope strings") from exc
    if not scopes or any(not isinstance(scope, str) or not _SCOPE.fullmatch(scope) for scope in scopes):
        raise ValueError("invalid or empty scopes")
    return frozenset(scopes)


@dataclass(frozen=True)
class ServiceAuth:
    """Issue and verify HS256 tokens with a shared, high-entropy secret."""

    key: str | bytes
    issuer: str
    audience: str
    max_lifetime_seconds: int = 300

    def __post_init__(self) -> None:
        if not isinstance(self.key, (str, bytes)):
            raise ValueError("key must be explicit bytes or a string")
        key_bytes = self.key.encode("utf-8") if isinstance(self.key, str) else self.key
        if len(key_bytes) < 32:
            raise ValueError("key must contain at least 32 bytes")
        _nonempty_text(self.issuer, "issuer")
        _nonempty_text(self.audience, "audience")
        if type(self.max_lifetime_seconds) is not int or not 1 <= self.max_lifetime_seconds <= 300:
            raise ValueError("max_lifetime_seconds must be an integer between 1 and 300")

    def issue_token(self, subject: str, scopes: Iterable[str], lifetime_seconds: int) -> str:
        """Create a token for a service identity and its explicitly granted scopes."""
        subject = _nonempty_text(subject, "subject")
        granted_scopes = _scopes(scopes)
        if type(lifetime_seconds) is not int or not 1 <= lifetime_seconds <= self.max_lifetime_seconds:
            raise ValueError("invalid token lifetime")
        now = int(time.time())
        return jwt.encode(
            {
                "iss": self.issuer,
                "aud": self.audience,
                "sub": subject,
                "iat": now,
                "nbf": now,
                "exp": now + lifetime_seconds,
                "scopes": sorted(granted_scopes),
            },
            self.key,
            algorithm=_ALGORITHM,
        )

    def verify_token(self, token: str, required_scopes: Iterable[str]) -> dict:
        """Verify all claims and return them only when every required scope is present."""
        required = _scopes(required_scopes)
        if not isinstance(token, str) or not token or len(token) > _MAX_TOKEN_LENGTH:
            raise AuthenticationError("invalid service token")
        try:
            claims = jwt.decode(
                token,
                self.key,
                algorithms=[_ALGORITHM],
                issuer=self.issuer,
                audience=self.audience,
                options={
                    "require": ["iss", "aud", "sub", "iat", "nbf", "exp", "scopes"],
                    "strict_aud": True,
                },
            )
            _nonempty_text(claims["sub"], "subject")
            for name in ("iat", "nbf", "exp"):
                if type(claims[name]) is not int or not 0 <= claims[name] <= _MAX_NUMERIC_DATE:
                    raise ValueError("invalid numeric date")
            if not claims["iat"] <= claims["nbf"] < claims["exp"]:
                raise ValueError("invalid token time interval")
            if claims["exp"] - claims["iat"] > self.max_lifetime_seconds:
                raise ValueError("token lifetime exceeds the limit")
            if not isinstance(claims["scopes"], list):
                raise ValueError("invalid scopes claim")
            granted = _scopes(claims["scopes"])
            if not required.issubset(granted):
                raise ValueError("insufficient scopes")
        except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError) as exc:
            raise AuthenticationError("invalid service token") from exc
        return claims
