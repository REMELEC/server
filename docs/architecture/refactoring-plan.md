# Plan incremental de refactorización

## Objetivo

Convertir la separación funcional actual en límites modulares verificables sin
romper la integración LDE, la simulación ni las estaciones.

La Fase 0 está documentada y la Fase 1 se da por cerrada con la validación de
hardware aplazada por decisión del propietario. No se propone mover todo el
código en un único cambio.

## Criterios de decisión

- Cada cambio debe conservar una suite funcional.
- Primero se extraen dependencias, después se mueven paquetes.
- LDE se conserva hasta que exista una alternativa probada.
- El protocolo MQTT v1 se mantiene estable durante la extracción.
- El Core no absorbe dominio analógico.
- Cada laboratorio debe llegar a construir, instalar y probarse desde su
  carpeta.
- Los secretos y credenciales no se incluyen en migraciones de estructura.

## Qué debe permanecer, moverse o desacoplarse

### Mantener en su lugar inicialmente

| Elemento | Razón |
|---|---|
| `adapter/` | componente genérico, ya probado |
| `broker/` | protocolo estable y operativo |
| `labs/remelec-analog/remelec/` | dominio separable; no mover antes de empaquetar |
| `labs/remelec-analog/remelec_lab/` | integrar adaptadores antes de renombrar |
| Compose actual | referencia funcional durante Fase 1 |
| `scripts/sync-labs.sh` | primer mecanismo genérico de registro |
| LDE 0.6.0 | integración vigente que no debe romperse |

### Mover durante Fase 1

Solo estructura, stubs, contratos y configuración; no lógica completa:

```text
core/                         nuevo límite de plataforma
labs/analog-lab/              preparación del futuro nombre
labs/digital-lab/             estructura vacía controlada
labs/rf-lab/                  estructura vacía controlada
shared/contracts/             solo contratos básicos
shared/schemas/               esquema de manifiesto
deployment/                   wrappers/configuración sin duplicar root
docs/decisions/               ADR iniciales
```

Se recomienda que el código actual siga inicialmente en su path y que la nueva
estructura se introduzca mediante contratos o symlinks solo si la herramienta de
paquetado lo requiere. Los symlinks no deben sustituir una estrategia de
paquetes instalables.

### Mover durante Fase 2

| Actual | Destino final |
|---|---|
| `labs/remelec-analog` | `labs/analog-lab` |
| `remelec` | paquete `analog_lab` |
| `remelec_lab` | aplicación/capas de `analog_lab` |
| `config/components.yaml` | `components/` o recurso de paquete |
| `practices` | recursos propios del laboratorio |
| estación simulada | adaptador del laboratorio |

La extracción debe hacerse después de añadir tests de equivalencia y puntos de
entrada compatibles. El cambio de nombre no debe mezclarse con cambios
funcionales.

### Desacoplar antes de mover

1. sesión/usuario LDE detrás de `LabPlatformAdapter`;
2. persistencia de actividad detrás de un repositorio;
3. estado de sesión detrás de una abstracción;
4. adaptador de estación detrás de contrato;
5. rutas y URL pública detrás de configuración;
6. carga de recursos mediante la raíz del paquete, no `server/`;
7. export LDE como adaptador específico;
8. tema/logo como asset del laboratorio o dependencia explícita;
9. fixtures de WP4 y firmware incluidos/declarados por el laboratorio;
10. manifiesto del servicio validado y versionado.

## Riesgos y mitigación

| Riesgo | Impacto | Mitigación |
|---|---|---|
| Romper reservas LDE | alto | conservar callbacks y tests de API durante transición |
| Cambiar IDs de laboratorio | alto | mantener aliases hasta una release de compatibilidad |
| Romper protocolo MQTT | crítico | congelar v1; tests del adaptador como gate |
| Migrar sesiones activas | alto | realizar en despliegue sin sesiones o definir compatibilidad de claves |
| Rutas públicas/cookies | alto | probar `/lab`, SameSite, cookie path y Caddy en E2E |
| Pérdida de recursos estáticos WASM | alto | checksum, versionado y build independiente |
| Imágenes dependen de root | medio | copiar logo/recursos al laboratorio y cambiar Docker context |
| Dependencias fuera del repo | alto | incorporar fixtures o contrato de test publicado |
| Secretos en Git | crítico | inventariar, revocar/rotar, limpiar y añadir ignore |
| Renombrar paquete con gran diff | medio | crear wrappers temporales y una única versión de API |
| Python 3.10/3.14 divergente | medio | matriz de CI y fijar rango |

