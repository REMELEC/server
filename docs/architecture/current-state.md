# Estado actual de la arquitectura

## Alcance y método

Este documento registra la auditoría inicial de `REMELEC/server` para la Fase 0
del roadmap. El inventario describe esa línea base; el seguimiento posterior
registra los cambios aditivos de Fase 1 sin reescribir los hallazgos históricos.

La revisión ha cubierto:

- el repositorio y sus 337 ficheros versionados;
- el código Python y los imports internos/externos;
- los cuatro ficheros Compose;
- los Dockerfiles, Caddy, Mosquitto y los scripts operativos;
- la integración con LabDiscoveryEngine (LDE);
- el experimento `labs/remelec-analog`;
- el protocolo MQTT y el adaptador de estaciones;
- las pruebas locales disponibles y sus dependencias.

Fecha de la auditoría: 2026-12-08.

## Resumen ejecutivo

El repositorio ya contiene una separación funcional útil:

```text
Plataforma LDE + proxy + adaptador MQTT
                    |
                    v
          laboratorio remelec-analog
```

No obstante, todavía no es un monorepo modular conforme al roadmap:

- el experimento está parcialmente aislado bajo `labs/`, pero su identidad,
  empaquetado y configuración no siguen el modelo `analog-lab`;
- los servicios comunes no están bajo `core/`;
- no existen paquetes instalables propios (`pyproject.toml`);
- no existe `shared/`;
- el manifiesto actual describe únicamente servicio y módulo de exportación;
- el despliegue se encuentra en la raíz y contiene referencias explícitas al
  laboratorio analógico;
- la aplicación del laboratorio depende directamente de LDE;
- las pruebas del laboratorio dependen de repositorios hermanos no incluidos;
- ficheros generados, cachés y material sensible están versionados;
- no existe CI en este repositorio.

La Fase 0 concluye que **no conviene realizar una mudanza masiva inmediata**.
Debe fijarse primero el empaquetado y los contratos mínimos, manteniendo la
integración LDE y el adaptador MQTT actuales como referencia funcional.

## Seguimiento de Fase 1

Se añadieron scaffolds para `core/`, `shared/`, `adapters/`, `deployment/` y
Digital/RF Lab. Analog Lab tiene un destino de extracción en `labs/analog-lab/`;
el runtime sigue en `labs/remelec-analog/` y ahora se instala como proyecto
editable, sin renombrar sus módulos ni cambiar Compose o LDE.

Los manifiestos y esquemas validan la forma actual de los exports. La suite del
runtime ya usa fixtures locales, no depende de `WP4-firmware-server-interface`,
y puede ejecutarse desde el directorio del proyecto. Verificación realizada:

- contratos: 7 pruebas aprobadas;
- Analog Lab: 47 aprobadas y 2 omitidas por no estar disponible el firmware C
  externo usado solo para paridad;
- adaptador/provisionamiento: 28 aprobadas.

La sincronización con `scripts/sync-labs.sh --hardware` se verificó en un
worktree aislado: los exports y el registro de estación coincidieron con los
versionados. El E2E del simulador pasó con una pila temporal. El E2E del modo
real no se completó: la pila base no incluía adaptador ni estación. Por decisión
del propietario, la validación de hardware queda pendiente hasta disponer del
hardware preparado; no se considera validada por el resultado del simulador.

## Inventario funcional

### 1. Plataforma y experiencia de usuario

La plataforma actual se apoya en LabDiscoveryEngine 0.6.0:

- `Dockerfile`: construye la imagen de LDE;
- `wsgi.py`: crea LDE y añade dos comportamientos propios:
  - redirección de `/lde/*`;
  - reanudación de una reserva existente compatible;
- `theme/remelec`: tema visual de LDE;
- `lde-config/`: configuración local de institución, credenciales, laboratorios
  y recursos;
- `Caddyfile`: termina TLS y enruta `/lab/*` al laboratorio y el resto a LDE;
- `mongo-init/`: crea el usuario de aplicación de MongoDB.

Responsabilidades observadas:

