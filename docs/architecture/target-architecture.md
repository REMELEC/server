# Arquitectura objetivo adaptada al estado actual

## Principios de diseño

La arquitectura objetivo conserva el roadmap, pero asume una restricción
práctica: LDE, el adaptador y Analog Lab ya funcionan juntos. La migración debe
conservar ese comportamiento mientras convierte los límites implícitos actuales
en límites verificables.

Reglas principales:

1. Core no importa dominio de laboratorio.
2. Los laboratorios no se importan entre sí.
3. `labs/<id>/` es autocontenido e instalable.
4. Los recursos del laboratorio se distribuyen con el laboratorio.
5. LDE es una integración del Core, no una dependencia del dominio.
6. El adaptador recibe operaciones como datos, no como imports de laboratorio.
7. `shared/` solo contiene contratos estables.
8. Deployment compone servicios; no contiene lógica de dominio.
9. Cada fase conserva una ruta funcional probada.

## Estructura objetivo de transición

```text
server/
  core/
    remelec/
      api/
      auth/
      sessions/
      reservations/
      activity/
      laboratories/
      stations/
      integrations/
        lde/
      config/
    tests/

  labs/
    analog-lab/
      pyproject.toml
      README.md
      LICENSE
      manifest/
        lab.json
      src/
        analog_lab/
          core/
          application/
          api/
          web/
          simulation/
          validation/
          platform/
          stations/
      frontend/
      components/
      practices/
      adapters/
      tests/
      docs/
    digital-lab/
    rf-lab/

  shared/
    contracts/
    schemas/
    events/
    testing/

  adapters/
    hardware/
    mqtt/
    lde/

  deployment/
    compose/
    profiles/
    config/
    scripts/
    templates/

  docs/
    architecture/
    development/
    deployment/
    integration/
    decisions/

  scripts/
  tests/
  compose.yaml
  remelec.yaml
  pyproject.toml
```

La estructura es un destino, no una única entrega. Durante varias fases pueden
convivir paths antiguos y nuevos mediante wrappers controlados.

## Responsabilidades

### REMELEC Core

Core debe contener:

- integración con LDE para usuarios, grupos, reservas y sesiones;
- catálogo de laboratorios;
- validación e instalación de manifiestos;
- contratos de actividad y resultados;
- inventario general de estaciones;
- asignación, fencing y estados seguros;
- API de plataforma;
- configuración global;
- monitorización común.

LDE permanece detrás de una integración explícita:

```text
Core -> integración LDE -> LabDiscoveryEngine 0.6.x
```

El uso de `labdiscoveryengine.scheduling.*` debe quedar encapsulado en
`core/remelec/integrations/lde/`; el resto de Core no debe importar módulos
internos de LDE.

### Adaptadores

El adaptador de estaciones actual se conserva semánticamente, pero se divide por
responsabilidad:

- servicio HTTP de estaciones bajo Core;
- transporte MQTT bajo `adapters/mqtt`;
- protocolo y seguridad de estación como contrato versionado;
- estación simulada dentro del laboratorio correspondiente.

El adaptador no debe conocer qué significa un “op-amp”, “R_1k” o un circuito.
Solo conoce:

- identificadores;
- capabilities;
- operaciones declaradas;
- JSON Schema de parámetros;
- timeouts y operación segura;
- sesión, lease y estación.

### Analog Lab

Analog Lab debe incluir:

- dominio y modelos de circuito;
- derivación de netlist;
- validación;
- simulación;
- instrumentos;
- frontend;
- prácticas y componentes;
- adaptadores de plataforma;
- adaptadores de hardware;
- pruebas propias;
- manifiesto.

Su árbol interno se transforma sin cambiar primero la semántica:

| Actual | Destino conceptual |
|---|---|
| `remelec/derive.py`, `simulator.py`, `validator/` | `analog_lab/core`, `simulation`, `validation` |
| `remelec/config.py`, `schemas/` | `analog_lab/configuration`/contratos propios |
| `remelec_lab/__init__.py`, `api.py`, `views.py` | `application`, `api`, `web` |
| `remelec_lab/static/` | `frontend/` o assets empacados |
| `config/components.yaml` | `components/` |
| `practices/` | `practices/` |
| `config/stations/` | inventario de instalación/adaptador de Analog Lab |
| `tools/station_sim.py` | `adapters/simulated_station` |
| `remelec_lab/export.py` | adaptador de integración/manifiesto |

El paquete no debe llamarse simplemente `remelec`: para permitir importaciones
inequívocas y futura extracción se recomienda `analog_lab`.

### Shared

Inicialmente solo deben existir:

- esquema de manifiesto de laboratorio;
- tipos de compatibilidad/versionado;
- registro y export de laboratorio;
- contrato de estación y sus mensajes, si Core y laboratorio necesitan
  producirlos/consumirlos;
- utilidades de pruebas de contratos.

No se moverán a `shared/`:

- netlists analógicas;
- componentes eléctricos;
- validadores de breadboard;
- prácticas;
- frontend analógico;
- lógica LDE específica.

## Contrato de plataforma

La aplicación del laboratorio debe depender de una interfaz estable, no de
`labdiscoverylib` en cada módulo.

```python
class LabPlatformAdapter:
    def current_user(self): ...
    def session(self, session_id): ...
    def create_session(self, laboratory_id, resource_id): ...
    def practice(self, practice_id): ...
    def log_activity(self, session_id, event): ...
    def submit_result(self, session_id, result): ...
    def hardware_status(self, station_id): ...
    def configuration(self): ...
```