## Plan por fases

## Preparación inmediata tras Fase 0

Estas acciones no cambian la arquitectura funcional:

1. Añadir un README de auditoría y enlaces desde el README raíz.
2. Añadir `.gitignore` y `.dockerignore`.
3. Inventariar y rotar credenciales/material criptográfico versionado.
4. Retirar cachés, exports y artefactos generados del control de versiones.
5. Introducir `docs/decisions/`.
6. Registrar un manifest de resultados de tests y el baseline.

La rotación/limpieza del historial requiere decisión operativa del propietario
del repositorio y no se ejecuta como simple movimiento de carpetas.

## Fase 1. Preparación del monorepo modular

### Objetivo

Crear límites sin alterar rutas ni comportamiento.

### Cambios

1. Añadir `pyproject.toml` de Analog Lab con dependencia propia.
2. Añadir paquete instalable sin renombrar todavía los módulos públicos.
3. Añadir README y licencia del laboratorio.
4. Convertir `lab.json` al esquema mínimo versionado:
   - esquema;
   - id;
   - versión;
   - servicio;
   - exportador;
   - health;
   - capacidades;
   - compatibilidad.
5. Añadir JSON Schema y validador del manifiesto.
6. Crear contratos de export LDE/estaciones sin cambiar los consumidores.
7. Añadir los directorios `core/`, `shared/` y `deployment/` como límites
   documentados.
8. Añadir tests independientes para que Core rechace manifiestos inválidos.
9. Configurar CI separada por path.
10. Mantener los paths y contenedores actuales.

### Criterios

- `pip install -e labs/remelec-analog` funciona;
- tests del laboratorio se ejecutan desde su directorio;
- no se usa `sys.path` para importar paquetes;
- los tests no dependen de repositorios hermanos;
- el manifiesto pasa schema;
- `sync-labs.sh` produce el mismo resultado;
- 28 pruebas de adaptador siguen pasando;
- E2E actual mantiene el comportamiento.

### Estado de ejecución

Se han creado los límites y manifiestos iniciales, los esquemas de contratos,
los metadatos de paquetes por laboratorio y una CI con gates independientes.
El runtime analógico sigue en su ruta actual, se instala en editable y sus
pruebas ya no requieren repositorios hermanos. Verificación local: contratos
7/7, Analog Lab 47 aprobadas y 2 omitidas por falta del firmware C externo usado
solo para paridad, adaptador/provisionamiento 28/28.

La sincronización con `scripts/sync-labs.sh --hardware` se verificó en un
worktree aislado: los exports y el registro de estación coincidieron con los
versionados. El E2E del simulador pasó con una pila temporal; el E2E del modo
real no se completó porque la pila base no incluía adaptador ni estación.

Por decisión del propietario se avanza a Fase 2 y se aplazan las pruebas de
hardware hasta que esté preparado. El cierre de Fase 1 no implica que el modo
real o el hardware hayan sido validados.

## Fase 2a. Adaptadores del laboratorio

### Objetivo

Separar lógica analógica de la plataforma antes del cambio de carpeta.

### Cambios

1. Definir `LabPlatformAdapter`.
2. Encapsular `weblab_user`, callbacks LDE y `requires_active`.
3. Añadir `StandalonePlatformAdapter` y estado local.
4. Encapsular Redis de sesión y Mongo de actividad.
5. Encapsular operaciones de estación.
6. Extraer la carga de prácticas y configuración de la fábrica Flask.
7. Añadir entrada CLI `analog-lab serve --mode ...`.

### Criterios

- la suite de dominio no importa `labdiscoverylib`;
- `standalone` inicia sin Docker/Redis/Mongo/LDE;
- práctica, editor, simulación y resultados locales funcionan;
- el modo `remelec` usa el mismo dominio;
- la API web conserva respuestas y códigos actuales.

### Estado de ejecución

