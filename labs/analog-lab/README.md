# REMELEC Analog Lab

This directory is the Phase 1 destination scaffold for Analog Lab. The working
implementation remains in `../remelec-analog/` until the extraction phase; it
is intentionally not copied or moved here in this structural change.

The project manifest and Python package metadata establish the future module
boundary. Its current runtime export continues to be discovered from
`../remelec-analog/lab.json` by `scripts/sync-labs.sh`.

No Digital Lab, RF Lab, or platform service is required to run the existing
Analog Lab implementation. Standalone execution and moving the implementation
into this package are subsequent migration work.

For the current application, dependency and test instructions remain in the
repository [README](../../README.md). The runtime is packaged from
`../remelec-analog/` during this transition; its tests run from that directory
after installing the editable project.