| Responsabilidad | Implementación actual |
|---|---|
| Identidad y usuarios | LDE y MariaDB |
| Autenticación | LDE; Basic auth entre LDE y el laboratorio |
| Autorización y grupos | LDE |
| Reservas y planificación | LDE, Redis y `wsgi.py` |
| Catálogo | configuración generada desde los laboratorios |
| Portal web | LDE con tema REMELEC |
| Proxy/TLS | Caddy |

El código propio de Core aún es reducido: la mayor parte de estas
responsabilidades procede de LDE. La decisión pendiente sigue siendo si LDE
permanece como subsistema principal del Core o si se extrae una capa REMELEC
independiente sobre él.

### 2. Adaptador genérico de estaciones

`adapter/` es la pieza de plataforma más clara:

- gestiona reservas exclusivas de estaciones;
- valida experimentos, capacidades y operaciones;
- usa fencing tokens y secuencias;
- espera y correlaciona resultados;
- reensambla capturas;
- administra cuarentena, estado de servicio y auditoría;
- persiste estado operativo en Redis DB 2;
- autentica llamadas de laboratorio y administración con tokens distintos;
- consume configuraciones de estaciones como datos.

`adapter/mqtt_gateway.py` implementa el transporte y la seguridad del protocolo
MQTT:

- topics `remelec/v1/stations/{station_id}/...`;
- HMAC-SHA256 de cada mensaje;
- protección frente a repetición mediante `(boot, msg)`;
- límites de payload y frecuencia;
- estado, telemetría, eventos y resultados;
- avisos a partir del registro del broker;
- soporte declarado de firmware API 1.

El adaptador no interpreta el significado de cada operación; recibe el catálogo,
los límites y las operaciones permitidas desde el export del laboratorio. Esa
separación es compatible con Core y debe conservarse.

### 3. Broker MQTT y estaciones

`broker/` contiene:

- Mosquitto;
- listener mTLS 8883 para el adaptador y estaciones en modo certificado;
- listener TLS-PSK 8884 para estaciones;
- ACL por identidad;
- registro del broker hacia el adaptador;
- un listener plano 1883 únicamente mediante el perfil de desarrollo.

El adaptador, el broker y las estaciones forman una capa propia de hardware. No
es dominio electrónico analógico aunque algunos ejemplos y scripts conozcan
actualmente `remelec-analog`.

### 4. Laboratorio analógico

`labs/remelec-analog/` contiene casi todo el dominio del laboratorio:

| Área | Contenido |
|---|---|
| Dominio | `remelec/derive.py`, simulador, modelos y validadores |
| Contratos de dominio | JSON Schemas, mensajes y catálogo de operaciones |
| Aplicación | Flask y `labdiscoverylib` en `remelec_lab/` |
| Web | plantillas, CSS, JavaScript, instrumentos y simulación WASM |
| Docencia | prácticas, guías, plantillas y circuitos |
| Componentes | biblioteca y modelos |
| Hardware | inventario y configuración de estación |
| Exportación | generación de datos para LDE y el adaptador |
| Pruebas | núcleo, API, paridad JS, validadores, simulación y logging |
| Estación simulada | `tools/station_sim.py` |

La lógica de núcleo bajo `remelec/` no importa módulos de plataforma. Esto permite
extraerla con menor riesgo.

La aplicación bajo `remelec_lab/` sí está acoplada a:

- `labdiscoverylib`;
- el contexto de usuario, sesión y reserva de LDE;
- Redis para sesiones;
- MongoDB para actividad;
- el adaptador HTTP de estaciones;
- rutas y prefijos HTTP de la instalación;
- variables de entorno propias de despliegue.

### 5. Frontend y simulación

La simulación principal en modo simulador se ejecuta en navegador con
`eecircuit-engine` 1.9.0 (ngspice WebAssembly). El servidor conserva simulación
Python/ngspice como alternativa y para validación.

Existe paridad JS/Python probada para derivación y validación, pero el frontend no
es un paquete independiente: se sirve junto con Flask desde `remelec_lab/static`.