Se ha completado la extracción con un adaptador de plataforma inyectable. El
adaptador REMELEC conserva LDE y la API mantiene sus respuestas para sesiones
anónimas y finalizadas. Existe un modo standalone local con catálogo de
simulación, sesión y actividad en SQLite; no inicializa WebLab ni Redis.
La estación simulada local permite reservar, aplicar circuitos, medir y liberar
sin MQTT ni hardware, y conserva su estado en SQLite.
La aplicación y sus recursos se trasladaron a `labs/analog-lab`, con
`analog_lab` como núcleo y `remelec` como alias de compatibilidad; el manifiesto
de descubrimiento mantiene su ruta e identidad. El wheel incluye los recursos
necesarios y la imagen se construye desde el directorio del laboratorio.

Verificación: 54 pruebas del laboratorio aprobadas y 2 omitidas por firmware C
externo; 35 pruebas de contratos y adaptador aprobadas; exports equivalentes;
wheel instalado y probado fuera del repositorio; imágenes del laboratorio y de la
estación simulada construidas; flujo standalone en navegador y E2E de simulador
con LDE aprobados. El E2E integrado también pasó en ambos modos, incluida la
estación simulada por MQTT. La Fase 2 se cierra con la excepción acordada: las
pruebas de hardware físico quedan aplazadas hasta que esté preparado.

## Fase 2b. Renombrado y reubicación

### Objetivo

Convertir `labs/remelec-analog` en `labs/analog-lab`.

### Cambios

1. crear paquete `analog_lab`;
2. mantener aliases temporales de `remelec`/`remelec_lab`;
3. mover recursos y frontend;
4. actualizar Dockerfile y Compose mediante manifiesto;
5. separar assets del tema REMELEC;
6. actualizar imports y pruebas;
7. hacer que la imagen se construya usando la carpeta del laboratorio;
8. ejecutar export real y pruebas de equivalencia.

### Criterios

- build desde `labs/analog-lab`;
- no referencias a `server/theme`;
- ningún path hacia repositorios padre;
- aliases retirados solo tras una release con deprecación;
- outputs `lde.json` y `stations.json` compatibles.

## Fase 2c. Standalone completo

1. almacenamiento local de resultados/sesiones;
2. usuario de desarrollo;
3. carga de prácticas locales;
4. estación simulada local;
5. pruebas sin servicios externos;
6. modo sim y servidor simulado.

No es aceptable un “standalone” que arranque únicamente la página vacía.

## Fase 3. Contratos y registro

1. versionar esquema de manifiesto;
2. definir registro de laboratorios;
3. definir actividad, resultados y sesiones;
4. definir compatibilidad;
5. autenticar servicios;
6. incorporar endpoints de manifest/health.

Core debe registrar un laboratorio ficticio de contrato sin importar su código.

### Estado de ejecución

El manifiesto y los contratos de sesión, actividad y resultados están
versionados. Core dispone de un registro SQLite y una API autenticada para
registrar y consultar manifiestos sin importar código de los laboratorios. La
compatibilidad comprueba versiones de Core y API, estado y dependencias;
valores desconocidos no se consideran compatibles. Analog Lab expone su
manifiesto y un healthcheck de liveness.

La Fase 3 se cierra con su criterio de registro y consulta verificado. El
registro es independiente de la integración LDE existente: no sustituye sus
sesiones ni reenvía automáticamente actividades o resultados. Los manifiestos
analógicos conservan compatibilidad con Core sin definir, por lo que la
comprobación de compatibilidad los rechaza hasta que se establezca y pruebe una
versión compatible. Despliegue, integración operativa, migraciones y validación
de imágenes se abordan en fases posteriores; el hardware físico sigue aplazado.

## Fase 4. Analog Lab como servicio independiente

1. imagen propia construible independientemente;
2. despliegue con redes y volúmenes mínimos;
3. Caddy configurable;
4. healthchecks;
5. persistencia;
6. renovación/autenticación de tokens;
7. rollback.

### Estado de ejecución

La imagen del laboratorio se construye desde su propia carpeta y el overlay
`deployment/compose/analog-image.yaml` permite desplegar una imagen local ya
construida sin compilarla ni descargarla automáticamente. En una pila aislada se
verificaron actualización, rollback, healthchecks, estáticos a través de Caddy,
preservación de datos de Redis y LDE, y rotación de tokens del adaptador. El E2E
con LDE pasó en ambos modos usando una estación simulada; también pasó tras la
rotación de tokens. Se añadió una prueba de retención de estáticos tras
rollback. No se verificó la persistencia de una sesión activa entre versiones.

