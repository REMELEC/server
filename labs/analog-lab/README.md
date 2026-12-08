# REMELEC Analog Lab

The application, electronic domain, practices, component catalog and simulator
live here. The runtime manifest at `../remelec-analog/lab.json` preserves the
existing export directory and is still discovered by `scripts/sync-labs.sh`.
The electronic domain is `analog_lab`; `remelec` remains a compatibility
namespace, and the web application retains its `remelec_lab` name.

Install with `pip install -e '.[test]'`, then run `python -m pytest tests`.
See the repository [README](../../README.md) for standalone startup and its
local-only security limitations. The Docker image builds with this directory as
its build context.
