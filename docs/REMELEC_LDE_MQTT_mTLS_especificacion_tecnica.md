
# REMELEC --- Integración de LabDiscoveryEngine y comunicaciones seguras con el hardware

**Documento técnico para el desarrollador de software del servidor**\
**Versión:** 2.0\
**Fecha:** 15 de noviembre de 2026 (v1.0: 10 de noviembre de 2026)\
**Estado:** Arquitectura y requisitos de implementación; seguridad de las
estaciones revisada en la v2.0\
**Ámbito:** Servidor REMELEC, LabDiscoveryEngine (LDE), STM32 + W5500 +
ATECC608B, MQTT, TLS-PSK/mTLS y firma de mensajes

------------------------------------------------------------------------

> **Cambios en la versión 2.0.** La identidad de una estación ya no es
> solo un certificado. La seguridad entre la estación y el servidor
> tiene tres capas, definidas en el protocolo de estación ([T4.2,
> Security](../WP4-firmware-server-interface/T4.2-api/api-specification.md#security)):
>
> 1. **Firma HMAC-SHA256 de cada mensaje**, de extremo a extremo entre
>    la estación y el adaptador, con la clave propia de la estación
>    (protocolo v1.1). Obligatoria.
> 2. **TLS entre la estación y el broker con clave precompartida
>    (TLS-PSK)**, por defecto. Obligatoria. El modo con certificado de
>    cliente (mTLS) se mantiene como **opción**. Se activa o desactiva
>    en la configuración de cada estación y en la compilación del
>    firmware, y solo se usa si cabe en el STM32G474.
> 3. **Elemento seguro ATECC608B en la ACQ**, que guarda las claves.
>
> Cuando el servidor no está en el laboratorio, una **pasarela por
> laboratorio** (no por estación) lleva el tráfico de la red de
> estaciones al servidor por WireGuard ([server/gateway/](gateway/)).
>
> Cambian las secciones 1, 3, 4, 8, 9 y 12 a 17; el resto sigue igual.
> El nombre del fichero se mantiene para no romper los enlaces.

------------------------------------------------------------------------

## 1. Objetivo

Definir cómo integrar los equipos electrónicos REMELEC con un servidor
que utiliza LabDiscoveryEngine (LDE), manteniendo separados:

1.  El acceso de usuarios a la plataforma web.
2.  La gestión de sesiones y disponibilidad de laboratorios realizada
    por LDE.
3.  La comunicación máquina-a-máquina entre el servidor y las placas
    STM32.
4.  La autenticación y autorización de cada equipo físico.

La solución no exige una VPN ni un agente en cada estación. El propio
STM32 se conecta al broker REMELEC mediante Ethernet (W5500) con MQTT
sobre TLS: clave precompartida por defecto, certificado de cliente como
opción. Además firma cada mensaje con su clave, guardada en un elemento
seguro ATECC608B. Si el servidor no está en el laboratorio, una pasarela
por laboratorio lleva el tráfico de la red de estaciones al servidor por
un túnel WireGuard. El adaptador REMELEC y
el broker MQTT se ejecutarán en el mismo servidor físico que LDE, como
servicios separados del mismo despliegue Docker Compose.

**Decisión arquitectónica propuesta:** LDE seguirá gestionando la
experiencia del usuario y el ciclo de vida de las sesiones. Un servicio
backend/adaptador REMELEC, ejecutado en un contenedor hermano de LDE,
será responsable de traducir las operaciones de la sesión a comandos
MQTT. El broker se ejecutará en otro contenedor del mismo servidor. No
se utilizará Docker-in-Docker ni se instalará un agente en cada
estación. Los STM32 no se conectarán directamente a LDE ni confiarán en
credenciales del navegador.

------------------------------------------------------------------------

## 2. Hallazgo principal: qué protocolo implementa LDE

### 2.1 LDE no define el protocolo de transporte del hardware

La documentación pública y los repositorios revisados muestran que
LabDiscoveryEngine es un RLMS (Remote Laboratory Management System). Su
función principal es proporcionar servicios comunes de gestión de
laboratorios remotos: integración, sesiones, autenticación,
autorización, planificación y administración.

Para laboratorios Python no gestionados (*unmanaged labs*), LabsLand
proporciona `labdiscoverylib`, una biblioteca basada en WebLabLib y
Flask. Esta biblioteca permite que el desarrollador construya la
aplicación y la lógica específica del laboratorio sin tener que
implementar desde cero todas las capas comunes del RLMS.

La biblioteca **no obliga a que el microcontrolador utilice MQTT, REST,
WebSocket, TCP propio ni ningún otro protocolo concreto**. El protocolo
de comunicación con el hardware forma parte de la implementación
específica del laboratorio.

Por tanto, no debe suponerse que LDE incorpora un broker MQTT ni que los
STM32 tienen que hablar directamente con LDE.

### 2.2 Capas identificadas

  -------------------------------------------------------------------------
  Capa              Extremo A         Extremo B         Mecanismo
  ----------------- ----------------- ----------------- -------------------
  Gestión del       LDE               Aplicación del    Integración
  laboratorio                         laboratorio       mediante
                                                        `labdiscoverylib` /
                                                        WebLabLib

  Interfaz de       Navegador         Aplicación Flask  HTTP/HTTPS
  usuario                             del laboratorio   

  Actualización en  Navegador         Aplicación Flask  WebSocket mediante
  tiempo real de la                                     Flask-SocketIO, si
  interfaz                                              se implementa

  Control del       Backend del       STM32             Debe definirlo el
  hardware          laboratorio                         desarrollador

  Telemetría        STM32             Backend del       Debe definirlo el
                                      laboratorio       desarrollador
  -------------------------------------------------------------------------

La documentación de `labdiscoverylib` muestra una aplicación Flask que
inicializa `WebLab`, registra callbacks de inicio y fin de sesión,
define la URL inicial y protege vistas mediante `requires_active`.

La biblioteca también contempla: - Tareas asíncronas para operaciones
que tardan más que una petición web corta. - Integración con
Flask-SocketIO para enviar actualizaciones al navegador. - Gestión de
sesiones y usuarios. - Configuración HTTPS y despliegue detrás de un
proxy. - Uso de Redis para el estado de sesiones y tareas.

### 2.3 Ciclo de vida de sesión en LDE

La aplicación del laboratorio debe utilizar los callbacks de
`labdiscoverylib` como puntos de integración:

-   `@weblab.on_start`: se ejecuta al iniciar una sesión de laboratorio.
    Debe preparar el estado lógico de la sesión y solicitar la
    asignación exclusiva del equipo.
-   `@weblab.on_dispose`: se ejecuta al finalizar o liberar la sesión.
    Debe detener operaciones, liberar la asignación del dispositivo y
    llevar el hardware a un estado seguro.
-   `@weblab.initial_url`: devuelve la URL de entrada a la interfaz del
    laboratorio.
-   `@requires_active`: protege las vistas HTTP que solo deben estar
    disponibles durante una sesión activa.

Para WebSocket, no se debe asumir que proteger la ruta HTTP inicial
protege automáticamente todos los eventos posteriores. La documentación
de WebLabLib advierte que la autenticación de sockets requiere los
mecanismos específicos `socket_requires_active`, `socket_requires_login`
y `socket_weblab_user`, porque la sesión puede expirar mientras el
socket permanece abierto.

**Requisito:** cualquier evento de control enviado desde el navegador
debe comprobar que la sesión LDE sigue activa y que conserva la
propiedad del equipo antes de generar un comando hardware.

### 2.4 Ejemplos de referencia

Se han revisado los ejemplos públicos enlazados desde el repositorio de
LDE:

-   FPGA Remote Lab de H-BRS:
    [LabDiscoverEngine-FPGA-Lab](https://github.com/Andrea-Schwandt/LabDiscoverEngine-FPGA-Lab).
-   Hardware del laboratorio Buck/Boost de CPNU:
    [LabDiscoveryCPNU](https://github.com/RTESdepartmentCPNU/LabDiscoveryCPNU).
-   Aplicación web del laboratorio Buck/Boost:
    [cnpu-remote-lab](https://github.com/vtinkerer/cnpu-remote-lab).

Estos repositorios son referencias de implementación, no una
especificación normativa de un protocolo común de hardware. El
repositorio CPNU separa firmware/hardware de la aplicación web. Su
README muestra además una aplicación con frontend y backend propios
desplegados con Docker Compose.

**Límite de la revisión:** la documentación pública permite identificar
las interfaces y el modelo de integración de LDE, pero no permite
afirmar que todos los laboratorios de LabsLand utilicen el mismo
protocolo de control hardware. Antes de reutilizar literalmente una
implementación de referencia, el desarrollador debe inspeccionar el
código concreto del laboratorio y la versión de LDE/labdiscoverylib que
se vaya a desplegar.

------------------------------------------------------------------------

## 3. Arquitectura objetivo para REMELEC

### 3.1 Diagrama lógico

``` text
 SERVIDOR REMELEC (un host, servicios hermanos en Docker Compose)

 Navegador --HTTPS:443--> Reverse proxy --> LDE y aplicación Flask/
                       labdiscoverylib
                           |
                   red Docker privada | API interna
                           v
                     REMELEC Adapter   firma los comandos y verifica
                           |           cada mensaje (HMAC de la clave
                           |           de la estación)
                   red Docker privada | MQTT/mTLS :8883 (identidad
                           v            del adaptador)
                       Broker MQTT
                           ^
       MQTT/TLS-PSK :8884 (o mTLS :8883 en modo cert), saliente
                           |
       túnel WireGuard de la pasarela del laboratorio,
       o interfaz del laboratorio si el servidor está allí
                           |
 red de estaciones aislada <--- STM32 + W5500 + ATECC608B

 El listener de estaciones solo se publica en la dirección que alcanza
 la red de estaciones. En producción no hay MQTT sin cifrar ni se
 publica la administración del broker.
```

El frontend público no necesita instalar VPN ni software adicional. El
STM32 inicia una conexión saliente al listener de estaciones del broker;
no se requieren puertos entrantes en la red de estaciones. El broker
publica ese listener solo en la dirección del túnel WireGuard o en la
interfaz del laboratorio (`STATION_LISTEN_IP`), nunca en una interfaz
pública. El proxy web y el listener MQTT son entradas distintas y deben
tener reglas de firewall independientes.

El adaptador y el broker son contenedores hermanos del mismo stack
Compose, no contenedores anidados dentro de LDE. La aplicación
LabDiscoveryLib los alcanza por una API interna en la red Docker. El
adaptador mantiene su conexión MQTT con el broker y no publica una API
en una interfaz pública.

### 3.2 Componentes

**A. LDE + `labdiscoverylib`** - Gestiona el acceso del usuario y el
ciclo de vida de la sesión. - La aplicación del laboratorio valida la
sesión antes de solicitar una operación al adaptador. - No debe
almacenar ni entregar al navegador la clave privada del dispositivo.

**B. Aplicación del laboratorio** - Es la interfaz Flask integrada con
`labdiscoverylib`. - Comprueba la sesión activa y los permisos del
usuario. - Solicita operaciones al adaptador mediante una API accesible
solo en la red Docker privada.

**C. REMELEC Adapter** - Servicio de larga duración en un contenedor
hermano de la aplicación y de LDE, en el mismo servidor. - Mantiene la
conexión de backend con MQTT usando una identidad propia con ACL mínima
configurada en el broker y traduce las peticiones autorizadas a comandos.
- Correlaciona comandos y resultados, controla timeouts y reconexiones.
- No abre puertos públicos. - Separa
este proceso de los workers web de Gunicorn para evitar que cada worker
cree una conexión MQTT independiente.

**D. Broker MQTT** - Servicio en un contenedor separado del mismo
servidor. - Expone el listener de estaciones (TLS-PSK; mTLS para las
estaciones en modo cert) solo hacia la red de estaciones, y el listener
mTLS del adaptador dentro de la red Docker. - Mantiene su administración
en una red privada. - Aplica ACL por identidad y topic: la identidad PSK
o el CN del certificado, igual al `station_id`. - La identidad del
adaptador es independiente de la identidad de cada STM32.

**E. STM32 + W5500 + ATECC608B** - Mantiene una conexión MQTT saliente
con el broker, en el modo de seguridad de su configuración (`psk` o
`cert`). - En modo `cert`, valida el certificado del servidor y presenta
el suyo, con la clave privada dentro del ATECC608B. - Firma cada mensaje
y solo acepta comandos firmados con su clave. - Solo publica en sus
topics y recibe comandos autorizados. - No necesita implementar una VPN
IP completa ni ejecutar un agente adicional.

**F. Pasarela del laboratorio** (solo si el servidor está fuera del
laboratorio) - Un equipo Linux por laboratorio, no por estación, entre
la red de estaciones aislada y la red de la universidad. - Reenvía solo
el puerto MQTT de las estaciones al servidor por un túnel WireGuard;
nada más sale ni entra. - Configuración en
[server/gateway/](gateway/).

------------------------------------------------------------------------

## 4. Protocolo: MQTT sobre TLS (PSK o mTLS) con mensajes firmados

### 4.1 Por qué MQTT

MQTT encaja bien con estaciones remotas que se conectan desde redes
diferentes y pueden sufrir interrupciones. Es un protocolo ligero,
basado en publicación/suscripción, adecuado para órdenes, estados y
telemetría.

El STM32 puede iniciar una conexión TCP saliente al broker. TLS protege
el canal y mTLS permite que ambas partes autentiquen su identidad.

MQTT no sustituye a LDE: es el transporte de comunicaciones del
hardware.

### 4.2 Firma de mensajes, TLS-PSK y mTLS

  -----------------------------------------------------------------------
  Mecanismo               Qué aporta              Coste en el STM32G474
  ----------------------- ----------------------- -----------------------
  Firma HMAC-SHA256 de    Autenticidad e          Mínimo: SHA-256 en
  cada mensaje            integridad de extremo a software
                          extremo, también si el
                          broker está
                          comprometido; con
                          (`boot`, `msg`) y
                          `station_boot`, protege
                          contra repetición

  TLS-PSK                 Confidencialidad, y que Bajo: sin certificados
                          las credenciales no     ni criptografía de
                          viajen en claro; usa la clave pública en el
                          misma clave de la       handshake (salvo
                          estación                ECDHE)

  mTLS (certificado de    Lo mismo, y el servidor Alto: X.509, ECDSA y
  cliente)                no guarda ningún        ECDHE; RAM ajustada
                          secreto de la estación
  -----------------------------------------------------------------------

Para REMELEC (decisión de la v2.0):

-   **La firma de cada mensaje es obligatoria** y se mantiene en todos
    los modos. TLS solo protege el tramo entre la estación y el broker.
-   **TLS-PSK es el modo por defecto** y obligatorio para toda estación
    en servicio.
-   **mTLS es opcional y conmutable**: se compila con
    `REMELEC_TLS_CERT` y se elige por estación con `NET:SEC`. Se
    mantiene solo si pasa los criterios de memoria y tiempo del
    protocolo de estación. Una estación nunca baja sola de `cert` a
    `psk`.

El broker debe mapear la identidad validada (la identidad PSK o el CN
del certificado) a un identificador de dispositivo (por ejemplo,
`station-001`) y aplicar ACL usando esa identidad. No debe confiar en un
`client_id` MQTT elegido libremente por el cliente como única prueba de
identidad.

### 4.3 TLS en el W5500

El W5500 proporciona conectividad Ethernet y sockets TCP/UDP mediante su
pila de red hardware. **No implementa TLS ni MQTT por sí mismo.**

El firmware STM32 tendrá que ejecutar: - Cliente MQTT. - Biblioteca TLS
compatible con el microcontrolador. - Validación de cadena de
certificados y hostname del broker. - Gestión de certificados y clave
privada. - Reconexión y recuperación de sesión.

La biblioteca TLS debe integrarse con los sockets TCP del W5500 mediante
una capa de transporte/BIO. No debe suponerse que una biblioteca MQTT o
TLS funcionará directamente con el W5500 sin adaptar su interfaz de red.

Con el STM32G474 (128 KB de RAM, sin acelerador de AES ni de clave
pública) y mbedTLS, la firma y TLS-PSK caben con poca memoria; mTLS va
ajustado en RAM. El ATECC608B hace dentro del chip la firma ECDSA del
modo `cert`, pero no reduce los buffers de TLS. Por eso el firmware mide
los dos modos (T4.2 F17, F19) antes de decidir si `cert` queda activo.
Si TLS 1.3 no es viable con la pila elegida, utilizar una configuración
TLS 1.2 moderna y mantenida, con suites seguras y sin algoritmos
obsoletos.

### 4.4 Modos de seguridad de una estación

  -----------------------------------------------------------------------
  Modo        Autenticación ante el      Listener del     Uso
              broker                     broker
  ----------- -------------------------- ---------------- ---------------
  `psk`       TLS 1.2 con clave          8884, `psk_file` Por defecto;
              precompartida derivada de  generado desde   toda estación
              la clave de la estación;   el registro      en servicio
              identidad = `station_id`

  `cert`      TLS con certificado ECDSA  8883, CA de      Opcional, si
              P-256, CN = `station_id`,  clientes, CRL    pasa sus
              clave privada en el                         criterios
              ATECC608B

  `plain`     Usuario y contraseña       Solo el broker   Puesta en
              derivada de la clave, sin  de desarrollo    marcha y
              TLS                                         simulador
  -----------------------------------------------------------------------

La implementación actual del protocolo v1.1 (listener 1883 sin TLS con
contraseña derivada, detrás de la pasarela WireGuard) corresponde al
modo `plain`. Sirve hasta que estén el firmware F17 y el broker B5. A
partir de entonces, el broker de producción no tiene listener sin
cifrar (B6).

------------------------------------------------------------------------

## 5. Diseño de topics MQTT

Se propone un espacio de nombres por estación:

``` text
remelec/v1/stations/{station_id}/status
remelec/v1/stations/{station_id}/telemetry
remelec/v1/stations/{station_id}/events
remelec/v1/stations/{station_id}/commands
remelec/v1/stations/{station_id}/results
```

Uso:

  -----------------------------------------------------------------------
  Topic                   Dirección               Uso
  ----------------------- ----------------------- -----------------------
  `.../status`            STM32 → servidor        Estado, conexión,
                                                  versión firmware,
                                                  disponibilidad

  `.../telemetry`         STM32 → servidor        Medidas y variables
                                                  adquiridas

  `.../events`            STM32 → servidor        Alarmas, errores,
                                                  cambios de estado

  `.../commands`          servidor → STM32        Órdenes de control

  `.../results`           STM32 → servidor        Resultado de ejecución
                                                  de una orden
  -----------------------------------------------------------------------

No se deben permitir topics genéricos compartidos por todos los equipos
para las operaciones de control. Cada estación debe tener un namespace
propio.

### 5.1 ACL mínima

Para `station-001`:

-   Puede publicar en:
    -   `remelec/v1/stations/station-001/status`
    -   `remelec/v1/stations/station-001/telemetry`
    -   `remelec/v1/stations/station-001/events`
    -   `remelec/v1/stations/station-001/results`
-   Puede suscribirse únicamente a:
    -   `remelec/v1/stations/station-001/commands`

No puede: - Publicar órdenes. - Suscribirse a comandos de otra
estación. - Leer telemetría de otros equipos. - Acceder a topics
administrativos. - Publicar en topics de wildcard.

El backend de control tendrá permisos de publicación de comandos y
suscripción a resultados/estado/telemetría. Las credenciales de backend
deben ser distintas de las credenciales de las estaciones.

------------------------------------------------------------------------

## 6. Formato de mensajes

Todos los mensajes deben tener un esquema versionado. Se recomienda JSON
durante la primera fase por facilidad de depuración; si el volumen de
datos o el ancho de banda lo exige, evaluar CBOR o Protocol Buffers más
adelante.

### 6.1 Ejemplo de comando

``` json
{
  "schema_version": 1,
  "message_type": "command",
  "command_id": "uuid",
  "session_id": "lde-session-id",
  "station_id": "station-001",
  "issued_at": "2026-11-10T15:00:00Z",
  "expires_at": "2026-11-10T15:00:10Z",
  "sequence": 1042,
  "operation": "relay.set",
  "parameters": {
    "channel": 3,
    "state": true
  }
}
```

Los identificadores `uuid` son valores ilustrativos. El backend debe
generar `command_id` único y un contador/secuencia monotónico por
estación o sesión.

### 6.2 Ejemplo de resultado

``` json
{
  "schema_version": 1,
  "message_type": "command_result",
  "command_id": "uuid",
  "session_id": "lde-session-id",
  "station_id": "station-001",
  "sequence": 1042,
  "status": "completed",
  "completed_at": "2026-11-10T15:00:01Z",
  "result": {
    "channel": 3,
    "state": true
  },
  "error": null
}
```

### 6.3 Reglas obligatorias de procesamiento

-   Validar `schema_version`, `message_type`, `station_id`,
    `command_id`, `operation` y parámetros.
-   Rechazar operaciones que no estén en una lista permitida.
-   Rechazar comandos caducados.
-   Rechazar secuencias antiguas o repetidas.
-   Implementar idempotencia por `command_id`: un reintento no debe
    ejecutar dos veces una operación no idempotente.
-   Limitar tamaño de payload y frecuencia de mensajes.
-   No aceptar parámetros arbitrarios que puedan convertirse en
    instrucciones de bajo nivel sin validación.
-   No confiar en la hora del dispositivo como única defensa contra
    replay; usar secuencia, expiración y estado de sesión del servidor.
-   El firmware debe devolver un resultado explícito, incluso cuando la
    orden se rechace.

------------------------------------------------------------------------

## 7. Relación entre sesión LDE y estación física

El navegador nunca debe elegir libremente una estación y enviarle
comandos sin autorización del backend.

Flujo recomendado:

1.  El usuario obtiene una sesión válida en LDE.
2.  `labdiscoverylib` activa el contexto de sesión y ejecuta `on_start`.
3.  El backend comprueba que el usuario puede utilizar el laboratorio.
4.  LDE gestiona la reserva lógica del experimento. El adaptador REMELEC
    selecciona de forma atómica una estación física conectada y libre
    dentro del pool configurado para ese experimento.
5.  El backend crea un vínculo `session_id ↔ station_id` con un
    identificador de generación/fencing token.
6.  El frontend envía acciones a una API del laboratorio protegida por
    sesión activa.
7.  El backend valida sesión, propiedad del equipo, permiso de operación
    y parámetros.
8.  El backend publica el comando MQTT.
9.  El STM32 valida el comando y lo ejecuta.
10. El STM32 publica el resultado; el backend actualiza la interfaz
    mediante HTTP polling o WebSocket.
11. Al finalizar o expirar la sesión, el backend revoca la asignación y
    ordena un estado seguro.

### 7.1 Exclusividad y concurrencia

Una estación no puede estar asignada a dos sesiones simultáneamente. La
versión actual del cliente de recursos de LDE no incluye en la solicitud
de inicio el identificador del recurso físico que el worker seleccionó;
por tanto, `labdiscoverylib` no puede mapear directamente esa selección
a un `station_id`. LDE seguirá siendo la autoridad de la reserva y cola
lógicas del experimento; el adaptador será la autoridad de la asignación
física dentro del pool configurado para ese experimento. Esa asignación
se hará atómicamente con un lease y fencing token en Redis compartido.
No se deben duplicar recursos en LDE esperando que el laboratorio
identifique cuál fue seleccionado: el protocolo actual no transmite ese
dato.

La asignación debe ser atómica en la base de datos o mecanismo de
coordinación utilizado. No basta con consultar `available=true` y
actualizarlo después: dos peticiones concurrentes podrían adquirir el
mismo equipo.

Utilizar: - Adquisición atómica del lease de estación en Redis. - Un
fencing token/generation creciente al asignar la estación y verificación
en cada comando. - Heartbeat para renovar el registro de sesión. - El
lease físico no expira automáticamente: solo se libera tras confirmar
el estado seguro. Si expira el registro de sesión o el adaptador cae, el
lease huérfano bloquea la estación y debe quedar en cuarentena hasta su
reconciliación explícita. - Idempotencia en operaciones de reserva y
liberación.

LDE utiliza Redis para parte de su estado de sesiones/planificación. Su
documentación/repo advierte que el estado de producción debe ser
persistente y que, ante pérdida o incertidumbre del estado, no debe
asumirse que el hardware está libre. Configurar persistencia Redis (por
ejemplo AOF) y política `noeviction`, y definir un procedimiento de
recuperación que bloquee nuevas asignaciones hasta reconciliar el estado
real de los equipos.

### 7.2 `on_start` y `on_dispose`

`on_start`: - Validar disponibilidad. - Adquirir la estación. - Crear el
vínculo de sesión. - Verificar que el equipo está conectado y en estado
seguro. - Inicializar recursos de la sesión. - Si falla cualquier paso,
revertir la reserva y no dejar la sesión parcialmente activa.

`on_dispose`: - Invalidar primero la autorización de la sesión. -
Cancelar o invalidar comandos pendientes. - Solicitar al STM32 el estado
seguro definido para el experimento. - Esperar confirmación con timeout
limitado. - Liberar la estación solo cuando el estado físico se haya
reconciliado o se haya aplicado una política explícita de cuarentena. -
Registrar la causa y el resultado.

No liberar automáticamente una estación solo porque el cliente web se
desconecte. Debe contemplarse el cierre normal, timeout, caída del
backend, caída del broker y pérdida de conectividad con el STM32.

------------------------------------------------------------------------

## 8. Seguridad de dispositivos y ciclo de vida de claves y certificados

### 8.1 Identidad individual

Cada estación debe tener:

-   `station_id` único e inmutable a nivel lógico.
-   **Clave de estación K** de 256 bits, única. De ella se derivan la
    PSK de TLS y la contraseña del modo `plain`; con ella se firman los
    mensajes.
-   En modo `cert`, además: certificado cliente individual, con clave
    privada única generada dentro del ATECC608B, emitido por una CA de
    dispositivos controlada por REMELEC.
-   Registro de estado: pendiente, activa o revocada. Se guardan también
    la generación de la clave, su huella, el modo de seguridad, el
    origen de la clave (elemento seguro o flash) y, en modo `cert`, la
    huella y la caducidad del certificado.

No compartir la misma clave ni el mismo certificado entre placas.

### 8.2 Aprovisionamiento

1.  Fabricación de la placa y programación del firmware por SWD.
2.  En el servidor, `scripts/provision_station.py <station_id>` genera
    K. La guarda en los secretos del adaptador (`station_keys.json`) y
    del broker (entrada del `psk_file`; contraseña en modo `plain`), y
    escribe los comandos de consola para la estación en un fichero de
    modo 600. La pantalla solo muestra la huella de K.
3.  En la consola USB de la estación: `NET:ID`, `NET:KEY` (escribe K en
    el ATECC608B si está montado; si no, en la flash), `NET:SEC psk`,
    la red y el broker, `CAL:SAVE` y `SYS:RESET`. `NET:KEY?` debe
    mostrar la misma huella; después se borra el fichero.
4.  Solo en modo `cert`: la estación genera su par de claves en el
    ATECC608B y entrega su CSR por consola; la CA de dispositivos,
    fuera de línea, la firma; se cargan el certificado y la CA del
    servidor, y se registra su huella.
5.  Protección de lectura de la flash (RDP nivel 1).
6.  Registro de la estación (`station_id`, generación y huella de la
    clave, modo, modelo, firmware, estado) y generación de la ACL.
7.  Prueba de conexión y sesión de mantenimiento antes de ponerla en
    servicio.

**Elemento seguro.** Decidido en la v2.0: ATECC608B en la ACQ, en un
bus I²C propio y local (requisitos en
[hardware/README.md](../hardware/README.md#secure-element-acq)).

-   K se guarda en un slot de lectura cifrada. El firmware la lee a RAM
    al arrancar, porque la firma de cada mensaje y la PSK se calculan
    en el STM32.
-   La clave privada del modo `cert` no sale nunca del chip.
-   Sin el chip (NUCLEO, placas anteriores), K queda en la flash. La
    estación lo informa en su estado (`firmware.key_source`), y el
    riesgo se limita con RDP, rotación y revocación.

### 8.3 Revocación y renovación

Debe existir una operación administrativa para:

-   Revocar una estación perdida o comprometida: se retira su clave de
    los secretos del adaptador y del `psk_file`, y su certificado en la
    CRL si está en modo `cert`. El adaptador descarta sus mensajes y el
    broker la rechaza en su siguiente conexión.
-   Rotar su clave: `provision_station.py --rotate` genera una nueva
    generación y se repite el paso 3 del aprovisionamiento.
-   Renovar certificados antes de su expiración (modo `cert`).
-   Sustituir una placa manteniendo trazabilidad.
-   Reiniciar la protección contra repetición de una estación (tras
    perder su contador de arranques) solo después de comprobarla
    físicamente, con una llamada de administración auditada.
-   Registrar quién autorizó cada alta, rotación, renovación o
    revocación.

El cambio de modo de seguridad se hace solo en la consola local de la
estación y en su entrada del registro, nunca por el protocolo. Si el
handshake falla en modo `cert`, la estación no baja sola a `psk`.

No utilizar certificados autofirmados sin una política de confianza
gestionada. En modo `cert`, no desactivar la validación del certificado
del servidor en el STM32.

### 8.4 Secretos

-   No incluir claves privadas, contraseñas ni certificados de
    producción en Git.
-   No incluir secretos en imágenes Docker.
-   Utilizar Docker secrets, variables protegidas o un gestor de
    secretos.
-   Separar CA de laboratorio, CA de producción y credenciales de
    backend.
-   Restringir acceso al material de CA; preferiblemente mantener la CA
    raíz fuera de línea y usar una CA intermedia emisora.
-   Las claves de estación (`station_keys.json`, `psk_file`) son
    secretos Docker de modo 600. Como la firma y la PSK son simétricas,
    el servidor conoce todas las claves: si se compromete, hay que
    rotar las de todas las estaciones. Es el precio de PSK frente a
    mTLS, aceptable a esta escala.
-   Los ficheros de aprovisionamiento con K en claro se borran tras
    usarse. K no se escribe en logs ni en terminales; solo su huella.

------------------------------------------------------------------------

## 9. Broker MQTT y despliegue Docker

Se puede utilizar Mosquitto o EMQX. La selección final debe considerar
la complejidad de ACL dinámicas, número de dispositivos, observabilidad
y administración.

**Recomendación inicial:** Mosquitto si el despliegue es pequeño y las
ACL estáticas por dispositivo son suficientes; EMQX si se prevé una
flota mayor, gestión centralizada de identidades y políticas más
dinámicas.

En la primera implementación, los componentes se desplegarán en el
mismo servidor físico como servicios hermanos de Docker Compose. No se
ejecutará Docker dentro del contenedor de LDE ni se añadirá un equipo en
la estación:

``` text
services:
    web, worker                 # LDE
    lab-app                     # Flask + labdiscoverylib (rc-simulator actual)
    remelec-adapter             # nuevo; API solo en red interna
    mqtt-broker                 # estaciones: TLS-PSK :8884 (y mTLS :8883 en modo cert);
                                # adaptador: mTLS :8883 en la red Docker
    redis, mariadb, mongo       # datos existentes
    caddy                       # HTTPS del sitio web
```

`lab-app` seguirá siendo el recurso que LDE contacta mediante su URL y
credenciales configuradas. La aplicación llamará al adaptador por la red
Docker `adapter_api`, marcada como `internal` y compartida solo por esos
dos servicios. El adaptador no tendrá puertos publicados en el host; se
conectará a Redis y al broker por la red de servicios predeterminada. El
broker publicará el listener de estaciones solo en `STATION_LISTEN_IP`,
la dirección del túnel WireGuard o de la interfaz del laboratorio. El
listener del adaptador no se publica fuera de Docker. La administración
del broker permanece privada.

Caddy seguirá terminando HTTPS para la web. No se utilizará como proxy
HTTP para MQTT: el listener de estaciones se publica directamente en el
puerto TCP del broker, con TLS (PSK o certificado) y ACL.

El broker debe:

-   Tener un listener TLS-PSK para las estaciones (8884), con el
    `psk_file` generado desde el registro, y la identidad PSK como
    usuario MQTT.
-   Tener un listener mTLS (8883) para el adaptador y para las
    estaciones en modo `cert`: exigir certificado de cliente, validar la
    CA de clientes, cargar la CRL y mapear el CN a usuario MQTT.
-   Aplicar ACL de topics por usuario.
-   No tener listener sin cifrar en producción. El listener 1883 con
    contraseña del protocolo v1.1 (modo `plain`) solo existe en
    desarrollo y hasta que estén F17 y B5.
-   No exponer la interfaz de administración a Internet.
-   Registrar eventos de conexión, desconexión, autenticación y
    autorización.
-   Limitar conexiones, tamaño de mensajes, frecuencia y colas.
-   Configurar persistencia si se requiere entrega tras reinicio. Aun
    así, la seguridad del control no puede depender solo de mensajes
    retenidos.

El adaptador, además del broker, verifica la firma de cada mensaje de
estación y la protección contra repetición. Descarta lo que no pasa y lo
cuenta por estación.

El backend debe conectarse al broker por una red Docker privada cuando
esté en el mismo host. No publicar Redis ni la base de datos en
Internet. La API web pública y el broker de hardware son superficies
distintas y deben tener reglas de firewall diferentes.

### 9.1 QoS y mensajes retenidos

-   QoS 0: apropiado para telemetría de alta frecuencia no crítica si se
    tolera pérdida.
-   QoS 1: apropiado para comandos/resultados con `command_id`,
    expiración e idempotencia.
-   QoS 2: no debe considerarse automáticamente más seguro ni garantiza
    que una acción física se ejecute exactamente una vez ante fallos de
    aplicación.
-   No usar retained messages para órdenes de actuación. Un comando
    antiguo no debe ejecutarse cuando un equipo se reconecta.
-   Se puede utilizar retained para un estado descriptivo cuidadosamente
    diseñado, no como mecanismo de mando.

MQTT QoS no sustituye el control de duplicados ni la lógica de seguridad
del firmware.

------------------------------------------------------------------------

## 10. Seguridad funcional del firmware

El firmware debe tratar cualquier mensaje recibido como una solicitud no
confiable, aunque haya pasado autenticación TLS.

Requisitos: - Lista cerrada de operaciones válidas. - Validación de
rangos, límites eléctricos y estados permitidos. - Interlocks locales
independientes del servidor. - Estado seguro al arrancar. - Estado
seguro ante pérdida de conexión, expiración de sesión o watchdog. - No
ejecutar comandos con sesión/fencing token inválido. - No permitir que
una orden remota anule protecciones físicas. - Registro de errores y
resultado de cada comando. - Firmware actualizado y versión reportada en
`status`.

**La seguridad de red no sustituye a las protecciones eléctricas y de
hardware.** Los límites de corriente, tensión, temperatura,
enclavamientos y desconexión deben implementarse localmente.

------------------------------------------------------------------------

## 11. WebSocket: solo para la interfaz de usuario

Si el laboratorio necesita visualizar medidas en tiempo real, se puede
utilizar Flask-SocketIO entre navegador y backend.

Flujo: 1. El STM32 publica telemetría por MQTT. 2. El backend valida,
normaliza y almacena/redistribuye el dato. 3. El backend emite un evento
Socket.IO a la sesión autorizada. 4. El navegador actualiza gráficas y
controles.

No conectar el navegador directamente al broker MQTT en la primera
versión. Así se evita distribuir credenciales MQTT al usuario, exponer
topics de dispositivos y duplicar la lógica de autorización.

Cada evento WebSocket que genere una acción debe comprobar sesión
activa, propiedad de la estación y permiso de operación. También debe
desconectarse o quedar inhabilitado al expirar la sesión.

------------------------------------------------------------------------

## 12. Requisitos de observabilidad y auditoría

Registrar al menos: - Alta, baja, rotación de clave y revocación de
estaciones. - `station_id`, generación y huella de la clave, modo de
seguridad y, en modo `cert`, identidad del certificado. - Conexiones
MQTT y fallos de autenticación. - Mensajes descartados por firma
inválida o por repetición, por estación. - Reinicios de la protección
contra repetición, con quién los hizo. - Sesiones LDE y estación asignada. - Usuario, sesión,
estación y operación de cada comando. - `command_id`, secuencia, fecha
de envío y resultado. - Comandos rechazados, expirados o duplicados. -
Cambios de firmware. - Eventos de pérdida de conectividad y entrada en
estado seguro.

No almacenar claves privadas ni secretos en logs. Evitar incluir datos
personales innecesarios.

Métricas recomendadas: - Estaciones conectadas/desconectadas. - Último
heartbeat por estación. - Latencia comando-respuesta. - Tasa de
errores/reintentos. - Profundidad de colas. - Sesiones activas y equipos
en cuarentena. - Mensajes rechazados por firma o repetición. -
Estaciones fuera de `psk` o `cert`, o con la clave en flash en lugar del
elemento seguro. - Certificados próximos a expirar (modo `cert`).

------------------------------------------------------------------------

## 13. Plan de implementación por fases

### Fase 0 --- Verificación de LDE

-   Fijar versiones concretas de LDE y `labdiscoverylib`.
-   Desplegar el ejemplo mínimo de laboratorio.
-   Confirmar callbacks de inicio y fin.
-   Confirmar cómo se propagan `client_data` y `server_data`.
-   Confirmar autenticación de vistas y eventos Socket.IO.
-   Identificar qué componente gestiona el recurso físico y su
    exclusividad.

**Entregable:** laboratorio mínimo funcionando con una sesión LDE, sin
hardware real.

### Fase 1 --- Broker y cliente de prueba

-   Desplegar Mosquitto/EMQX en Docker.
-   Configurar el listener mTLS del adaptador y el listener TLS-PSK de
    las estaciones.
-   Crear CA de pruebas, claves de dos estaciones y, para el modo
    `cert`, sus certificados.
-   Configurar ACL separadas.
-   Probar publicación/suscripción con clientes de escritorio.
-   Verificar que station-001 no puede leer ni publicar en topics de
    station-002.

**Entregable:** broker seguro y pruebas automatizadas de
autenticación/ACL.

### Fase 2 --- REMELEC Adapter

-   Implementar el adaptador como servicio/contenedor independiente en
    el mismo host y stack Compose que LDE, la aplicación de laboratorio
    y el broker.
-   Mantener su API limitada a la red privada de Compose; no publicarla
    directamente en Internet.
-   Integrar `on_start` y `on_dispose`.
-   Implementar asignación exclusiva y fencing token.
-   Implementar API interna de comandos.
-   Implementar publicación MQTT y correlación de resultados.
-   Añadir expiración, idempotencia, timeout y auditoría.

**Entregable:** backend que controla una estación simulada desde una
sesión LDE.

### Fase 3 --- Firmware STM32 + W5500

-   Cliente MQTT propio y mbedTLS sobre los sockets del W5500.
-   Firma de cada mensaje y verificación de los comandos (protocolo
    v1.1).
-   Driver del ATECC608B: clave de estación por lectura cifrada,
    configuración de slots probada antes en una placa breakout (F16).
-   TLS-PSK (F17), obligatorio.
-   Modo `cert` detrás de `REMELEC_TLS_CERT` y `NET:SEC`: validar el
    certificado del servidor y presentar el certificado cliente con la
    clave en el ATECC608B (F18). Medirlo y decidir si queda activo
    (F19).
-   Implementar topics y esquemas versionados.
-   Implementar heartbeat, reconexión, secuencias e idempotencia.
-   Implementar estado seguro local.

**Entregable:** placa conectada por TLS-PSK, con mensajes firmados, y
controlada desde el backend; cifras y decisión del modo `cert`.

### Fase 4 --- Integración completa

-   Asociar una sesión LDE a una estación.
-   Enviar comando desde interfaz.
-   Ejecutar comando en STM32.
-   Recibir resultado y telemetría.
-   Finalizar sesión y verificar liberación segura.
-   Probar dos sesiones concurrentes intentando adquirir la misma
    estación.

**Entregable:** experimento remoto end-to-end.

### Fase 5 --- Pruebas de seguridad y resiliencia

-   PSK incorrecta o de una estación revocada.
-   Certificado cliente inválido/expirado/revocado (modo `cert`).
-   Certificado de servidor no confiable (modo `cert`).
-   Intento de forzar la bajada de `cert` a `psk` bloqueando el
    handshake.
-   Mensaje con firma inválida, en los dos sentidos.
-   Replay de un mensaje de estación (mismo `boot` y `msg`).
-   Replay de comando.
-   Comando duplicado.
-   Comando caducado.
-   Intento de acceso cruzado entre estaciones.
-   Caída del broker durante un experimento.
-   Caída del backend y reinicio del servidor.
-   Pérdida de conexión del STM32.
-   Expiración de sesión LDE con WebSocket abierto.
-   Reinicio del equipo durante una orden.
-   Pérdida o recuperación del estado Redis.

**Entregable:** informe de pruebas y criterios de aceptación.

------------------------------------------------------------------------

## 14. Criterios de aceptación

La implementación no se considerará lista hasta que:

-   [ ] Un navegador pueda utilizar el laboratorio sin VPN ni cliente
    adicional.
-   [ ] El STM32 se conecte desde la red de estaciones mediante conexión
    saliente, directamente o a través de la pasarela del laboratorio.
-   [ ] El broker rechace clientes sin PSK o certificado válido.
-   [ ] En modo `cert`, el STM32 rechace un certificado de servidor no
    confiable.
-   [ ] Cada estación tenga clave propia (y certificado propio en modo
    `cert`), guardada en el ATECC608B.
-   [ ] El adaptador descarte los mensajes de estación con firma
    inválida o repetidos, y la estación los comandos con firma
    inválida.
-   [ ] El broker de producción no tenga listener sin cifrar.
-   [ ] El modo `cert` se pueda activar y desactivar por estación sin
    cambiar el resto del sistema, y nunca baje solo a `psk`.
-   [ ] Una estación no pueda leer comandos ni telemetría de otra.
-   [ ] Un dispositivo no pueda publicar comandos.
-   [ ] El navegador no tenga credenciales MQTT.
-   [ ] El backend impida órdenes sin sesión LDE activa.
-   [ ] Una estación no pueda ser asignada a dos sesiones simultáneas.
-   [ ] Los comandos tengan expiración, secuencia e idempotencia.
-   [ ] Los comandos antiguos no se ejecuten al reconectar.
-   [ ] La pérdida de conexión provoque un estado seguro local.
-   [ ] El fin de sesión libere o ponga en cuarentena el recurso
    correctamente.
-   [ ] La pérdida de Redis no provoque asumir que todos los equipos
    están libres.
-   [ ] Los eventos de seguridad y control queden auditados.

------------------------------------------------------------------------

## 15. Decisiones que debe cerrar el desarrollador

Antes de implementar, documentar y justificar:

1.  Versión exacta de LDE y `labdiscoverylib`. **Cerrada:** LDE 0.6.0
    (T4.3).
2.  Broker: Mosquitto o EMQX. **Cerrada:** Mosquitto.
3.  Biblioteca TLS y MQTT del STM32, con prueba de memoria y rendimiento
    sobre W5500. **Cerrada en parte (v2.0):** cliente MQTT propio y
    mbedTLS. Quedan las cifras de F17 y F19.
4.  Algoritmos y versión TLS admitida. **Cerrada en parte (v2.0):**
    TLS-PSK por defecto y mTLS opcional. La suite PSK se elige en F17
    entre las que admiten mbedTLS y el broker (ECDHE-PSK con AES-128 o
    ChaCha20-Poly1305).
5.  CA, proceso de provisioning, renovación y revocación. **Cerrada
    (v2.0):** sección 8. La CA de dispositivos fuera de línea solo es
    necesaria para el modo `cert`.
6.  Esquema final de topics y payloads. **Cerrada:** protocolo de
    estación v1.1 (T4.2), con mensajes firmados.
7.  Política de estado seguro por tipo de experimento.
8.  Persistencia y recuperación del estado de sesiones/recursos.
9.  Si la telemetría se entrega por Socket.IO, polling o ambos.
10. Si se requiere acceso IP remoto adicional en el futuro. La
    arquitectura MQTT propuesta no proporciona una VPN ni acceso IP
    general al STM32. **Cerrada (v2.0):** la pasarela del laboratorio
    solo reenvía MQTT por WireGuard; nada más llega a las estaciones.
11. Si el modo `cert` queda activo en las estaciones. **Abierta:**
    depende de las medidas de F19.

------------------------------------------------------------------------

## 16. Referencias técnicas

### Fuentes primarias de LabsLand

1.  [Repositorio oficial
    LabDiscoveryEngine](https://github.com/labsland/labdiscoveryengine)\
    RLMS, instalación, documentación y referencias de laboratorios. El
    README advierte sobre la necesidad de persistencia del estado Redis
    de producción y recuperación segura.

2.  [Documentación
    LabDiscoveryEngine](https://developers.labsland.com/labdiscoveryengine/en/stable/)\
    Guía de instalación y configuración del RLMS.

3.  [Repositorio oficial
    labdiscoverylib](https://github.com/labsland/labdiscoverylib)\
    Biblioteca Python/Flask para laboratorios no gestionados; muestra
    `WebLab`, callbacks y `requires_active`.

4.  [Documentación
    labdiscoverylib](https://developers.labsland.com/labdiscoverylib/en/stable/)\
    Guía de usuario, tareas, WebSockets, HTTPS, sesiones y API.

5.  [FPGA Remote Lab de
    H-BRS](https://github.com/Andrea-Schwandt/LabDiscoverEngine-FPGA-Lab)\
    Ejemplo de laboratorio de referencia enlazado por el proyecto LDE.

6.  [Hardware
    LabDiscoveryCPNU](https://github.com/RTESdepartmentCPNU/LabDiscoveryCPNU)\
    Hardware y firmware del laboratorio Buck/Boost.

7.  [Aplicación web CPNU](https://github.com/vtinkerer/cnpu-remote-lab)\
    Aplicación web de referencia para el laboratorio Buck/Boost.

### Estándares y documentación de protocolos

8.  [MQTT --- OASIS Standard](https://mqtt.org/mqtt-specification/)\
    Especificación del protocolo MQTT.

9.  [Mosquitto documentation](https://mosquitto.org/documentation/)\
    Broker MQTT y configuración TLS/ACL.

10. [EMQX documentation](https://docs.emqx.com/)\
    Broker MQTT, autenticación, autorización y despliegue.

11. [WIZnet W5500](https://docs.wiznet.io/Product/Chip/Ethernet/W5500)\
    Documentación del controlador Ethernet y su interfaz de sockets.

12. [Mbed TLS](https://mbed-tls.readthedocs.io/)\
    Biblioteca TLS/criptográfica para sistemas embebidos.

13. [wolfSSL](https://www.wolfssl.com/documentation/)\
    Alternativa TLS para sistemas embebidos.

14. IETF RFC 4279 y RFC 5489\
    Suites TLS con clave precompartida y con ECDHE-PSK.

15. Microchip, *ATECC608B CryptoAuthentication Device*\
    Elemento seguro: configuración de slots, lectura cifrada, ECDSA
    P-256.

16. [WireGuard](https://www.wireguard.com/)\
    Túnel de la pasarela del laboratorio.

------------------------------------------------------------------------

## 17. Resumen ejecutivo para implementación

La arquitectura que debe desarrollar el equipo de software es:

-   **LDE + `labdiscoverylib`:** acceso de usuarios, sesiones y ciclo de
    vida del laboratorio.
-   **REMELEC Adapter:** contenedor hermano de LDE en el mismo servidor;
    API interna, autorización de operaciones y traducción de acciones a
    comandos hardware.
-   **Broker MQTT:** contenedor hermano en el mismo servidor; listener
    TLS-PSK para las estaciones (y mTLS para las que estén en modo
    `cert`), publicado solo hacia la red de estaciones, y conexión mTLS
    privada con el adaptador.
-   **STM32 + W5500 + ATECC608B:** cliente MQTT/TLS con clave propia
    guardada en el elemento seguro, que firma cada mensaje; TLS-PSK por
    defecto, mTLS conmutable; conexión saliente, sin VPN ni agente en la
    estación.
-   **Pasarela del laboratorio:** una por laboratorio, solo si el
    servidor está fuera; reenvía MQTT por WireGuard.
-   **Flask-SocketIO:** canal opcional para devolver telemetría y
    resultados al navegador.
-   **Redis persistente:** estado de sesiones/recursos, con recuperación
    segura.

**Principio fundamental:** LDE autoriza la sesión del usuario; el
backend REMELEC autoriza cada operación y firma cada comando; el broker
autentica y limita la identidad de cada estación; y el firmware
comprueba la firma y valida localmente cada comando antes de actuar.
Ninguna de estas capas sustituye a las demás.