### 6. Integración con LDE

La integración utiliza un contrato de datos generado:

1. `scripts/sync-labs.sh` descubre `labs/*/lab.json`.
2. Para cada laboratorio ejecuta el servicio Compose indicado.
3. El módulo indicado exporta `lde.json` y, opcionalmente, `stations.json`.
4. `scripts/build_config.py` fusiona los exports.
5. Se generan laboratorios y recursos LDE y un fichero de estación por módulo.
6. `web` y `worker` se recrean cuando estaban activos.

Puntos fuertes:

- el mecanismo de exportación evita modificar scripts por cada laboratorio;
- los laboratorios se describen como datos;
- las estaciones y operaciones se entregan al adaptador genérico;
- se detectan colisiones de identificadores.

Limitaciones:

- el export se ejecuta dentro de un contenedor identificado por manifiesto;
- el manifiesto no incluye versión, esquema, capacidades o compatibilidad;
- el script requiere conocer los ficheros Compose usados;
- Compose, Caddy, volúmenes y rutas todavía deben modificarse por servicio nuevo;
- el export actual solo se ha validado con un laboratorio.

### 7. Comunicación MQTT observada

```text
Navegador -> aplicación analogica -> API del adaptador -> MQTT -> estacion
                                           |
                                           v
                                        Redis
```

Flujos principales:

- reserva: `POST /v1/sessions`;
- keepalive: `POST /v1/sessions/{sid}/heartbeat`;
- operación: `POST /v1/sessions/{sid}/commands`;
- resultado: mensaje MQTT firmado por la estación;
- eventos: secuencia renumerada y registros de sesión;
- fin: operación segura y liberación o cuarentena.

La documentación de seguridad existente coincide sustancialmente con la
implementación auditada. Los topics no deben modificarse durante Fase 1.

## Persistencia y propiedad de datos

| Servicio | Dato | Propietario observado |
|---|---|---|
| MariaDB | usuarios, grupos, reservas LDE | LDE/Core |
| Redis DB 0 | sesión, planificación y colas LDE | LDE/Core |
| Redis DB 1 | sesiones de la aplicación y estado propio | `remelec-analog` y `labdiscoverylib` |
| Redis DB 2 | reservas, leases, comandos, MQTT y auditoría | adaptador/Core |
| MongoDB `lde` | sesiones, acciones, circuitos y eventos | actual `remelec-analog` |
| Volúmenes | datos persistentes por servicio | despliegue |

Las claves de Redis están separadas por DB y prefijo. El uso de MongoDB está
concentrado en la actividad del laboratorio, por lo que no conviene mover ese
almacenamiento a un Core hipotético sin definir antes el contrato de resultados.

## Línea base de pruebas

Entorno auditado:

- Python 3.14.5 local;
- Python 3.10 en los Dockerfiles;
- Node.js 23.7.0;
- ngspice 44.2;
- Docker 25 y Compose v2.24.3.

### Plataforma

Comando:

```sh
python -m pytest -q tests/test_adapter.py tests/test_provision.py
```

Resultado: **28 pruebas aprobadas**.

### Laboratorio analógico

Comando:

```sh
cd labs/remelec-analog
python -m pytest -q tests
```

Resultado:

- 43 aprobadas;
- 2 omitidas;
- 4 fallidas.

Las cuatro fallas se deben a rutas absolutas implícitas hacia un repositorio
hermano ausente (`WP4-firmware-server-interface/T4.2-api`). No son fallas
funcionales reproducidas dentro de `server`; son una demostración de que la
suite no es autónoma.

Las dos omisiones corresponden a comprobaciones que solo se ejecutan si existen
artefactos externos de firmware/compilación.

### End-to-end

```sh
python -m pytest -q tests/e2e
```

Resultado: **2 pruebas omitidas** porque requieren `REMELEC_E2E=1` y una pila
Compose en ejecución.

### Conclusión de la línea base

El adaptador dispone de una línea base local limpia. El laboratorio necesita
eliminar dependencias externas antes de poder cumplir el requisito “standalone
first”. La validación end-to-end queda registrada como prueba de despliegue, no
como sustituto de la suite local.

