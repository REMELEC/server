# REMELEC RF Lab

RF Lab is an independently installable Python package with a local web
interface and versioned HTTP API. It does not import, depend on, or call
Analog Lab, Digital Lab, Core, LDE, hardware services, or external simulation
software during normal standalone use. Calculations are deterministic ideal
circuit theory, not electromagnetic (EM) simulation.

## Standalone

Requires Python 3.10+ and Flask (installed from the declared package
dependency). From this directory:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
rf-lab serve
```

Open `http://127.0.0.1:8086/`. The command listens on `127.0.0.1:8086` by
default; configure `RF_LAB_HOST`, `RF_LAB_PORT`, and `RF_LAB_DATABASE`, or pass
`--host`, `--port`, and `--database` to `rf-lab serve`. The host must be
`127.0.0.1`, `::1`, or `localhost`. Requests must originate from loopback,
use a literal local Host, and, when present, a same-origin `Origin` header.
Forwarded headers are not trusted. This mitigates remote and browser
DNS-rebinding/cross-origin requests but is **not** user authentication:
other local processes can access the API and data. There is no supported
reverse-proxy or authenticated remote mode; do not expose this service
through a reverse proxy or other network. Such a mode requires real
authentication, a defined trust boundary, and explicit configuration. The
explicit Docker-only forwarding configuration and its risks are below.

Local SQLite data is stored in `rf-lab.sqlite3` by default. Newly created
database files use permissions no broader than 0600 and newly created parent
directories no broader than 0700 (subject to umask). Existing files and
directories are never chmodded; operators must secure those themselves.

The CLI also supports `rf-lab load --real-ohms 75 --imag-ohms 25`,
`rf-lab load --open`, `rf-lab load --short`, and JSON-on-stdin commands
`rf-lab abcd-to-s` and `rf-lab sweep`.

## Docker

Build only from this isolated directory:

```sh
docker build -t remelec-rf-lab:0.1.0 .
docker run --rm --network none \
  -v rf-lab-data:/data remelec-rf-lab:0.1.0
```

The default container command is `rf-lab serve`; it listens only at
**127.0.0.1:8086 inside the container**. Healthcheck: `GET /api/v1/health`;
SQLite: `/data/rf-lab.sqlite3` on the `/data` volume. The image runs as an
unprivileged user. The example above can be checked with `docker exec`; it
is intentionally inaccessible from the host.

To access the UI from the host, opt in explicitly to Docker bridge forwarding:

```sh
peer="$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')"
docker run --rm --network bridge \
  -e RF_LAB_HOST=0.0.0.0 -e RF_LAB_DOCKER_PEER="$peer" \
  -p 127.0.0.1:8086:8086 -v rf-lab-data:/data remelec-rf-lab:0.1.0
```

Then open `http://127.0.0.1:8086/`. Docker's bridge forwarding source must
match the configured **single private IPv4 address** exactly. Some Docker
platforms or custom networks use another forwarding address; inspect the
network and the container's request log rather than trusting an entire
subnet. `--docker-peer` is the equivalent CLI flag and requires explicit
`--host 0.0.0.0`; absent this opt-in, non-loopback clients remain rejected.
Host and Origin validation still applies; forwarded headers are never trusted.

**This is not authentication.** The app listens on all interfaces *inside*
the container. The configured peer and anyone able to impersonate or relay
through it can access sessions and activity; other privileged containers,
local users/processes, or Docker administrators may be able to do so. Publishing
to `127.0.0.1` is required, not sufficient for isolation on its own. Use only
on a trusted single-user host/network, do not publish on external interfaces,
and do not use a reverse proxy or remote forwarding. Core registration
does not authenticate this application. Future multi-user composition needs
real authentication and a separate, explicitly configured trust boundary.

## API v1

All calculation requests and responses are JSON:

| Method and route | Purpose |
|---|---|
| `GET /api/v1/health` | Version and health |
| `GET /api/v1/manifest` | Packaged laboratory manifest |
| `POST /api/v1/load/analyze` | Impedance, reflection coefficient, phase and VSWR |
| `POST /api/v1/network/abcd-to-s` | ABCD to S for equal real port references |
| `POST /api/v1/network/sweep` | Logarithmic frequency response of lumped R/L/C cascade |
| `GET /api/v1/practices` | Fundamentals exercise prompts |
| `POST /api/v1/practices/{id}/check` | Check an analytic answer |
| `POST /api/v1/sessions` | Start a local session |
| `/api/v1/sessions/{id}/activities` | Create/list contract-v1 activity records |
| `/api/v1/sessions/{id}/results` | Create/list contract-v1 result records |

Impedance is `{ "real": 75, "imag": 25 }` in ohms, or an ideal
`{ "kind": "open" }` / `{ "kind": "short" }`. A reference impedance is a
strictly positive real number in ohms. Complex values in responses use
`{ "real": ..., "imag": ... }`. A passive open or short has infinite VSWR
(encoded as `vswr: null, vswr_infinite: true`); an active load with `|Γ| > 1`
has undefined passive VSWR (`vswr_defined: false`). Invalid, non-finite,
singular, or out-of-range inputs return HTTP 400 with a JSON error.

Sweep elements are an ordered array of
`{ "topology": "series"|"shunt", "component": "resistor"|"inductor"|"capacitor", "value": number }`.
Values are positive and in Ω, H, or F according to component type. Sweeps use
1–32 elements and 2–1001 logarithmically spaced points, positive start/stop frequencies with
stop greater than start, and the same positive real reference impedance at
both ports. ABCD matrices use dimensionless A/D, B in Ω, and C in siemens;
the conversion assumes equal real references at both ports. Extreme numeric
inputs that cannot be represented safely are rejected with HTTP 400.

## REMELEC Core adapter

The package implements the **existing authenticated Core Registry API v1**
routes, not an invented platform or an LDE adapter. It can register the
packaged manifest (`POST /api/v1/laboratories`, scope
`laboratories:write`) and read its registration and compatibility verdict
(`GET /api/v1/laboratories/{id}` and
`GET /api/v1/laboratories/{id}/compatibility`, scope
`laboratories:read`). The `core-register` and `core-check` commands require a
Core base URL and operator-supplied token file; HTTPS is enforced except for
loopback development. RF Lab never generates, guesses, or stores Core
credentials. The adapter is tested against the repository's actual Core API
and authentication implementation.

Core registration does **not** make this standalone app use Core-managed
sessions, activity persistence, LDE, Analog Lab, or any Core orchestration.
Those are outside the existing registry contract and are not claimed here.
Local sessions, activities, and results use the shared v1.0 data shapes in
SQLite, without claims of Core-side synchronization.

The manifest is `manifest/lab.json` and declares package version `0.1.0`,
Core range `>=0.1.0 <0.2.0`, API `v1`, deployment image
`remelec-rf-lab:0.1.0`, container port `8086`, and health route. It deliberately
remains under `manifest/`; no top-level legacy `lab.json` or LDE export module
is provided.

## Model boundaries

The Smith chart plots the complex reflection coefficient on the unit disk with
constant-resistance and constant-reactance loci. Network elements are ideal,
linear, lumped R/L/C two-ports cascaded in their listed order. The conversion
uses the standard equal-reference ABCD/S equations. The exercises are analytic
fundamentals (matched, open, short and ideal quarter-wave transformer formula).
This MVP does not model distributed lines in its network solver, parasitics,
loss beyond ideal resistors, coupling, noise, nonlinear behavior, radiation,
or fields; it makes no EM accuracy claims and requires no hardware.
For active loads with `|Γ| > 1`, the numeric value remains visible, but the
marker is hidden and the UI explicitly notes that it is outside the passive
chart.

## Tests

Install the test extra with `python -m pip install -e '.[test]'`, then run
`pytest`. Tests include known analytic impedances/networks, input and
singularity errors, contract records, API routes, and an authenticated
loopback integration test against the actual Core registry API.
