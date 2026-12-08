# Analog Lab desde una imagen

El overlay `analog-image.yaml` reemplaza únicamente el `build` de
`remelec-lab` por `REMELEC_ANALOG_IMAGE`. La imagen debe existir localmente:
`pull_policy: never` evita descargarla o construirla implícitamente. El resto
de servicios, redes, volúmenes y healthchecks siguen en los Compose de la
raíz. Se requiere Docker Compose v2.24 o posterior para `!reset`.

## Preparación y arranque

Construye la imagen desde el directorio independiente del laboratorio y usa
una etiqueta distinta para cada versión. No publiques ni sobrescribas una
etiqueta que se necesite para rollback:

```sh
docker build -t remelec-analog:release-1 labs/analog-lab
export REMELEC_ANALOG_IMAGE=remelec-analog:release-1

scripts/sync-labs.sh -f compose.yaml -f compose.production.yaml \
  -f deployment/compose/analog-image.yaml
docker compose -f compose.yaml -f compose.production.yaml \
  -f deployment/compose/analog-image.yaml up -d --wait
```

La configuración y los secretos de `.env` se preparan como en el
[README principal](../../README.md). Para el perfil MQTT añade
`-f compose.hardware.yaml` **antes** del overlay de imagen y pasa `--hardware`
a `sync-labs.sh`. Ese perfil no se necesita para simulación. El overlay no
publica imágenes ni modifica el registro de contenedores.

El laboratorio responde a `/api/v1/health` para liveness y su healthcheck de
Compose consulta `/health`. `/health/sim` verifica ngspice; `/health/slot/N`
depende del adaptador de estaciones. En producción, Caddy sirve el laboratorio
bajo `/lab/` y sus estáticos desde el volumen compartido.

## Actualización y rollback

1. Antes de actualizar, termina las sesiones y confirma un estado seguro de
   las estaciones; conserva la referencia de la imagen anterior y una copia
   de seguridad comprobada de los datos. No cambies el esquema de datos sin
   un plan de migración y restauración compatible.
2. Construye o carga localmente la imagen nueva con otra etiqueta. Si cambian
   los exports, revisa su compatibilidad y sincroniza LDE con esa imagen.
3. Selecciona la imagen y recrea solo el laboratorio:

   ```sh
   export REMELEC_ANALOG_IMAGE=remelec-analog:release-2
   docker compose -f compose.yaml -f compose.production.yaml \
     -f deployment/compose/analog-image.yaml up -d --no-deps --wait remelec-lab
   ```

4. Comprueba el healthcheck, el acceso a través de Caddy y el flujo de
   laboratorio. Para volver a la imagen anterior, selecciona su etiqueta y
   repite el comando del paso 3. Esto no revierte migraciones de datos ni
   cambios de credenciales; restaura una copia compatible cuando sea necesario.

No uses `down -v`: Redis, MongoDB, MariaDB y los estáticos usan volúmenes
persistentes. El publicador de estáticos conserva hasta dos builds anteriores;
esto no sustituye una copia de seguridad.

## Credenciales

LDE y el laboratorio siguen usando la autenticación existente de
labdiscoverylib; la API del registro de Core tiene sus propios tokens y no la
reemplaza. Los tokens del adaptador y de administración son secretos distintos
y se leen al iniciar los procesos: no se recargan automáticamente.

Para rotarlos, programa una ventana sin sesiones, guarda los secretos anteriores
de forma segura y reemplaza los archivos de secretos correspondientes con
valores nuevos y distintos. Recrea **ambos**, adaptador y laboratorio, con el
perfil de hardware para que vuelvan a leerlos; comprueba el healthcheck y la
autenticación antes de admitir reservas. Si falla, restaura ambos secretos
anteriores y recrea ambos servicios. No muestres los tokens en comandos, logs o
documentación, ni los incluyas en imágenes. Las pruebas con estación física
siguen pendientes.

Al cambiar `REMELEC_LAB_PASSWORD`, también hay que regenerar la configuración
de LDE mediante `sync-labs.sh` y recrear el laboratorio durante una ventana de
mantenimiento; los dos extremos deben recibir la misma credencial. La rotación
de tokens firmados de Core tiene sus propias
[limitaciones](../../core/SERVICE_AUTH.md).
