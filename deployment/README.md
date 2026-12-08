# Composición local REMELEC

`remelec.py` compone **Core 0.1.0** y Digital/RF 0.1.0 desde este monorepo.
Core es únicamente un registro de manifiestos con JWT: no se registran
automáticamente laboratorios ni se comparten sesiones, actividades o resultados.
Digital y RF siguen siendo aplicaciones standalone independientes, sin login.
Esto no sustituye ni modifica la instalación LDE existente.

## Requisitos y seguridad

- Python 3.10+, `pip install -r deployment/requirements.txt`, Docker y Docker
  Compose con `--wait` (probado con Compose 2.24.3).
- Imágenes **locales** explícitamente versionadas. Construir solo las que se
  usen, sin publicarlas:

  ```sh
  docker build -f core/Dockerfile -t remelec-core:0.1.0 .
  docker build -t remelec-digital-lab:0.1.0 labs/digital-lab
  docker build -t remelec-rf-lab:0.1.0 labs/rf-lab
  ```

- Proporcionar un archivo secreto Core de al menos 32 bytes, aleatorio,
  solo accesible al propietario. No se crea ni se imprime automáticamente.
  Por ejemplo, en un directorio privado **nuevo** fuera del repositorio:

  ```sh
  umask 077
  mkdir -p "$HOME/.local/share/remelec"
  (set -C; openssl rand -hex 48 > "$HOME/.local/share/remelec/core-key")
  ```

  El operador administra el emisor JWT y su clave; consultar
  [`core/SERVICE_AUTH.md`](../core/SERVICE_AUTH.md). El archivo se monta como
  secreto Compose, nunca en la imagen ni en la configuración generada; la
  ruta sí aparece en ella. HTTP solo es aceptable aquí por ser local.
- Todos los puertos publicados están fijados a `127.0.0.1` y cada servicio
  tiene su propia red Docker. No cambiar el binding, ni usar proxy, túnel,
  reenvío remoto o un host compartido/no fiable. Docker y otros procesos
  locales privilegiados pueden acceder a contenedores y volúmenes: aislamiento
  de red y validación de Host no equivalen a autenticación. Usar Docker y
  firewall que respeten el binding loopback. Las redes bridge permiten salida.
- RF necesita un `docker_peer` IPv4 privado explícito y un Host local literal.
  Se crea una red exclusiva `/24` cuya puerta de enlace es ese peer; elija una
  subred libre que no se solape con otras redes. Compruebe en los logs de RF
  que la conexión realmente llega desde ese peer: Docker Desktop/Linux pueden
  reenviar de formas diferentes. Si no coincide se rechazará con HTTP 403;
  no ampliar el acceso ni relajar el control. La comprobación de salud interna
  no verifica el acceso desde el host. Esto sigue sin ser autenticación.

## Crear y operar

Usar un directorio de instalación dedicado por proyecto, sin archivos `.env`
ni configuración Compose ajena. La CLI acepta `--file` **antes** del comando;
las rutas relativas del secreto se resuelven desde el archivo de instalación.
Solo el usuario de confianza debe poder editar ese directorio. Ejemplo:

```sh
mkdir -p mi-instalacion
python deployment/remelec.py --file mi-instalacion/remelec.yaml init escuela \
  --profile minimal --secret-file "$HOME/.local/share/remelec/core-key"
python deployment/remelec.py --file mi-instalacion/remelec.yaml add-lab digital
python deployment/remelec.py --file mi-instalacion/remelec.yaml add-lab rf --rf-peer 172.29.231.1
python deployment/remelec.py --file mi-instalacion/remelec.yaml list-labs
python deployment/remelec.py --file mi-instalacion/remelec.yaml validate
python deployment/remelec.py --file mi-instalacion/remelec.yaml build
docker compose -f mi-instalacion/compose.generated.json config --quiet
python deployment/remelec.py --file mi-instalacion/remelec.yaml config
python deployment/remelec.py --file mi-instalacion/remelec.yaml deploy
python deployment/remelec.py --file mi-instalacion/remelec.yaml status
python deployment/remelec.py --file mi-instalacion/remelec.yaml remove-lab digital
python deployment/remelec.py --file mi-instalacion/remelec.yaml update
```