## Funcionalidades implementadas

Estado verificado o cubierto por pruebas:

- catálogo, prácticas y configuración analógica;
- editor de protoboard;
- derivación breadboard/netlist;
- validación en cuatro etapas;
- simulación en servidor y navegador;
- instrumentos virtuales e integración real;
- asignación y liberación de estaciones;
- protocolo MQTT firmado, fencing y correlación;
- capturas, eventos, cuarentena y auditoría;
- integración con LDE y export de configuración;
- tema, proxy y arranque Compose;
- copias de seguridad y aprovisionamiento de estaciones.

## Hallazgos bloqueantes

### B1. Independencia de pruebas incompleta

Los tests del laboratorio referencian especificaciones y datos de un repositorio
hermano. La extracción no puede considerarse completa hasta que el laboratorio
contenga o declare sus propios fixtures de contrato.

### B2. No existe empaquetado independiente

No hay `pyproject.toml`, entry point, README, licencia ni proceso que permita
instalar `remelec-analog` sin modificar `sys.path` o ejecutar Docker desde la
raíz.

### B3. Dominio e integración mezclados en la fábrica de la aplicación

`remelec_lab.create_app` construye de una vez Flask, LDE, Redis, MongoDB, el
adaptador y la configuración. El dominio es separable, pero la aplicación no
dispone todavía de un adaptador `StandalonePlatformAdapter`.

### B4. Dockerfile y despliegue no son autocontenidos

El Dockerfile del laboratorio usa el contexto del servidor y copia además un
logo de `theme/`. Caddy y Compose conocen nombres y rutas concretos.

### B5. Manifiesto insuficiente

`lab.json` solo indica nombre, servicio, exportador y health. Falta JSON Schema y
validación de versión, API, despliegue, capacidades, compatibilidad y permisos.

### B6. Material sensible y generado está versionado

No existe `.gitignore` ni `.dockerignore` observado en la raíz. Se versionan:

- cachés Python y `.pyc`;
- exportaciones generadas;
- configuración de recursos con credenciales sustituidas;
- credenciales de LDE;
- claves, certificados y secretos de desarrollo.

Se recomienda tratar esta observación como un incidente de higiene y rotar los
secrets en el historial antes de nuevos despliegues. La Fase 0 no ha expuesto
ningún valor en esta documentación.

### B7. Compatibilidad Python no validada uniformemente

Los contenedores fijan Python 3.10, mientras la validación local disponible usa
3.14. No existe matriz CI que demuestre el rango soportado.

## Clasificación para la migración

| Clasificación | Elementos actuales |
|---|---|
| Core/LDE | `Dockerfile`, `wsgi.py`, `theme/`, `mongo-init/`, configuración institucional |
| Core/hardware | `adapter/`, `broker/`, aprovisionamiento y alertas |
| Analog Lab | `labs/remelec-analog/` completo, incluida estación simulada |
| Integración/compartido potencial | forma de manifiesto, esquema de export LDE, esquema de registro de estación |
| Despliegue | Compose, Caddy, backup, sincronización y arranque |
| Operación local no compartible | `.env`, `secrets/`, datos generados y credenciales |

## Pendientes funcionales heredados

Los siguientes límites no se deducen como errores nuevos, pero condicionan la
refactorización:

- modo de estación por certificado mencionado como opcional;
- Digital Lab y RF Lab no implementados;
- CLI, `remelec.yaml`, perfiles y compositor aún inexistentes;
- autenticación de servicio general todavía basada en tokens secretos;
- contrato HTTP genérico de laboratorio no formalizado;
- decisión de persistencia compartida/aislada pendiente;
- decisiones de framework y frontend pendientes.

## Criterio de aceptación de Fase 0

La arquitectura actual está descrita, las dependencias conocidas, la
clasificación de código documentada y la línea base de pruebas registrada.
Los documentos complementarios son:

- `dependency-map.md`;
- `target-architecture.md`;
- `refactoring-plan.md`.
