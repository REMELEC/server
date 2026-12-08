# REMELEC: servidor

Servidor del laboratorio remoto REMELEC, empaquetado con Docker Compose. Se divide en dos partes:

- **Plataforma** (`server/`): LabDiscoveryEngine (LDE) con su tema, Caddy, Redis, MariaDB, MongoDB y, en el perfil de hardware, el broker MQTT y el adaptador de estaciones. Es genérica: no sabe qué es una protoboard ni un componente.
- **Experimentos** (`server/labs/<experimento>/`): cada uno es una aplicación labdiscoverylib con su configuración, sus prácticas, su inventario y sus herramientas. Hoy hay uno, `remelec-analog` (electrónica analógica: protoboard web, validador, simulador ngspice y estaciones reales).

## Transición a monorepo modular

La Fase 1 preparó los límites de `core/`, `labs/`, `shared/`, `adapters/` y
`deployment/`. La extracción de Fase 2 traslada el laboratorio activo a
[`labs/analog-lab/`](labs/analog-lab/) y conserva sus integraciones existentes.

Los manifiestos iniciales viven bajo `labs/*/manifest/lab.json` y se validan
contra [`shared/contracts/schemas/lab-manifest.schema.json`](shared/contracts/schemas/lab-manifest.schema.json).
El `labs/remelec-analog/lab.json` de nivel superior conserva el contrato que
consume `scripts/sync-labs.sh`. Los contratos de export LDE y registro de
estaciones están en [`shared/contracts/`](shared/contracts/).

Los `pyproject.toml` delimitan dependencias por laboratorio. Además de Analog
Lab, existen versiones autónomas de [Digital Lab](labs/digital-lab/) para
lógica combinacional y [RF Lab](labs/rf-lab/) para fundamentos y redes RF.
Ambos ofrecen un adaptador al registro de Core, pero no integran sesiones ni
actividades con Core o LDE. No son servidores multiusuario autenticados y no
deben exponerse a redes no confiables. Los Compose de la raíz siguen siendo la
configuración activa de LDE y Analog Lab.

Para instalar el runtime analógico actual y ejecutar las pruebas desde su
directorio, usa `python -m pip install -e "labs/analog-lab[test]"` y luego
`python -m pytest tests/` desde `labs/analog-lab/`. Las pruebas de contratos
se ejecutan aparte con `python -m pytest shared/contracts/tests/`.

### Ejecución local de Analog Lab

El modo standalone es para desarrollo local: no necesita LDE, Redis, MongoDB ni
hardware. Tras instalar el proyecto anterior, instala `ngspice` para simular en
el servidor y ejecuta:

```sh
export REMELEC_LAB_SECRET_KEY='<clave aleatoria privada y persistente>'
analog-lab serve --mode standalone
```

Abre `http://127.0.0.1:5002/` y selecciona la práctica. Las sesiones, circuitos
y actividad se guardan en `~/.local/share/analog-lab/lab.sqlite3`; `--database`
permite elegir otro archivo. Mantén la misma clave para recuperar la sesión tras
reiniciar. En standalone se usa la simulación del servidor para persistir el
circuito aplicado. El catálogo también ofrece una estación simulada local que
permite probar reservas, aplicación de circuitos y mediciones sin MQTT; sus
mediciones están identificadas como simuladas. El servidor solo escucha en
localhost y no proporciona autenticación multiusuario: no lo expongas a la red.
El modo integrado sigue siendo el predeterminado de Compose; el standalone no
controla hardware. La actividad local permanece en SQLite hasta que se elimine
el archivo.

Añadir otro experimento no requiere tocar el código de la plataforma. Basta con estos puntos de unión, todos de datos:

| Punto de unión | Dónde |
| --- | --- |
| Servicio Compose de la aplicación del experimento | `compose.yaml` (y su ruta en `Caddyfile` si tiene página propia) |
| Manifiesto del experimento: servicio y módulo de exportación | `labs/<experimento>/lab.json` |
| Laboratorios y recursos de LDE, y estaciones para el adaptador | Los exporta el propio experimento; `scripts/sync-labs.sh` los fusiona |

## Requisitos

- Docker Engine con Docker Compose v2 (Docker Desktop sirve para desarrollo local).
- Python 3 en el host para `scripts/build_config.py` (solo biblioteca estándar).

