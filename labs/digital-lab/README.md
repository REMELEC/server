# REMELEC Digital Lab

Digital Lab 0.1.0 is a functional, standalone combinational-logic laboratory.
It does not import Analog Lab, contact physical hardware, or require LDE,
Redis, MQTT, Core, or another REMELEC service to edit and simulate circuits.
Simulation results are calculated by the Boolean logic engine; the editor does
not substitute sample values for circuit execution.

## Features

- Visual SVG editor: add, move, relabel and remove components; connect output
  pins to input pins and toggle input values.
- INPUT/OUTPUT and AND, OR, NOT, NAND, NOR, XOR, XNOR and BUFFER components.
- Circuit validation for malformed endpoints, pin errors, missing drivers,
  duplicate connections/labels, disconnected inputs and combinational cycles.
- Boolean simulation, truth tables (up to 12 inputs), and a virtual logic
  analyzer that evaluates up to 256 input steps.
- Executable AND, OR, XOR and inverter exercises, checked against computed
  truth tables.
- Versioned `/api/v1` manifest, health, local session, circuit, practice,
  activity and result endpoints.
- Offline CLI and a standalone Docker image with a persistent SQLite mount.

Sequential logic, electrical/SPICE behavior and physical hardware are out of
scope for this first version.

## Python standalone

Python 3.10 or later is required:

```sh
cd labs/digital-lab
python -m pip install -e '.[test]'
digital-lab serve
```

Open <http://127.0.0.1:8060>. The server binds to loopback on port **8060** by
default. Set `--host` and `--port` to override, for example
`digital-lab serve --host 127.0.0.1 --port 8060`.
The package intentionally constrains Flask to `<3` and Werkzeug to `<3` for
joint installation with `labdiscoverylib`.

The SQLite database defaults to
`~/.local/share/remelec-digital-lab/digital-lab.sqlite3`; override it with
`--database /path/to/data.sqlite3` or `DIGITAL_LAB_DATABASE`. On first startup
the app creates a random 48-byte Flask signing key beside the database in a
`.secret` file with owner-only permissions; keep that file with the database to
resume browser sessions after restart. `DIGITAL_LAB_SECRET_KEY` can supply a
separately managed stable key instead. Browser writes require the session's
CSRF token. This is a local standalone session, **not user authentication**:
keep the default loopback binding and do not expose this development server
to a remote or untrusted network. TLS and a stable cookie key do not add user
authentication. Remote use is not supported or claimed safe; it would require
an authenticated, trusted front end not supplied by this lab. Set
`DIGITAL_LAB_COOKIE_SECURE=true` only when a browser reaches this service over
trusted TLS; that flag does not add authentication or make remote access safe.

The database accepts only loopback Host names by default (`localhost`,
`127.0.0.1`, `::1`). Unsafe requests require an exact same-origin `Origin`;
missing or cross-origin values and unknown Host headers are rejected to reduce
DNS-rebinding risk. Override `DIGITAL_LAB_ALLOWED_HOSTS` only for an explicitly
configured trusted proxy/host. This check is not user authentication and does
not make remote access safe.

### CLI

All commands use circuit JSON with `schema_version: "1.0"` and the same
`nodes`/`connections` model used by `PUT /api/v1/circuit`.

```sh
digital-lab validate circuit.json
digital-lab simulate circuit.json --inputs '{"input-a":true,"input-b":false}'
digital-lab truth-table circuit.json
digital-lab analyze circuit.json --samples 16
```

`validate` exits 0 for a valid circuit and 1 for circuit validation issues.
The other commands print computed JSON or a non-zero error.

## Docker standalone

The isolated image uses `python:3.10-slim` (compatible with the package's
`requires-python = ">=3.10"`). Build locally from this directory; this does
not publish an image:

```sh
docker build -t remelec-digital-lab:0.1.0 .
docker run --rm -p 127.0.0.1:8080:8080 \
  --mount type=volume,source=digital-lab-data,target=/data \
  remelec-digital-lab:0.1.0
```

The container listens on **8080**, binds to `0.0.0.0` inside its network
namespace, runs as UID/GID **10001**, and stores SQLite at
`/data/digital-lab.sqlite3` and its generated signing key at
`/data/digital-lab.sqlite3.secret`. Mount `/data` persistently. Port 8080 is published
on **127.0.0.1 only** by default. The web server has no user authentication:
do not change the publication to `0.0.0.0` or treat Host/Origin checks as
remote-access protection. The image has an HTTP liveness healthcheck at
`/api/v1/health`. It does not configure a reverse proxy, TLS termination, or
external identity provider. New SQLite files are created as mode `0600` and
new data directories as `0700`; existing file and directory permissions are
left unchanged. An existing session secret with group/other permissions is
rejected rather than silently chmodded.

