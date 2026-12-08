# Service identity

`remelec_core.service_auth.ServiceAuth` provides an HS256 JWT primitive used by
the Core registry API. It does not replace LDE authentication or provide a
credential store. Install the core package and pass an explicit key, issuer,
and audience:

```python
from remelec_core.service_auth import AuthenticationError, ServiceAuth

auth = ServiceAuth(key=secret_from_secret_manager, issuer="scheduler", audience="station")
token = auth.issue_token("scheduler-service", ["station:read"], lifetime_seconds=60)
claims = auth.verify_token(token, required_scopes=["station:read"])
```

The secret must be at least 32 bytes of cryptographically random material;
length alone cannot establish entropy. Generate and distribute it securely, never
hardcode it, and use distinct secrets per trust boundary. HS256 is symmetric:
every verifier can also mint tokens. Use separate issuer/audience/key
combinations to restrict trust. The token must contain all requested scopes;
an empty scope request is rejected. Issuer and audience are exact, and
expiration, not-before, issued-at, signature, algorithm, subject, and maximum
lifetime (at most 300 seconds) are checked with no clock-skew allowance.
Synchronize service clocks. Invalid tokens raise `AuthenticationError`;
invalid local configuration and invalid required scopes raise `ValueError`.

Tokens are bearer credentials: use TLS on every hop, protect logs and storage,
and do not put tokens in URLs. This primitive does not prevent replay or provide
revocation, discovery, key distribution, or transport authentication. Keep
lifetimes short and enforce authorization at the consuming endpoint.

For rotation, provision a new secret securely to issuers and verifiers, switch
issuance, and only accept the old key for a bounded overlap no longer than the
maximum token lifetime. This module verifies one explicitly supplied key at a
time; orchestration of overlap and retirement belongs to the integration layer.