## Variables de `.env`

```dotenv
LDE_ADMIN_PASSWORD=<...>
LDE_PORT=8080
DOMAIN=localhost
SQL_DB_PASSWORD=<...>
SQL_ROOT_PASSWORD=<...>
MONGO_ROOT_PASSWORD=<...>
MONGO_APP_PASSWORD=<...>
# remelec-analog
REMELEC_LAB_SECRET_KEY=<...>
REMELEC_LAB_PASSWORD=<...>       # credencial con la que LDE llama al laboratorio
REMELEC_LOG_KEY=<...>            # clave HMAC para seudonimizar usuarios en el registro de Mongo
REMELEC_STAFF_PASSWORD=<...>     # página /lab/staff (usuario "staff")
```

Genera cada valor con `openssl rand -hex 32`, distinto para cada variable. `.env` está excluido de Git y de las imágenes; protégelo con `chmod 600 .env`.

## Arranque

```sh
docker compose -f compose.yaml -f compose.production.yaml build
scripts/sync-labs.sh -f compose.yaml -f compose.production.yaml          # genera lde-config/*.yml desde los experimentos
docker compose -f compose.yaml -f compose.production.yaml up -d --remove-orphans
```

Abre `https://<DOMAIN>/` (en local, `https://localhost/`, con el certificado interno de Caddy) e inicia sesión como `admin`. El catálogo muestra un único laboratorio en dos entradas:

- **Laboratorio de Electrónica Analógica · Simulador** (`remelec-analog-sim`): todos los componentes de la biblioteca, todos los instrumentos, 60 plazas y 2 h por sesión.
- **Laboratorio de Electrónica Analógica · Placa real** (`remelec-analog`): los componentes de la estación asignada, una plaza por estación en servicio (con cola) y 30 min por sesión. Solo existe con el perfil de hardware.

Dentro del laboratorio, el selector **Práctica** de la pestaña Guía ofrece las prácticas guiadas P1–P3 (guion y circuito de partida). El botón de la cabecera lleva al otro modo a través de LDE y conserva el circuito.

Sin `compose.production.yaml` no hay Caddy: LDE queda en `http://127.0.0.1:8080/` y el laboratorio en `http://127.0.0.1:5002/`.

No uses `docker compose down -v`: borraría los volúmenes de LDE, Redis, MariaDB, MongoDB y Caddy.

Para desplegar Analog Lab desde una imagen local ya construida, actualizarla o
volver a la versión anterior, consulta el [perfil de imagen](deployment/compose/README.md).

Para seleccionar Core y los laboratorios autónomos Digital o RF en una
instalación local separada, consulta el [sistema de composición](deployment/README.md).
Este no sustituye LDE ni integra sus sesiones; Analog todavía no declara una
compatibilidad Core verificable y no puede seleccionarse en ese compositor.

## Servicios

| Servicio | Qué es | Datos |
| --- | --- | --- |
| `web`, `worker`, `lde-init` | LDE 0.6.0: portal, cola y planificador | MariaDB (usuarios, grupos), Redis DB 0, volumen `lde_data` |
| `caddy` | HTTPS; `/lab/*` → `remelec-lab`, el resto → LDE | `caddy_data` |
| `remelec-lab` | Experimento `remelec-analog` (labdiscoverylib, gunicorn, ngspice) | Redis DB 1, MongoDB `lde` (colecciones `remelec_*`, 90 días) |
| `redis`, `mariadb`, `mongo` | Almacenes | volúmenes propios |
| `mqtt-broker` (hardware) | Mosquitto, MQTT 5 con mTLS en 8883, ACL por CN | `mqtt_data` |
| `remelec-adapter` (hardware) | Adaptador de estaciones: reservas, fencing, comandos, capturas, eventos, cuarentena | Redis DB 2 |
| `station-sim` (perfil `station-sim`) | Estación simulada del experimento, protocolo v1 | — |

MariaDB, MongoDB, Redis y la API del adaptador no publican puertos en el host. La API del adaptador solo existe en la red interna `adapter_api`.

## Configuración de LDE generada

`lde-config/laboratories.yml` y `resources.yml` se **generan**: no los edites a mano, porque `scripts/sync-labs.sh` los reescribe.

