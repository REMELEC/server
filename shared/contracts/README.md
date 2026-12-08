# Initial integration contracts

The JSON Schemas in `schemas/` define the first versioned boundaries for:

- laboratory manifests (`lab-manifest.schema.json`);
- laboratory exports consumed by the LDE configuration builder
  (`lde-export.schema.json`);
- station registrations consumed by the station adapter
  (`station-registry.schema.json`).

Schema version `1.0` is an initial compatibility boundary, not a finalized
public API. The export schemas accept payloads without `schema_version` during
the transition because the current Analog Lab exporter does not emit it yet.
The existing consumers ignore unknown properties, so exporters can adopt the
version field without changing generated LDE configuration.

These are data contracts only. A Python `LabPlatformAdapter` and the
standalone/REMELEC runtime implementations remain Phase 2 work.

Run the isolated tests from the repository root:

```sh
python -m pytest -q shared/contracts/tests
```
