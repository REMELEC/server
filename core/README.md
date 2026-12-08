# REMELEC Core

Reserved for platform capabilities shared by all laboratories. During Phase 1,
the existing LDE integration remains at the repository root and the station
adapter remains in `adapter/`; no application code has been moved here.

Core must not import laboratory packages. Integrations with LDE and station
transports will be introduced behind explicit contracts in later phases.