1. Para cada `labs/*/lab.json`, el script ejecuta el módulo de exportación dentro del contenedor del experimento.
2. `scripts/build_config.py` fusiona las exportaciones.
3. Sustituye los marcadores `${VARIABLE}` con valores de `.env`.
4. Escribe `resources.yml` con permisos `600`.

Al acabar, el script recrea `web` y `worker` para que LDE cargue la configuración nueva. `configuration.yml` y `credentials.yml` siguen siendo locales y manuales; las contraseñas de LDE se cambian con su CLI.

Cada exportación de `remelec-analog` produce:

- un laboratorio LDE por práctica listada y modo (hoy, `analog-lab` en simulador y en placa real);
- las plazas del simulador (`remelec-sim-N`, 60 por defecto con `--sim-slots`, comprobación `/health/sim`);
- con `--hardware`, una plaza por estación en servicio (`remelec-slot-N`, comprobación `/health/slot/N`);
- y `adapter/stations.d/remelec-analog.json`: catálogo de operaciones, operaciones por experimento, componentes de cada estación (`capabilities`) y operación segura.

## El experimento `remelec-analog`

El código y los recursos del laboratorio están en `labs/analog-lab/`:

| Carpeta | Contenido |
| --- | --- |
| `remelec_lab/resources/config/components.yaml` | Biblioteca de componentes (símbolo, terminales, modelo SPICE, límites) |
| `remelec_lab/resources/config/stations/<id>/` | `station.yaml` (en servicio, huella del certificado, cámara) e `inventory.yaml` (qué componente hay en cada posición C10, bus de masa) |
| `remelec_lab/resources/practices/<práctica>/` | `practice.yaml` (modo real), `practice.sim.yaml` (simulador), guías `guide.es.md` / `guide.en.md` y plantillas. `analog-lab/` es el laboratorio del catálogo; P1–P3 tienen `listed: false` y se ofrecen dentro de él (`guides`) |
| `src/analog_lab/` | Núcleo sin Flask: derivación protoboard → netlist, validador (4 etapas, 37 códigos), mapeador a la estación, simulador ngspice, esquemas; `remelec/` conserva los imports anteriores |
| `remelec_lab/` | Aplicación web: API `/api/v1`, página de la práctica, página `/staff`, cliente del adaptador, exportación |
| `tools/station_sim.py` | Estación simulada (protocolo v1) para probar el perfil de hardware sin placa |
| `tests/` | `pytest` del núcleo, del validador, de la aplicación y de la paridad JS/Python de la derivación |

Una práctica guiada nueva se añade con su carpeta en `remelec_lab/resources/practices/` (`listed: false`) y su id en `guides` de `analog-lab`, sin tocar código. Si cambian los laboratorios, vuelve a ejecutar `scripts/sync-labs.sh`.

La página `/lab/staff` (usuario `staff`, contraseña `REMELEC_STAFF_PASSWORD`) muestra:

- las estaciones: estado, firmware, antigüedad del último estado, sesión y cuarentena, con un formulario para levantarla con una nota;
- los inventarios y las prácticas;
- las últimas sesiones y los rechazos del validador por código.

Pruebas del experimento:

```sh
cd labs/analog-lab && pip install -e '.[test]' && python -m pytest tests
```

## Simulación en el navegador (muchos alumnos)

En el simulador, el trabajo de cálculo lo hace el ordenador del alumno:

