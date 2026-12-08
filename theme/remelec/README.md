# REMELEC theme

This theme keeps LDE's default page content and reservation behavior, while replacing the shared header and footer. Its original logos, icons, favicon and backgrounds are copied from `telmomm/REMELEC` commit `486e8ab451245aabf740e60d5061f2bc94082820` under `assets/`.

The templates and assets are copied into the LDE package by the Dockerfile. Select this theme with `THEME: remelec` in `lde-config/configuration.yml`, then rebuild and recreate `web` and `worker`.