# Mapa de dependencias actual

## Objetivo

Este mapa identifica dependencias de ejecución, empaquetado, datos y desarrollo.
Separa una importación real de Python de una relación operacional de despliegue.

## Vista general

```mermaid
flowchart LR
    U[Usuario] --> C[Caddy]
    C --> LDE[LDE web/worker]
    C --> LAB[Aplicacion remelec-analog]

    LDE -->|reservas, sesiones| R0[(Redis DB 0)]
    LDE --> SQL[(MariaDB)]
    LDE --> M[(MongoDB)]
    LDE -->|labdiscoverylib HTTP y Basic auth| LAB

    LAB -->|sesion y labdiscoverylib| R1[(Redis DB 1)]
    LAB -->|actividad y resultados| M
    LAB -->|API bearer interna| AD[Adaptador]
    AD -->|leases, comandos, eventos| R2[(Redis DB 2)]
    AD -->|MQTT mTLS| B[Broker Mosquitto]
    ST[Estacion o simulador] -->|MQTT TLS-PSK/mTLS firmado| B

    SYNC[sync-labs] -->|manifiesto| LABEXP[Export del laboratorio]
    LABEXP --> GEN[lde.json y stations.json]
    GEN -->|merge| LDEC[LDE config]
    GEN -->|registro de estaciones| AD
```

## Dependencias internas por área

### Plataforma

| Origen | Destino | Tipo | Acoplamiento |
|---|---|---|---|
| `Caddyfile` | servicio `web` | HTTP | específico de LDE |
| `Caddyfile` | servicio `remelec-lab` y `/lab` | HTTP/ficheros | específico de Analog Lab |
| `wsgi.py` | `labdiscoveryengine` | import privado | depende de APIs internas de LDE |
| `wsgi.py` | Redis/Lua de LDE | acceso interno | alta sensibilidad a LDE 0.6.0 |
| `theme/remelec` | plantillas y rutas LDE | assets | específico de LDE |
| `Dockerfile` | paquete `labdiscoveryengine` | binario/versión | Core actual |

### Adaptador y broker

| Origen | Destino | Tipo | Acoplamiento |
|---|---|---|---|
| `adapter/app.py` | Redis | persistencia | protocolo propio `remelec:*` |
| `adapter/app.py` | `mqtt_gateway.py` | import local | mismo despliegue |
| `adapter/mqtt_gateway.py` | Mosquitto/Paho | MQTT | contrato v1 |
| `adapter/app.py` | `stations.d/*.json` | configuración | contrato de datos sin schema formal |
| `compose.hardware.yaml` | `adapter/` | construcción | despliegue |
| `broker/acl` | identidad MQTT y topics | seguridad | contrato v1 |
| scripts de provisión | secretos, broker y estación | operación | fuertemente acoplado al protocolo |

El adaptador no importa `remelec`, `remelec_lab` ni otros módulos del laboratorio.
Es el mejor candidato a componente de Core existente.

### Laboratorio analógico

```mermaid
flowchart TB
    APP[remelec_lab] --> DOMAIN[remelec]
    APP --> LDL[labdiscoverylib]
    APP --> REDIS[(Redis)]
    APP --> MONGO[(MongoDB)]
    APP --> ADC[AdapterClient]
    ADC -->|HTTP| ADAPTER[Adaptador Core]
    APP --> STATIC[HTML/CSS/JS]
    DOMAIN --> YAML[config y practicas]
    DOMAIN --> SPICE[ngspice]
    TESTS[tests] --> APP
    TESTS --> DOMAIN
    TESTS -. fixtures -.-> EXT[repositorio WP4 externo]
    EXPORT[remelec_lab.export] --> LDEJSON[LDE config]
    EXPORT --> STATIONJSON[registro de estaciones]
```

Imports Python relevantes:

- `remelec_lab` importa `remelec`;
- `remelec` solo usa bibliotecas y paquetes internos `remelec`;
- `remelec_lab.api` y `remelec_lab.views` importan `labdiscoverylib`;
- `remelec_lab` importa Redis, MongoDB y el cliente HTTP del adaptador;
- el adaptador no importa el laboratorio;
- los scripts de plataforma no importan los paquetes del laboratorio.

No se han encontrado imports directos de un módulo de Analog Lab desde Core.
La separación existente es principalmente de proceso y de código; no de paquete
instalable.

## Dependencias de despliegue

### Compose base

`compose.yaml` declara:

- Redis;
- MariaDB;
- MongoDB;
- `remelec-lab`;
- `lde-init`;
- `web`;
- `worker`;
- cinco volúmenes.

Acoplamientos concretos a Analog Lab:

- build path `labs/remelec-analog/Dockerfile`;
- credenciales `REMELEC_*`;
- Redis DB 1;
- MongoDB compartido;
- volumen estático `remelec_lab_static`;
- healthcheck y publicación 5002.

### Compose hardware

Añade:

- broker MQTT;
- adaptador;
- secrets;
- estación simulada del laboratorio;
- red interna `adapter_api`.