- **Motor:** ngspice compilado a WebAssembly ([eecircuit-engine](https://github.com/eelab-dev/EEcircuit-engine) 1.9.0, MIT) dentro de un Web Worker. Pesa 20 MB, que se transfieren comprimidos como 5,7 MB.
- **Primera visita:** se descarga con una pantalla de carga que muestra el progreso y frases del tipo "Sacando resistencias del almacén…".
- **Visitas siguientes:** el navegador lo guarda en su Cache Storage bajo su versión, así que arranca sin red en menos de un segundo.
- **Qué corre en el navegador:** el validador (etapas 1–3), el simulador (multímetro, fuente, osciloscopio) y la aplicación del circuito. Son una traducción a JavaScript de `remelec/` en `remelec_lab/static/js/sim/`.
- **Igualdad con el servidor:** `tests/test_validator_js.py` comprueba con 42 circuitos que el navegador y el servidor dan el mismo veredicto, los mismos avisos con el mismo texto, las mismas tensiones de nodo y las mismas lecturas.
- **Qué sigue pidiendo al servidor:** la sesión, las guías, las plantillas, `GET /events` cada 20 s y el registro de actividad en lotes (`POST /log`), unos 0,2 ms de CPU por segundo y alumno (1000 alumnos ≈ 0,2 núcleos).
- **Ficheros estáticos:** Caddy los sirve desde el volumen `remelec_lab_static`, con versión en la URL, precomprimidos y con caché de un año. El laboratorio los publica allí al arrancar.

En la **placa real**, el navegador comprueba al instante mientras se edita. Cuando el alumno hace una pausa, el servidor hace la comprobación completa, que incluye la asignación a la estación. Al pulsar **Aplicar**, el servidor valida de nuevo desde cero: es la única validación que cuenta antes de tocar el hardware.

Si el navegador no puede arrancar el motor (sin WebAssembly, sin memoria), la página lo dice y usa la simulación del servidor, que sigue disponible. `REMELEC_CLIENT_SIM=false` obliga a simular en el servidor. El motor se descarga al construir la imagen (`tools/fetch_engine.py`, versión fija y comprobación SHA-512); para las pruebas locales basta con ejecutar ese script.

## Perfil de hardware MQTT

El hardware se activa con `compose.hardware.yaml`, que añade Mosquitto y `remelec-adapter` como contenedores hermanos y conecta `remelec-lab` a la red `adapter_api`. La estación abre una conexión MQTT saliente sobre TLS-PSK, así que no necesita puertos de entrada ni VPN.

1. Material **solo de desarrollo**: `scripts/generate-dev-pki.sh mqtt.ejemplo.org`. Crea en `secrets/` las CA, los certificados del broker, del adaptador y de `station-001`, y los tokens del adaptador: `adapter_token.txt` para el laboratorio y `adapter_admin_token.txt` para la administración. Los dos son distintos. En producción usa una PKI controlada con la CA emisora fuera de línea.
2. Estaciones: `config/stations/<id>/station.yaml` con `in_service: true`, más su `inventory.yaml`, en el experimento.
3. Configuración: `scripts/sync-labs.sh --hardware -f compose.yaml -f compose.production.yaml -f compose.hardware.yaml`.
4. Arranque: `docker compose -f compose.yaml -f compose.production.yaml -f compose.hardware.yaml up --build -d`.

Seguridad de las estaciones (WP4 T4.2, Security):

| Capa | Qué hace |
| --- | --- |
| Firma | Cada mensaje en los dos sentidos va firmado con HMAC-SHA256 con la clave K de su estación y numerado (`boot`, `msg`). El adaptador descarta lo que no verifica y lo cuenta por estación |
| TLS-PSK, puerto **8884** | Las estaciones se conectan con TLS 1.2 ECDHE-PSK. PSK = HMAC(K, "tls-psk") y la identidad es el `station_id`, que pasa a ser el usuario MQTT de la ACL. El broker lee las PSK de `secrets/mqtt/stations.psk` |
| mTLS, puerto 8883 | Solo para el adaptador, con certificado de cliente; también para las estaciones en modo `cert`, que aún no está implementado (F18/F19) |
| ATECC608B | En ACQ, guarda K. La consola de la estación lo prepara con `SE:PROVISION YES` |

Abre solo TCP 8884 hacia las estaciones (`STATION_LISTEN_IP` en `.env`, por defecto `127.0.0.1`), nunca 1883: el broker de producción no tiene puerto sin cifrar. La ACL deja a cada estación publicar solo su `status`, `telemetry`, `events` y `results`, y leer solo sus `commands`.

Alta de una estación:

1. En el servidor, crea su clave y regenera las credenciales del broker:
   ```sh
   python3 scripts/provision_station.py station-002 --broker <IP del servidor> --ip 192.168.50.102
   ```
   K es aleatoria, una por estación, y se guarda en `secrets/station_keys.json`. La pantalla muestra solo la huella.
2. Pega por la consola USB los comandos de `secrets/provision/station-002.txt`: `NET:*`, `CAL:SAVE` y, con el ATECC608B montado, `SE:PROVISION YES`.
3. Comprueba que `NET:KEY?` da la misma huella y borra el fichero.
4. Recrea `mqtt-broker` y `remelec-adapter`.

Otras operaciones:

- `--rotate` cambia la clave. Si K ya estaba en el ATECC608B, la estación necesita un chip nuevo, porque el slot de K solo se escribe una vez.
- `--revoke` retira la estación.
- `--list` muestra modos y huellas.
- `--credentials` solo regenera los ficheros del broker y la lista de certificados revocados (CRL).

**Modo certificado** (F18, firmware compilado con `REMELEC_TLS_CERT`, entorno `acq_cert`). La estación conserva K, que firma cada mensaje, y añade un certificado para la clave que genera su ATECC608B:

1. Provisiona la estación como arriba, con `security: cert` en su `station.yaml`.
2. En su consola, `SE:CSR` imprime la petición de certificado. Guárdala, por ejemplo en `station-002.csr`.
3. `python3 scripts/provision_station.py station-002 --broker <IP> --csr station-002.csr` la firma con la CA de cliente de desarrollo. En producción, firma la petición con la CA fuera de línea y usa `--cert station-002.crt`.
4. Pega los comandos de `secrets/provision/station-002-cert.txt`: `NET:CERT` y `NET:CA` en trozos, `NET:BROKER <IP> 8883` y `NET:SEC cert`.
5. Anota en `station.yaml` el `certificate_sha256` que imprime el script.

Para retirar un certificado: `--revoke-cert`. Su número de serie entra en `secrets/mqtt/client-ca.crl`, que el broker carga en 8883 (B2); después recrea el broker. La CRL vale 365 días: regenérala antes con `--credentials`, porque una CRL caducada hace que el broker rechace todos los certificados de cliente, el del adaptador incluido.

La página `/lab/staff` muestra, por estación:

- el modo de transporte, de dónde lee la clave y los avisos (API de firmware no soportada, mensajes descartados por ritmo);
- sus conexiones y desconexiones;
- el último autotest (S8), con un botón para lanzarlo: `selftest.chain` y `selftest.paths` sobre esa estación, también en cuarentena, y después `system.safe`.

Muestra también el registro del broker, que él mismo publica en `$SYS/broker/log` (B4): conexiones y rechazos de TLS (PSK o certificado incorrectos).

El adaptador además:

- no asigna estaciones cuyo `firmware.api` no conoce;
- descarta lo que una estación envíe por encima de 20 mensajes por segundo, con ráfagas de 60 (B3).

**Avisos por correo** (O4): cuarentena, estación desconectada o en fallo, evento crítico, autotest con fallos, API no soportada y más de 20 rechazos en el broker en una hora. Cada aviso sale como mucho una vez cada 30 min por estación. Se configuran con `ALERT_SMTP_HOST`, `ALERT_SMTP_PORT`, `ALERT_SMTP_USER`, `ALERT_FROM` y `ALERT_TO` en `.env`, y la contraseña en un secreto con `ALERT_SMTP_PASSWORD_FILE`. Sin servidor ni destinatarios solo quedan en el registro del adaptador.

Para probar un firmware compilado con `REMELEC_TLS_PLAIN` (NUCLEO, simulador nativo), y **solo en desarrollo**, añade `-f compose.dev-stations.yaml`. Esto abre 1883 con usuario y contraseña. La contraseña es HMAC(K, "mqtt-password") y está en `secrets/mqtt/stations.passwd`.

El adaptador implementa el protocolo de estación v1 (WP4 T4.2):

- reserva por experimento y por componentes requeridos;
- fencing token y secuencia;
- parámetros validados contra el catálogo, incluidos los arrays;
- tiempo límite por operación, enviado también como MQTT 5 Message Expiry;
- respuesta con espera (`?wait=N`);
- resultados con `error` y `duplicate`;
- capturas del osciloscopio reensambladas a partir de sus fragmentos;
- eventos renumerados por estación;
- `session.keepalive` cuando la sesión está inactiva;
- estado `offline` por Last Will.

Al cerrar una sesión envía `system.safe` y libera la estación solo con confirmación; sin ella, la pone en cuarentena. La cuarentena se levanta desde `/lab/staff` tras comprobar la estación físicamente, y queda auditada (`GET /v1/admin/audit`).

Para probar sin placa, en un despliegue **aislado de desarrollo**:

```sh
docker compose -f compose.yaml -f compose.production.yaml -f compose.hardware.yaml --profile station-sim up -d
```

`station-sim` usa la identidad `station-001`; no lo ejecutes a la vez que una placa real con esa identidad. Mientras no se resuelva el issue W1 de WP2 (ningún bus llega a GND), el modo real rechaza los circuitos con masa y propone la versión simulada de la práctica.

Para desactivar el hardware, vuelve a desplegar sin `compose.hardware.yaml` y ejecuta `scripts/sync-labs.sh` sin `--hardware`. No borres volúmenes.

## Operación

- Estado: `docker compose -f compose.yaml -f compose.production.yaml ps`
- Registros: `docker compose -f compose.yaml -f compose.production.yaml logs -f web worker remelec-lab caddy`
- Hardware: `... -f compose.hardware.yaml logs -f remelec-adapter mqtt-broker station-sim`
- Pruebas del adaptador: `pip install -r adapter/requirements.txt fakeredis pytest && python -m pytest tests/test_adapter.py tests/test_provision.py`
- Pruebas de extremo a extremo sobre la pila en marcha (S11, U14): `REMELEC_E2E=1 python -m pytest tests/e2e`. Recorren los dos modos, del inicio de sesión en LDE a una medida; ver `tests/e2e/test_stack.py`.

**Copias de seguridad** (O5): `scripts/backup.sh` vuelca MariaDB, MongoDB, Redis y los datos del broker en `backups/<fecha>/`. Cada copia lleva un manifiesto con los recuentos y sumas SHA-256, y se conservan las 14 últimas.

- `scripts/backup.sh verify backups/<fecha>` restaura la copia en contenedores desechables y compara los recuentos, sin tocar la pila. Hazlo de vez en cuando: una copia sin restaurar no está probada.
- `scripts/backup.sh restore backups/<fecha>` restaura sobre la pila en marcha. Pide escribir `RESTORE`.
- Los secretos solo se copian con `BACKUP_SECRETS=1` y una frase en `BACKUP_PASSPHRASE_FILE`, cifrados con AES-256. Sin ellos, guarda `secrets/`, `.env` y `lde-config/` en otro sitio: hacen falta para leer lo restaurado.
- Para ejecutarlo a diario con cron: `15 3 * * * cd /srv/remelec/server && scripts/backup.sh >> backups/backup.log 2>&1`.

**Exportar el registro de un curso, anonimizado** (L3):

```sh
docker compose ... exec remelec-lab python -m remelec_lab.export_log --practice p1-ohm --from 2026-09-01 --to 2027-02-01 --out /tmp/export
```

El resultado son CSV y JSON con:

- un número de alumno válido solo en esa exportación;
- el día y la duración de cada sesión, sin horas;
- las acciones en segundos desde el inicio de su sesión.

Rechaza grupos de menos de 5 alumnos.

**Endurecimiento** (O6):

- `remelec-lab`, `remelec-adapter`, `station-sim` y `mqtt-broker` corren con el sistema de archivos de solo lectura, sin capacidades de Linux (el broker conserva `CHOWN`, `SETUID` y `SETGID` para su arranque) y con `no-new-privileges`.
- LDE (`web`, `worker`, `lde-init`) tampoco tiene capacidades, pero no puede ser de solo lectura: genera su CSS y su JS en `site-packages` en la primera petición.
- Las bases de datos y Caddy solo llevan `no-new-privileges` (Caddy, además, solo `NET_BIND_SERVICE`).

En Linux, los ficheros de `secrets/` se montan con su dueño y sus permisos del host, y los servicios corren con usuarios sin privilegios. Dales lectura para el grupo del usuario del contenedor, o para todos (`chmod 644`), dentro de un `secrets/` con modo 700. Docker Desktop (macOS) no tiene este problema.

Los usuarios de los volúmenes de MariaDB y MongoDB se crean al inicializarlos. Si cambias después sus contraseñas en `.env`, rótalas también dentro de cada base.

El tema propio está en `theme/remelec/`. LDE y el laboratorio comparten el dominio, así que el laboratorio usa su propia cookie (`remelec_lab_session`, ruta `/lab`). LDE va detrás de Caddy con ProxyFix para que sus URLs externas mantengan `https`.

La imagen de LDE instala `labdiscoveryengine==0.6.0` con Python 3.10. Revisa la licencia AGPL-3.0 de LDE antes de publicar o modificar la instancia.