## API and contracts

The API compatibility identifier is **`v1`** at `/api/v1`; it is distinct from
the **`1.0`** schema versions carried by the shared contract records.
`GET /api/v1/manifest` and
`GET /api/v1/health` are public. `GET /api/v1/session` creates a signed local
browser session; mutation routes require its `X-CSRF-Token`. Circuit records
are scoped by the signed session cookie. Session, activity and result records
use `schema_version: "1.0"` and the schemas under
`../../shared/contracts/schemas/`. The versioned manifest source is
`manifest/lab.json`; an identical copy is packaged at
`src/digital_lab/resources/manifest/lab.json` and served by the API. Tests
assert both copies agree.

The manifest deliberately stays at `manifest/lab.json`. **Do not add**
`labs/digital-lab/lab.json`: `scripts/sync-labs.sh` discovers that legacy
top-level pattern and this lab has no LDE export module.

Important endpoints:

| Method and route | Purpose |
|---|---|
| `GET /api/v1/manifest`, `GET /api/v1/health` | Public metadata and liveness |
| `GET /api/v1/session` | Start/resume a local browser session |
| `GET/PUT /api/v1/circuit` | Read/save this session's circuit |
| `POST /api/v1/circuit/validate` | Validate the saved graph |
| `POST /api/v1/circuit/simulate` | Calculate output values for input assignments |
| `GET /api/v1/circuit/truth-table` | Calculate all input combinations |
| `POST /api/v1/circuit/analyzer` | Calculate digital signal traces |
| `GET /api/v1/practices`, `POST /api/v1/practices/{id}/check` | List and execute exercises |
| `GET /api/v1/activities`, `GET /api/v1/results` | Read session-scoped contract records |

## Docker/standalone manifest values

`manifest/lab.json` follows shared manifest schema **1.0**. Its lab release
`version` is **0.1.0** (separate from `schema_version` and API compatibility).
Its Core compatibility range is `>=0.1.0 <0.2.0` and its API compatibility
identifier is `v1`; neither declares compatibility with all future Core
releases.
The `deployment` values document the local image tag
`remelec-digital-lab:0.1.0` and container `port: 8080`; they do not publish or
pull an image. Python standalone uses port 8060 by default instead. `status`
is `active` for the working standalone lab; `capabilities` list implemented
functions, while no external service is declared in `dependencies`.

## REMELEC integration status and limitation

The existing Core registry API is the only compatible current Core interface
for this laboratory. `CoreRegistryClient` uses its real
`POST /api/v1/laboratories` and
`GET /api/v1/laboratories/remelec-digital/compatibility` routes with a bearer
JWT. It never silently sends an unauthenticated request. Use a short-lived
token issued by the configured Core identity with `laboratories:write` for
registration or `laboratories:read` for compatibility:

```sh
export REMELEC_CORE_API_URL=https://core.example.invalid/api/v1
export REMELEC_CORE_TOKEN_FILE=/run/secrets/core_registry_token
digital-lab core-register
digital-lab core-compatibility
```

For local Core development only, an `http://localhost` or loopback API URL is
also accepted. The remote URL must use HTTPS. The token must be issued by the
existing Core service for the exact issuer, audience and scope configured
there; the lab does not mint or weaken Core credentials.

This is **registry integration only**, not a claim that the lab is fully
integrated with Core or LDE. Current Core has no generic session, activity or
result ingestion API. The existing station adapter API manages physical
hardware leases and commands; no digital station is provisioned for this
MVP, and its hardware operations are not a valid simulation backend. Thus the
lab stores contract-shaped sessions, activity and results locally in SQLite
but does not forward them to Core, LDE, or the hardware adapter. Full platform
session/result integration is blocked until REMELEC supplies a suitable
authenticated API and a compatible digital station mapping.

## Tests

From this directory:

```sh
python -m pytest -q
```

Tests cover gate truth functions, malformed/adversarial circuits, wiring
validation and cycles, API authentication/CSRF behavior, session isolation,
shared contract schemas, real Core registry API routes and installed package
resources.
