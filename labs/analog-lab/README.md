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

## Ejecución local en macOS

Necesitas Python 3.10 o posterior y ngspice. Si no tienes ngspice, instálalo
con `brew install ngspice`. Desde la raíz del repositorio:

```sh
cd labs/analog-lab
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .

# Clave temporal para esta ejecución; ver nota debajo.
export REMELEC_LAB_SECRET_KEY="$(openssl rand -hex 32)"
analog-lab serve --mode standalone
```

Abre <http://127.0.0.1:5002/local>. Para detenerlo, pulsa `Ctrl+C`.
En otra terminal, activa de nuevo el entorno con
`source labs/analog-lab/.venv/bin/activate` desde la raíz y ejecuta el
servidor. Usa una clave aleatoria privada y persistente en
`REMELEC_LAB_SECRET_KEY` para recuperar la sesión del navegador tras reiniciar:
el comando anterior genera una nueva cada vez. No guardes la clave en el
repositorio.

El modo standalone no necesita LDE, Redis, MongoDB ni hardware. Guarda sesiones,
circuitos y actividad en `~/.local/share/analog-lab/lab.sqlite3`; puedes
cambiar la ruta con `--database`. Solo escucha en localhost y no proporciona
autenticación multiusuario: no lo expongas a la red. Puedes comprobar ngspice
en <http://127.0.0.1:5002/health/sim>.

Para instalar también las dependencias de pruebas, desde este directorio ejecuta
`python -m pip install -e '.[test]'` y después `python -m pytest tests`. Para
el modo integrado, consulta el [README del repositorio](../../README.md). La
imagen Docker se construye con este directorio como contexto.