Implementaciones:

- `StandalonePlatformAdapter`: identidad local, SQLite o memoria, prácticas
  locales y estación simulada;
- `RemelecPlatformAdapter`: LDE, Redis y servicios del Core;
- opcionalmente adaptadores de prueba.

El modo `remelec` debe conservar los callbacks actuales de labdiscoverylib
dentro de su adaptador, mientras el dominio recibe datos agnósticos.

## Modos de ejecución

| Modo | Autenticación | Sesión | Hardware | Persistencia |
|---|---|---|---|---|
| `standalone` | usuario local | local | no/hardware desactivado | SQLite o memoria |
| `standalone-sim` | usuario local | local | estación simulada | SQLite o memoria |
| `remelec` | LDE | LDE/Redis | adaptador real | Mongo/servicios configurados |

`standalone` no debe requerir:

- Docker;
- LDE;
- MariaDB;
- MongoDB;
- Redis;
- broker MQTT.

Las pruebas unitarias y de dominio tampoco deben requerir esos servicios.

## Manifiesto objetivo

El esquema debe permitir:

- `schema_version`;
- `id`, `name`, `description`, `version`, `category`;
- compatibilidad con Core y contrato API;
- imagen, Dockerfile, puerto y healthcheck;
- modos soportados;
- capacidades;
- dependencias opcionales/obligatorias;
- integración para autenticación, sesiones, actividad y estaciones;
- derechos de red, volúmenes y servicios requeridos;
- recursos exportados.

El manifiesto no ejecutará código y no contendrá secretos.

## Integración y despliegue

La primera transición mantiene `sync-labs.sh`, pero impone:

1. validación del manifiesto antes de ejecutar;
2. export de datos con esquema/versiones;
3. nombres genéricos del servicio por manifiesto;
4. configuración de imágenes y healthchecks desde manifiesto;
5. ausencia de referencias a un laboratorio concreto en scripts Core.

El despliegue componible llegará después de que Analog Lab construya y ejecute
como unidad independiente. `remelec.yaml` no se implementará antes de Fase 3/7.

## Persistencia objetivo

### Datos del Core

- identidad y reservas gestionadas por LDE mientras siga siendo la
  implementación;
- registro de laboratorios y configuración;
- inventario general y leases;
- auditoría operacional.

### Datos de Analog Lab

- circuitos y netlists;
- resultados de simulación;
- prácticas;
- actividad específica;
- configuraciones locales.

MongoDB puede mantenerse en Fase 1 y 2, pero el acceso se abstraerá detrás de un
repositorio/contrato. El laboratorio no debe asumir directamente el nombre de la
base de datos del Core.

## Seguridad objetivo

- no versionar credenciales, claves privadas o certificados;
- secretos de desarrollo generados localmente;
- tokens de servicio rotables y separados;
- identidad de servicio entre Core y laboratorios definida antes de despliegues
  multi-laboratorio;
- autenticación HTTPS entre servicios;
- redes y permisos mínimos;
- manifiesto sin capacidad para conceder privilegios no declarados;
- auditoría de operaciones sobre hardware.

El protocolo actual de HMAC + `(boot,msg)` + TLS-PSK/mTLS debe mantenerse sin
cambios mientras se extrae el servicio.

## Pruebas objetivo

### Por módulo

```text
core/tests/
labs/analog-lab/tests/
shared/contracts/tests/
adapters/*/tests/
deployment/tests/
```

### Categorías

- unitarias de dominio, sin Docker;
- contrato/manifiesto;
- API;
- adaptación LDE;
- adaptador hardware con broker simulado;
- integración del servicio;
- E2E opcional.

### Requisitos

- cada laboratorio se prueba desde su carpeta;
- no hay referencias a directorios hermanos;
- el paquete está instalado en modo editable;
- Python soportado coincide con CI;
- pruebas de contrato verifican compatibilidad;
- pruebas E2E no ocultan fallas unitarias.

## Invariantes arquitectónicas

Las siguientes comprobaciones deben automatizarse en CI:

1. Core no contiene import `analog_lab`, `digital_lab` o `rf_lab`.
2. Ningún laboratorio importa otro laboratorio.
3. Los paquetes de laboratorio se instalan sin importar `server` por path.
4. Los manifiestos validan contra JSON Schema.
5. Las imágenes de laboratorio se construyen desde su carpeta.
6. Ningún secreto se encuentra bajo paths versionados.
7. Los exports tienen versión y compilan.
8. Los tests unitarios no requieren servicios externos.
9. El protocolo MQTT se mantiene cubierto por tests de compatibilidad.

## Decisiones que siguen abiertas

| Decisión | Enfoque recomendado | Momento |
|---|---|---|
| Permanencia de Flask | mantener durante extracción | antes de Fase 3 |
| Estrategia frontend común | no extraer UI compartida hasta segunda UI | Fase 5 |
| Autenticación interservicio | evaluar OIDC/tokens firmados tras contrato | Fase 3 |
| Persistencia standalone | SQLite o repositorio en memoria | Fase 2 |
| MongoDB futuro | abstraer primero, decidir después | Fase 2/3 |
| Eventos real-time | no introducir tecnología nueva | pendiente de necesidad |
| Motor Digital/RF | decisión específica de cada lab | Fases 5/6 |
| Gestión de dependencias | `pyproject.toml` por proyecto | Fase 1 |
| Integración LDE | conservar, encapsulada | Fases 1/2 |

Cada decisión que cambie estas elecciones debe registrarse en `docs/decisions/`.
