# Integration contracts

The JSON Schemas in `schemas/` define the first versioned boundaries for:

- laboratory manifests (`lab-manifest.schema.json`);
- laboratory exports consumed by the LDE configuration builder
  (`lde-export.schema.json`);
- station registrations consumed by the station adapter
  (`station-registry.schema.json`);
- generic session, activity and result records (`session.schema.json`,
  `activity.schema.json`, `result.schema.json`).

## Laboratory manifest 1.0

`schemas/lab-manifest.schema.json` is the authoritative JSON Schema Draft
2020-12 for manifests with `schema_version: "1.0"`. It rejects unknown fields
and unsupported schema versions. Incompatible changes require a new schema
version and an explicit migration; the lab's own `version` is a separate
Semantic Versioning 2.0.0 value.

Each manifest identifies the lab (`id`, `name`, `description`, `category`),
its version and status, declares `compatibility.remelec_core` and
`compatibility.api`, and lists its capabilities. Optional deployment,
integration and dependency fields describe metadata only. The schema checks
their shape; it does not determine whether a lab is compatible, available,
authenticated or safe to deploy. In particular, current manifests contain
transitional compatibility values until Core and its API are versioned.

The legacy discovery manifest also contains `service`, `export_module` and
`health`. They are retained for the existing integration. Validation does not
authorize execution: the current `scripts/sync-labs.sh` executes the declared
export module and must only be used with trusted manifests. Future Core
registration must treat manifests as data rather than importing lab code.

The export schemas accept payloads without `schema_version` during the
transition because the current Analog Lab exporter does not emit it yet.
The existing consumers ignore unknown properties, so exporters can adopt the
version field without changing generated LDE configuration.

## Sessions, activity and results

The version 1.0 contracts describe a session linked to a laboratory and
activity and result records linked to that session. `data`, `context` and
`metadata` carry domain-specific information without putting lab logic in
Core. All timestamps use RFC 3339 `date-time`; validators must enable JSON
Schema format checking with the `jsonschema[format]` dependencies installed.
These schemas define data shapes, not persistence,
authorization, lifecycle transitions or automatic forwarding to Core.

## HTTP integration boundary

The Core registry API and its read/write scopes are documented in
[Core](../../core/README.md). Laboratories may expose public
`GET /api/v1/manifest` and `GET /api/v1/health`; the latter is liveness, not
proof that dependencies or physical stations are ready. Session, activity and
result schemas do not themselves implement HTTP endpoints or replace LDE's
existing integration.

Run the isolated tests from the repository root:

```sh
python -m pytest -q shared/contracts/tests
```