Cambie el peer del ejemplo por el de una subred libre de su Docker. Puertos
predeterminados: Core 8000, Digital 8080 y RF 8086; `add-lab --port` permite
elegir otro, y Core se configura en YAML. `validate` verifica esquema, secreto,
manifiestos, versiones, compatibilidad, dependencias y puertos duplicados.
Docker informa si un puerto ya está ocupado en el host. `build` genera Compose;
no construye imágenes. `config` imprime esa configuración sin desplegar.

`remove-lab` solo cambia el estado deseado; `update` aplica el cambio y
retira el contenedor huérfano sin borrar volúmenes. Cada instalación tiene un
nombre de proyecto aleatorio persistido y volúmenes separados para Core,
Digital y RF. Nunca se ejecuta `down -v` ni se borran volúmenes en la CLI.
Mantenga una copia de seguridad consistente de los volúmenes y del secreto:
la CLI no hace backups ni migraciones y no garantiza reversibilidad de cambios
de esquema de datos. No cambie manualmente el identificador de proyecto.

`deploy` y `update` comprueban que las imágenes están disponibles localmente,
fijan sus IDs inmutables y ejecutan Compose sin pull. Esperan salud antes de
guardar el estado aplicado. Los contenedores se recrean para aplicar también
cambios en archivos de secreto externos; esto implica una interrupción.
Si falla una actualización, intentan restaurar el
Compose anterior con las mismas imágenes y volúmenes; el error indica también
si falló la restauración. Conserve las imágenes antiguas: si se eliminaron,
el rollback puede fallar. El secreto externo no se guarda ni se revierte: el
operador debe conservar y restaurar la versión anterior si rota la clave.
Un despliegue inicial fallido puede dejar
contenedores parciales; `status` lo indica. `status` falla si falta un servicio,
está parado/no saludable o si la configuración deseada difiere de la aplicada.
Comprueba también los IDs de imagen reales, las etiquetas de proyecto y
servicio y que exista exactamente un contenedor por servicio. No compara todas
las opciones reales del contenedor ni detecta necesariamente su sustitución por
otro con la misma imagen y etiquetas.
Para limpiar solo esos contenedores parciales sin borrar datos puede usar
`docker compose -f mi-instalacion/.remelec/candidate.json down --remove-orphans`;
revise antes que el archivo pertenece a esa instalación.
No ejecute operaciones simultáneas ni modifique los archivos de estado durante
una operación. La fijación de imagen no revierte datos ya escritos y no hay
garantía de recuperación ante apagón en medio de una operación.

## Perfiles y límites

Los perfiles [`minimal`, `analog`, `electronics`, `rf` y `full`](profiles/)
son combinaciones versionadas de estado deseado, no imágenes ni plataformas
alternativas. `init --profile rf --rf-peer ...` configura RF explícitamente.
**Analog sigue declarando compatibilidad Core desconocida**: `validate`,
`add-lab analog`, `build` y despliegue fallan explícitamente. Por tanto
`analog`, `electronics` y `full` son plantillas bloqueadas hasta validar
compatibilidad; se puede quitar Analog del estado deseado. No se altera ni se
afirma sustituir la integración LDE. Los perfiles fijan versiones lógicas; las
etiquetas Docker son mutables y la instalación de dependencias de las imágenes
usa rangos. Para reproducción binaria conserve y verifique las mismas imágenes
locales por ID y las copias de seguridad.

## Pruebas

```sh
python -m pytest -q deployment/tests
REMELEC_DOCKER_E2E=1 REMELEC_TEST_RF_PEER=172.29.231.1 \
  python -m pytest -q deployment/tests/test_docker_e2e.py
```

La prueba Docker necesita las tres imágenes locales y una subred `/24` libre;
crea un proyecto aleatorio, prueba autenticación, datos, retirada, reactivación
y rollback real, y elimina exclusivamente sus propios recursos y volúmenes.
La prueba de estado también crea y elimina una imagen local propia. Si Docker
falla durante la limpieza, compruebe y retire únicamente los recursos del
proyecto de prueba. Los archivos usan `tmp_path` gestionado por pytest; asegure
que su directorio temporal predeterminado está fuera del repositorio. Las
claves de prueba se eliminan al terminar cada prueba.
Pytest puede conservar los demás archivos temporales según su configuración.
No apunte `--basetemp` a un directorio existente: pytest lo elimina
recursivamente antes de ejecutar las pruebas. No limpie directorios ajenos.
