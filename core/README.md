# REMELEC Core

Core owns the data-only laboratory registry. It does not import laboratory
packages or execute a manifest's legacy `export_module`. Registration
validates the manifest against the supplied, trusted schema and stores it in
SQLite. Registrations are immutable; duplicates are rejected.

Install with `pip install -e 'core[test]'` and run `pytest core/tests` from the
repository root. The `remelec_core` namespace is separate from the legacy
`remelec` compatibility namespace used by Analog Lab.

## Registry API

The WSGI factory `remelec_core.runtime:create_app_from_env` requires all of:

- `REMELEC_CORE_MANIFEST_SCHEMA`: trusted manifest schema JSON file.
- `REMELEC_CORE_REGISTRY_DB`: SQLite database file path.
- `REMELEC_CORE_AUTH_KEY_FILE`: file containing a random secret of at least
  32 bytes, restricted to the trusted issuer and verifier.
- `REMELEC_CORE_AUTH_ISSUER` and `REMELEC_CORE_AUTH_AUDIENCE`: exact token
  issuer and audience.
- `REMELEC_CORE_VERSION`: current Core semantic version.
- `REMELEC_CORE_API_VERSION`: supported lab API version.
- `REMELEC_CORE_DEPENDENCIES`: comma-separated available dependency names;
  set to an empty string if none are available.

For local development only, run
`flask --app remelec_core.runtime:create_app_from_env run`. Production use
requires a WSGI server, TLS, secured key distribution and a trusted issuer.
See [service identity](SERVICE_AUTH.md) for limitations and rotation.

`GET /api/v1/health` is public. The following routes require a bearer token
issued for this registry, with the indicated scope:

| Route | Scope |
|---|---|
| `POST /api/v1/laboratories` | `laboratories:write` |
| `GET /api/v1/laboratories` | `laboratories:read` |
| `GET /api/v1/laboratories/<id>` | `laboratories:read` |
| `GET /api/v1/laboratories/<id>/compatibility` | `laboratories:read` |

Compatibility checks Core's semantic version against the manifest's npm-style
range, the exact API version, planned status and required dependencies.
Unknown or malformed compatibility values fail closed. A valid registration
does not imply compatibility or authorize deployment; callers must check the
compatibility result. Image, migration and deployment checks remain future
work. The current transitional manifests do not yet declare a usable Core
version range.

The API is independent of the existing LDE/Analog Lab session routes; it does
not yet replace their authentication, persistence or integration.