El adaptador es genérico, pero la estación simulada y sus paths pertenecen a
Analog Lab.

### Producción

`compose.production.yaml` añade Caddy y conoce:

- la URL pública `/lab`;
- el volumen `remelec_lab_static`;
- el directorio `/srv/labs/remelec-analog/static`.

Esto impide construir una instalación mínima sin conocimiento nominal del
laboratorio.

## Dependencias de datos

### Export LDE

El laboratorio exporta:

```text
lde.json
  laboratories
  resources

stations.json
  station_id
  experiment_family
  experiments
  capabilities
  safe_operation
  operations
  experiment_operations
```

Dependencias de consumidor:

| Productor | Consumidor | Contrato |
|---|---|---|
| `remelec_lab.export` | `build_config.py` | estructura JSON no versionada |
| `build_config.py` | LDE | YAML/JSON de laboratorios y recursos |
| `remelec_lab.export` | adaptador | registro de estaciones no versionado |
| `lab.json` | `sync-labs.sh` | `service` y `export_module` |

### Configuración del laboratorio

`remelec/config.py` valida:

- `config/components.yaml`;
- `config/stations/*/station.yaml`;
- `config/stations/*/inventory.yaml`;
- `practices/*/practice*.yaml`;
- plantillas y guías.

Los JSON Schemas propios están dentro de `remelec/schemas/`. Esto es apropiado
para el dominio y no debe trasladarse a `shared/` sin una necesidad transversal.

## Dependencias externas y de versión

### Python

LDE/Core:

- `labdiscoveryengine==0.6.0`;
- `motor==3.3.2`;
- `pymongo==4.6.3`.

Analog Lab:

- `labdiscoverylib==0.6.0`;
- Flask transitivo mediante la librería;
- Gunicorn 23.0.0;
- PyYAML 6.0.2;
- jsonschema 4.23.0;
- Markdown 3.7;
- pymongo 4.6.3;
- redis 5.2.1.

Adaptador:

- Flask 3.1.0;
- Gunicorn 23.0.0;
- paho-mqtt 2.1.0;
- redis 5.2.1.

### Herramientas no Python

- ngspice del sistema;
- Mosquitto;
- Caddy;
- MariaDB;
- MongoDB;
- Redis;
- navegador con WebAssembly;
- Docker Compose para integración.

## Dependencias de pruebas

### Autocontenidas

- `tests/test_adapter.py`;
- `tests/test_provision.py`;
- mayor parte de `labs/remelec-analog/tests/`.

Usan `fakeredis` y `mongomock`, por lo que no necesitan Redis/Mongo reales.

### Externas al repositorio

`labs/remelec-analog/tests/conftest.py` calcula:

```text
server/../WP4-firmware-server-interface/T4.2-api
```

Otros tests buscan también `firmware/` fuera de `server/`. La suite no puede
reproducirse al clonar solo este repositorio.

### Integración

`tests/e2e/test_stack.py` requiere:

- pila ejecutándose;
- Caddy y certificados;
- Playwright;
- `.env`;
- opcionalmente perfil hardware y estación simulada.

Es correcta como capa separada, pero debe quedar clasificada y omitida de la
suite unitaria.

## Dependencias cruzadas que no deben aparecer

Durante Fase 1 y posteriores no se aceptarán:

- imports de Core hacia `remelec` o `remelec_lab`;
- imports entre Digital, Analog o RF;
- imports mediante rutas `labs.*.src...`;
- código de dominio dentro del adaptador;
- esquemas de laboratorio movidos a `shared/` solo por conveniencia;
- servicios comunes que requieren un laboratorio concreto para iniciar;
- paquetes con dependencias relativas fuera de su carpeta.

## Grafo de migración propuesto

```mermaid
flowchart LR
    CURRENT_LDE[servicios LDE actuales] --> CORE[core/remelec]
    CURRENT_ADAPTER[adapter] --> CORE_STATIONS[core/remelec/stations]
    CURRENT_MQTT[broker y scripts MQTT] --> HW_ADAPTER[adapters/hardware o adapters/mqtt]
    CURRENT_ANALOG[labs/remelec-analog] --> ANALOG[labs/analog-lab]
    CURRENT_COMPOSE[Compose y Caddy raiz] --> DEPLOY[deployment]
    CONTRACTS[manifest/export/station registry] --> SHARED[shared/contracts y schemas]

    CORE -. contratos .-> ANALOG
    CORE_STATIONS -. registros validados .-> ANALOG
    DEPLOY --> CORE
    DEPLOY --> ANALOG
```

## Próximos contratos que deben estabilizarse

1. `lab.json` versionado y validado.
2. Export genérico de registro LDE.
3. Registro de estaciones y operaciones.
4. Interfaz `LabPlatformAdapter`.
5. Identidad y sesión para modo standalone.
6. actividad, resultados y almacenamiento.
7. catálogo y health endpoints de laboratorios.

No se recomienda diseñar aún un sistema dinámico de plugins: primero se debe
extraer Analog Lab sobre estos contratos mínimos.
