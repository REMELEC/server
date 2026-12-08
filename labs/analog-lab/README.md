# REMELEC Analog Lab

The application, electronic domain, practices, component catalog and simulator
live here. `manifest/lab.json` is the versioned lab manifest; its packaged copy
in `remelec_lab/manifest/lab.json` is checked for equivalence in the tests.
The separate legacy discovery manifest at `../remelec-analog/lab.json`
preserves the export directory used by `scripts/sync-labs.sh`.
The electronic domain is `analog_lab`; `remelec` remains a compatibility
namespace, and the web application retains its `remelec_lab` name.

`GET /api/v1/manifest` returns the public manifest, and `GET /api/v1/health`
returns `{"success": true}` as a liveness check. Neither needs a session.
Liveness does not check ngspice, external services or station readiness; the
existing `/health/sim` and `/health/slot/<n>` readiness checks remain separate.
Standalone mode still restricts requests to local hosts.

Install with `pip install -e '.[test]'`, then run `python -m pytest tests`.
See the repository [README](../../README.md) for standalone startup and its
local-only security limitations. The Docker image builds with this directory as
its build context.