La Fase 4 se cierra para la distribución local acordada. La publicación externa
de imágenes queda pendiente de una decisión posterior; no se ha publicado
ninguna. La validación con hardware físico continúa aplazada.

## Fases 5 y 6. Laboratorios Digital y RF

Digital Lab ejecuta circuitos y prácticas de lógica combinacional de forma
autónoma; RF Lab calcula impedancias, parámetros S y redes de componentes
ideales. Ambos incluyen interfaz, API, persistencia local, manifiesto, imagen
propia y adaptador autenticado al registro de Core. Se validaron sus suites,
también con Python 3.10, y se construyeron y probaron ambas imágenes desde
localhost. CI ejecuta las pruebas e instala el wheel de cada laboratorio por
separado; la prueba JavaScript de RF requiere Node.js.

Se cierran los criterios autónomos de las fases 5 y 6. El registro en Core no
sincroniza sesiones, actividades ni resultados, y ninguno de estos laboratorios
dispone de export LDE o autenticación multiusuario. No deben exponerse a redes
no confiables. El hardware físico y la publicación externa continúan aplazados.

## Fase 7. Composición local

El [compositor](../../deployment/README.md) valida la configuración y los
manifiestos, genera Compose y permite desplegar, actualizar y retirar módulos
con volúmenes persistentes. Se probaron con Docker Core, Digital y RF:
registro autenticado, datos, retirada, reactivación, detección de imágenes
distintas y rollback ante una actualización fallida.

Se cierra el criterio de selección local de Core y los laboratorios compatibles.
Analog permanece bloqueado hasta validar su compatibilidad Core; sus perfiles
son plantillas, no despliegues operativos. La composición no sustituye LDE ni
añade autenticación de usuarios o sincronización de sesiones. La Fase 8,
extracción a repositorios independientes, queda fuera del alcance acordado.

## Estrategia de pruebas por cambio

### Gate obligatorio

1. `tests/test_adapter.py`;
2. `tests/test_provision.py`;
3. suite local del laboratorio;
4. validación del manifiesto;
5. generación y comparación de exports.

### Gate E2E por cambio de ruta/deployment

1. login LDE;
2. catálogo;
3. reserva;
4. inicio de sesión;
5. carga de práctica;
6. aplicación/medida simulada;
7. release;
8. modo hardware con estación simulada.

### Compatibilidad MQTT

- framing y HMAC;
- replay y boot;
- ACL;
- fencing token;
- timeout;
- confirmación segura;
- captura fragmentada;
- cuarentena.

## ADRs necesarios

Crear antes de sus cambios:

1. `ADR-001-lde-as-integration`: alcance y encapsulación de LDE.
2. `ADR-002-analog-lab-package`: nombre y packaging.
3. `ADR-003-platform-adapter`: contrato standalone/REMELEC.
4. `ADR-004-station-protocol-v1`: congelación de MQTT actual.
5. `ADR-005-local-persistence`: almacenamiento standalone.
6. `ADR-006-manifest-schema`: manifiesto y compatibilidad.
7. `ADR-007-secret-management`: material sensible y rotación.

## Estado final esperado de la Fase 1

La estructura modular existe, pero el comportamiento no cambia:

- el usuario sigue entrando por LDE;
- `/lab/*` sigue funcionando;
- el mismo servicio sirve Analog Lab;
- el adaptador sigue administrando estaciones;
- las prácticas y simulación no cambian;
- los exports siguen siendo equivalentes;
- el repositorio puede probar Core y Analog Lab por separado.

Ese estado será el punto de partida seguro de la extracción real en Fase 2.

## Decisión de Fase 0

**Aprobar el avance a Fase 1, condicionado a:**

1. empaquetar primero;
2. no mover lógica durante la preparación estructural;
3. eliminar dependencias externas de la suite;
4. abordar secretos versionados antes de publicar nuevas imágenes;
5. conservar LDE y MQTT como caminos de referencia hasta tener contratos
   equivalentes.
