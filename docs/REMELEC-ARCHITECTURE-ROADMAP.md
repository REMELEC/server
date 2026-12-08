# REMELEC — Arquitectura modular, refactorización y hoja de ruta de desarrollo

**Proyecto:** REMELEC — Laboratorio Remoto de Electrónica Abierto y de Bajo Coste  
**Documento:** Especificación de arquitectura y plan de refactorización  
**Versión:** 1.0  
**Estado:** Documento de referencia para el desarrollo  
**Estrategia inicial:** Monorepo modular con extracción futura de laboratorios independientes

---

# 1. Visión general

## 1.1. Objetivo del proyecto

REMELEC debe evolucionar desde una implementación centrada en un laboratorio remoto de electrónica analógica hacia una **plataforma abierta, modular y extensible para construir, desplegar y gestionar laboratorios remotos especializados**.

La plataforma debe permitir incorporar distintos laboratorios, desarrollados de manera independiente, que compartan una infraestructura común de gestión, acceso, sesiones, recursos, usuarios y comunicación con hardware.

Los primeros laboratorios que se desarrollarán serán:

1. **Analog Lab:** electrónica analógica, circuitos, simulación SPICE e instrumentación.
2. **Digital Lab:** electrónica digital, lógica combinacional y secuencial, circuitos integrados y sistemas digitales.
3. **RF Lab:** radiofrecuencia, circuitos de RF, propagación, antenas y caracterización de sistemas.

La arquitectura debe permitir incorporar nuevos laboratorios en el futuro sin modificar el núcleo de REMELEC.

## 1.2. Principios fundamentales

El desarrollo seguirá estos principios:

- **Modularidad:** cada laboratorio tendrá una implementación funcionalmente independiente.
- **Separación de responsabilidades:** la plataforma no debe contener lógica específica de cada laboratorio.
- **Standalone first:** cada laboratorio debe poder ejecutarse y probarse localmente sin desplegar toda la infraestructura de REMELEC.
- **Integración mediante contratos:** los laboratorios se comunicarán con la plataforma mediante interfaces y APIs documentadas.
- **Despliegue componible:** una instalación de REMELEC podrá incorporar los laboratorios que necesite.
- **Hardware agnóstico:** la lógica de los laboratorios no debe depender de una implementación concreta de hardware.
- **Open source:** los componentes deben poder desarrollarse, distribuirse y reutilizarse independientemente.
- **Escalabilidad:** la arquitectura debe permitir desplegar servicios de laboratorio de manera independiente cuando sea necesario.
- **Portabilidad:** los contenidos docentes, prácticas y configuraciones deben poder trasladarse entre instalaciones.
- **Versionado:** los laboratorios y sus interfaces deben disponer de versiones explícitas y compatibilidad definida.

## 1.3. Decisión arquitectónica inicial

Durante la primera etapa se mantendrá un único repositorio:

`REMELEC/server`

No se crearán todavía repositorios independientes para cada laboratorio.

Sin embargo, la estructura interna del repositorio se organizará desde el principio como si cada laboratorio fuese un proyecto independiente.

Esto permitirá:

- Desarrollar cada laboratorio sin depender del resto.
- Ejecutar sus pruebas de forma aislada.
- Definir dependencias y configuraciones propias.
- Evitar dependencias cruzadas entre laboratorios.
- Extraer posteriormente cada carpeta a su propio repositorio Git.
- Mantener un proceso de extracción sin grandes modificaciones del código.

**Regla de diseño:** el hecho de compartir repositorio durante la primera etapa no debe implicar compartir arquitectura, dependencias o lógica de negocio.

---

# 2. Arquitectura general

## 2.1. Separación en capas

La arquitectura se dividirá en cuatro capas conceptuales.

### Capa 1. REMELEC Core

Contiene los servicios comunes de la plataforma.

Responsabilidades:

- Gestión de usuarios.
- Autenticación y autorización.
- Gestión de roles y permisos.
- Gestión de sesiones.
- Reservas y disponibilidad de recursos.
- Gestión de laboratorios instalados.
- Registro de actividad y auditoría.
- Gestión de resultados.
- Gestión de estaciones físicas.
- API común.
- Integración con plataformas educativas.
- Configuración global.
- Monitorización y estado de los servicios.

El núcleo no debe contener código específico de electrónica analógica, digital o radiofrecuencia.

### Capa 2. Laboratorios

Cada laboratorio contiene su propia lógica de dominio, interfaz y funcionalidades.

Laboratorios iniciales:

- `analog-lab`
- `digital-lab`
- `rf-lab`

Cada laboratorio debe disponer de:

- Núcleo funcional independiente.
- Aplicación web.
- API propia cuando sea necesaria.
- Contenidos y prácticas.
- Catálogo de componentes o recursos.
- Herramientas de simulación.
- Adaptadores de hardware.
- Pruebas automatizadas.
- Documentación.
- Manifiesto de integración con REMELEC.

### Capa 3. Adaptadores e integración

Esta capa permite conectar los laboratorios con servicios externos y con el hardware.

Incluye:

- Adaptador de plataforma REMELEC.
- Adaptador standalone.
- Adaptadores de hardware.
- Adaptadores de simuladores.
- Integración MQTT.
- Integración con sistemas externos.
- Interfaces de almacenamiento.
- Integración con plataformas docentes.

### Capa 4. Infraestructura

Servicios técnicos compartidos:

- Docker Compose.
- Caddy.
- Redis.
- MariaDB.
- MongoDB, si sigue siendo necesario.
- MQTT.
- Almacenamiento persistente.
- Monitorización.
- Copias de seguridad.
- Gestión de certificados y TLS.

No todos los laboratorios necesitarán todos los servicios. Las dependencias deben declararse y habilitarse únicamente cuando sean necesarias.

## 2.2. Diagrama conceptual

```mermaid
flowchart TB
    U[Usuarios] --> WEB[Interfaz REMELEC]
    WEB --> CORE[REMELEC Core]

    CORE --> AUTH[Autenticación]
    CORE --> SESSION[Sesiones y reservas]
    CORE --> REG[Registro de actividad]
    CORE --> REGISTRY[Registro de laboratorios]

    CORE --> API[Contratos de integración]

    API --> ANALOG[Analog Lab]
    API --> DIGITAL[Digital Lab]
    API --> RF[RF Lab]

    ANALOG --> SIMA[Simulación SPICE]
    ANALOG --> HA[Adaptador de hardware]

    DIGITAL --> SIMD[Simulación digital]
    DIGITAL --> HD[Adaptador de hardware]

    RF --> SIMRF[Simulación RF]
    RF --> HRF[Adaptador de hardware]

    HA --> MQTT[MQTT]
    HD --> MQTT
    HRF --> MQTT

    MQTT --> STATIONS[Estaciones físicas]

    CORE --> INFRA[Servicios compartidos]
    INFRA --> DB[(Persistencia)]
    INFRA --> REDIS[(Redis)]
```

---

# 3. Estructura del repositorio inicial

## 3.1. Organización propuesta

El repositorio `server` debe evolucionar hacia la siguiente estructura:

```text
server/
│
├── core/
│   ├── remelec/
│   │   ├── api/
│   │   ├── auth/
│   │   ├── users/
│   │   ├── permissions/
│   │   ├── sessions/
│   │   ├── reservations/
│   │   ├── activity/
│   │   ├── resources/
│   │   ├── laboratories/
│   │   ├── stations/
│   │   ├── integrations/
│   │   └── config/
│   │
│   └── tests/
│
├── labs/
│   │
│   ├── analog-lab/
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── manifest/
│   │   │   └── lab.json
│   │   ├── src/
│   │   │   └── analog_lab/
│   │   │       ├── core/
│   │   │       ├── application/
│   │   │       ├── api/
│   │   │       ├── web/
│   │   │       ├── simulation/
│   │   │       ├── validation/
│   │   │       ├── stations/
│   │   │       └── platform/
│   │   ├── frontend/
│   │   ├── components/
│   │   ├── practices/
│   │   ├── adapters/
│   │   ├── tests/
│   │   └── docs/
│   │
│   ├── digital-lab/
│   │   ├── pyproject.toml
│   │   ├── README.md
│   │   ├── manifest/
│   │   │   └── lab.json
│   │   ├── src/
│   │   │   └── digital_lab/
│   │   │       ├── core/
│   │   │       ├── application/
│   │   │       ├── api/
│   │   │       ├── web/
│   │   │       ├── simulation/
│   │   │       ├── validation/
│   │   │       ├── stations/
│   │   │       └── platform/
│   │   ├── frontend/
│   │   ├── components/
│   │   ├── practices/
│   │   ├── adapters/
│   │   ├── tests/
│   │   └── docs/
│   │
│   └── rf-lab/
│       ├── pyproject.toml
│       ├── README.md
│       ├── manifest/
│       │   └── lab.json
│       ├── src/
│       │   └── rf_lab/
│       │       ├── core/
│       │       ├── application/
│       │       ├── api/
│       │       ├── web/
│       │       ├── simulation/
│       │       ├── validation/
│       │       ├── stations/
│       │       └── platform/
│       ├── frontend/
│       ├── components/
│       ├── practices/
│       ├── adapters/
│       ├── tests/
│       └── docs/
│
├── shared/
│   ├── contracts/
│   ├── schemas/
│   ├── events/
│   ├── testing/
│   └── ui/
│
├── adapters/
│   ├── hardware/
│   ├── mqtt/
│   └── platform/
│
├── deployment/
│   ├── compose/
│   ├── profiles/
│   ├── config/
│   ├── scripts/
│   └── templates/
│
├── docs/
│   ├── architecture/
│   ├── development/
│   ├── deployment/
│   ├── integration/
│   └── decisions/
│
├── scripts/
├── tests/
├── compose.yaml
├── remelec.yaml
├── pyproject.toml
└── README.md
```

Esta estructura es orientativa. Durante la refactorización se debe conservar el código existente y trasladarlo progresivamente, evitando reorganizaciones masivas que dificulten identificar regresiones.

## 3.2. Límites entre carpetas

### `core/`

Contiene exclusivamente las funcionalidades comunes de REMELEC.

No debe importar directamente:

- `analog_lab`
- `digital_lab`
- `rf_lab`

La comunicación con los laboratorios se realizará mediante contratos.

### `labs/`

Cada carpeta debe poder evolucionar hacia un repositorio independiente.

No debe existir una dependencia de un laboratorio hacia otro.

Por ejemplo:

- Analog Lab no debe importar código de Digital Lab.
- Digital Lab no debe depender de Analog Lab.
- RF Lab no debe depender de los otros dos.

Los componentes realmente compartidos deberán trasladarse a `shared/` o publicarse como paquetes independientes cuando exista una necesidad real.

### `shared/`

Contendrá únicamente elementos comunes y estables.

No debe convertirse en un cajón de sastre.

Su contenido debe limitarse inicialmente a:

- Contratos de integración.
- Esquemas de datos compartidos.
- Definiciones de eventos.
- Utilidades de testing.
- Componentes visuales realmente compartidos.

### `deployment/`

Contendrá la composición de las instalaciones.

No debe contener lógica funcional de los laboratorios.

---

# 4. REMELEC Core: plataforma común

## 4.1. Responsabilidades

REMELEC Core debe ser responsable de:

| Subsistema | Responsabilidad |
|---|---|
| Identity | Usuarios y autenticación |
| Authorization | Roles y permisos |
| Sessions | Sesiones de trabajo |
| Reservations | Reservas de estaciones |
| Activity | Registro de actividad |
| Results | Resultados y entregas |
| Laboratories | Registro de módulos |
| Resources | Recursos compartidos |
| Stations | Inventario y disponibilidad |
| Integrations | Sistemas externos |
| Configuration | Configuración global |

## 4.2. Principio de independencia

REMELEC Core no debe conocer cómo se representa un circuito electrónico, cómo se valida una tabla de verdad o cómo se calcula un parámetro de radiofrecuencia.

Solo debe conocer conceptos generales:

- Laboratorio.
- Recurso.
- Sesión.
- Usuario.
- Actividad.
- Resultado.
- Estación.
- Reserva.

Cada laboratorio definirá sus propios conceptos específicos.

## 4.3. Persistencia

La arquitectura debe evitar que cada laboratorio cree una infraestructura de base de datos innecesaria.

Se distinguirán:

**Datos comunes:**

- Usuarios.
- Roles.
- Sesiones.
- Reservas.
- Identificadores de laboratorios.
- Actividad y auditoría.
- Referencias a resultados.

**Datos propios de cada laboratorio:**

- Configuración de circuitos.
- Netlists.
- Tablas de verdad.
- Configuración de antenas.
- Resultados específicos.
- Historial de simulaciones.
- Configuración de instrumentos.

Los datos propios deberán tener un espacio de nombres o esquema bien delimitado.

La elección entre base de datos compartida, esquemas independientes o almacenamiento propio se tomará según los requisitos de aislamiento y migración. No se debe imponer una base de datos adicional por laboratorio si no está justificada.

---

# 5. Contratos de integración

## 5.1. Objetivo

Los laboratorios deben comunicarse con REMELEC sin depender de su implementación interna.

Se establecerá una interfaz común denominada conceptualmente `LabPlatformAdapter`.

Esta interfaz tendrá implementaciones distintas:

- `StandalonePlatformAdapter`
- `RemelecPlatformAdapter`

## 5.2. Funcionalidades mínimas

La interfaz debe permitir:

```python
class LabPlatformAdapter:

    def get_current_user(self):
        ...

    def get_session(self, session_id):
        ...

    def create_session(self, laboratory_id, resource_id):
        ...

    def get_practice(self, practice_id):
        ...

    def log_activity(self, session_id, event):
        ...

    def submit_result(self, session_id, result):
        ...

    def get_hardware_status(self, station_id):
        ...

    def get_configuration(self):
        ...
```

El código es una propuesta de contrato, no una API ya implementada.

Se deberán definir:

- Tipos de entrada.
- Tipos de salida.
- Errores.
- Autenticación.
- Identificadores.
- Versionado.
- Reglas de compatibilidad.

## 5.3. Modo standalone

En modo standalone:

- El usuario podrá acceder a una instancia local.
- Las sesiones serán locales.
- Se utilizará un usuario de desarrollo o autenticación local.
- Las prácticas se cargarán desde el propio laboratorio.
- Los resultados podrán almacenarse localmente.
- Las estaciones físicas podrán sustituirse por simuladores.

El almacenamiento local podrá utilizar SQLite en las primeras etapas, siempre que la aplicación no dependa de características exclusivas de ese motor.

## 5.4. Modo REMELEC

En modo REMELEC:

- La autenticación será delegada a REMELEC.
- Las sesiones estarán vinculadas a la plataforma.
- Los resultados podrán registrarse en REMELEC.
- La actividad se notificará mediante el contrato definido.
- El laboratorio consultará el estado de las estaciones a través del adaptador.
- La interfaz se integrará en la navegación general.

## 5.5. Contrato HTTP

Cuando un laboratorio se ejecute como servicio independiente, se utilizará una API HTTP versionada.

Ejemplo de rutas:

```text
/api/v1/health
/api/v1/manifest
/api/v1/sessions
/api/v1/sessions/{id}
/api/v1/sessions/{id}/events
/api/v1/sessions/{id}/results
/api/v1/stations
/api/v1/stations/{id}/status
```

No todas las rutas tienen que implementarse en todos los laboratorios.

El contrato debe especificar claramente qué operaciones son responsabilidad del laboratorio y cuáles pertenecen al núcleo de REMELEC.

## 5.6. Autenticación entre servicios

No se deben compartir contraseñas de usuarios entre servicios.

Se establecerá un mecanismo de identidad entre REMELEC y los laboratorios, preferiblemente mediante tokens firmados y de duración limitada.

Se estudiará OAuth 2.0 / OpenID Connect si resulta adecuado para la integración con LDE y otros sistemas.

En modo standalone, el laboratorio podrá utilizar una implementación local de autenticación.

---

# 6. Manifiesto de laboratorio

## 6.1. Objetivo

Cada laboratorio tendrá un manifiesto que describa sus características, versión y requisitos.

Nombre del fichero:

`manifest/lab.json`

## 6.2. Ejemplo

```json
{
  "schema_version": "1.0",
  "id": "remelec-analog",
  "name": "Analog Electronics Lab",
  "description": "Remote and virtual analog electronics laboratory",
  "version": "1.0.0",
  "category": "electronics.analog",
  "compatibility": {
    "remelec_core": ">=1.0.0 <2.0.0",
    "api": "v1"
  },
  "deployment": {
    "image": "ghcr.io/remelec/analog-lab:1.0.0",
    "port": 8000
  },
  "integration": {
    "authentication": "remelec",
    "sessions": "remelec",
    "activity": "remelec"
  },
  "capabilities": {
    "simulation": true,
    "virtual_instruments": true,
    "physical_stations": true
  },
  "dependencies": {
    "mqtt": "optional"
  }
}
```

## 6.3. Requisitos del manifiesto

Debe incluir:

- Identificador único.
- Nombre.
- Descripción.
- Versión.
- Categoría.
- Versión de esquema.
- Compatibilidad con REMELEC Core.
- Versión de API.
- Imagen de despliegue, cuando corresponda.
- Puertos.
- Capacidades.
- Dependencias.
- Recursos adicionales.
- Información de integración.

Se debe validar el manifiesto mediante JSON Schema.

No se permitirán manifiestos que ejecuten código arbitrario ni que concedan privilegios no declarados.

---

# 7. Analog Lab

## 7.1. Objetivo

Analog Lab será el laboratorio especializado en electrónica analógica.

Debe permitir:

- Construcción de circuitos.
- Simulación.
- Validación de montajes.
- Visualización de magnitudes.
- Uso de instrumentos virtuales.
- Ejecución de prácticas.
- Integración con estaciones físicas.
- Registro de resultados.

Debe poder funcionar de forma autónoma y también como módulo de REMELEC.

## 7.2. Estructura funcional

### Core

Lógica independiente de la interfaz y del servidor:

- Generación de netlists.
- Representación de circuitos.
- Validación de conexiones.
- Comprobación de componentes.
- Mapeo de nodos.
- Gestión de topologías.
- Interpretación de resultados.
- Esquemas de circuitos.

### Simulación

Se mantendrá la arquitectura de simulación existente:

- ngspice.
- ngspice WASM para ejecución en navegador.
- Posibilidad de simulación en servidor.
- Interfaz común para motores de simulación.
- Comparación entre resultados.
- Gestión de errores.

La simulación en navegador debe seguir siendo el mecanismo preferido cuando resulte viable.

### Instrumentos

Instrumentos virtuales iniciales:

- Generador de funciones.
- Osciloscopio.
- Multímetro.
- Fuente de alimentación.
- Medidor de frecuencia.

### Componentes

Catálogo estructurado:

- Resistencias.
- Condensadores.
- Bobinas.
- Diodos.
- Transistores.
- Amplificadores operacionales.
- Fuentes.
- Componentes adicionales.

Cada componente tendrá propiedades, modelos de simulación y representación gráfica.

### Prácticas

Las prácticas se almacenarán en formatos portables, preferentemente YAML y Markdown.

Cada práctica podrá definir:

- Identificador.
- Título.
- Descripción.
- Objetivos.
- Material necesario.
- Esquema de circuito.
- Componentes permitidos.
- Conexiones esperadas.
- Procedimiento.
- Resultados esperados.
- Criterios de validación.
- Entregables.

### Hardware

Se mantendrán adaptadores independientes para:

- Comunicación con estaciones.
- Lectura de medidas.
- Configuración de instrumentos.
- Control de relés.
- Gestión de adquisición.
- Estado de estación.

La comunicación física se desacoplará del núcleo de simulación.

## 7.3. Criterio de aceptación

Analog Lab se considerará modularizado cuando:

- Pueda iniciarse localmente sin REMELEC.
- Pueda cargar sus prácticas.
- Pueda simular circuitos.
- Pueda validar conexiones.
- Pueda trabajar con estaciones simuladas.
- Pueda ejecutar tests sin infraestructura externa.
- Pueda integrarse en REMELEC mediante su adaptador.
- No importe directamente módulos internos del núcleo de REMELEC.

---

# 8. Digital Lab

## 8.1. Objetivo

Digital Lab será el laboratorio especializado en electrónica digital.

Su propósito será permitir el diseño, simulación, validación y experimentación de circuitos digitales, desde puertas lógicas básicas hasta sistemas secuenciales y circuitos integrados reales.

Debe mantener una filosofía coherente con Analog Lab:

- Entorno visual.
- Componentes identificables.
- Montajes reproducibles.
- Simulación.
- Instrumentación.
- Prácticas estructuradas.
- Posibilidad de conexión a hardware real.

Se priorizará el uso de componentes y circuitos integrados reales frente a herramientas puramente abstractas de diseño lógico.

## 8.2. Alcance funcional inicial

Se organizará en cuatro bloques.

### A. Lógica combinacional

Componentes iniciales:

- Puertas AND.
- Puertas OR.
- Puertas NOT.
- Puertas NAND.
- Puertas NOR.
- Puertas XOR.
- Puertas XNOR.
- Buffers.
- Decodificadores.
- Codificadores.
- Multiplexores.
- Demultiplexores.
- Comparadores.
- Sumadores.
- Restadores.

Funcionalidades:

- Construcción visual de circuitos.
- Definición de entradas.
- Definición de salidas.
- Tabla de verdad.
- Expresiones booleanas.
- Simulación de estados.
- Validación del circuito.

### B. Lógica secuencial

Componentes:

- Latches.
- Flip-flops SR.
- Flip-flops D.
- Flip-flops JK.
- Flip-flops T.
- Registros.
- Contadores.
- Divisores de frecuencia.
- Máquinas de estados finitos.

Funcionalidades:

- Señal de reloj.
- Entradas síncronas y asíncronas.
- Diagramas temporales.
- Estados internos.
- Transiciones.
- Reset.
- Simulación temporal.

### C. Circuitos integrados reales

El catálogo deberá representar circuitos integrados comerciales.

Se priorizarán inicialmente familias habituales:

- 74HC.
- 74HCT.
- 74LS.
- CMOS 4000.

Ejemplos de dispositivos para el catálogo inicial:

- 7400: puertas NAND.
- 7404: inversores.
- 7408: puertas AND.
- 7432: puertas OR.
- 7486: puertas XOR.
- 7474: flip-flops D.
- 7476: flip-flops JK.
- 74138: decodificador.
- 74151: multiplexor.
- 7490: contador.

La lista es orientativa y deberá comprobarse contra modelos de simulación y disponibilidad real.

Cada componente deberá disponer de:

- Referencia comercial.
- Fabricante, cuando esté definido.
- Encapsulado.
- Número de pines.
- Función lógica.
- Tabla de verdad.
- Diagrama de pines.
- Modelo de simulación.
- Parámetros eléctricos básicos.
- Representación gráfica.

Se deberá diferenciar entre modelo lógico ideal y modelo eléctrico, cuando ambos estén disponibles.

### D. Instrumentación digital

Instrumentos y herramientas:

- Generador de reloj.
- Generador de patrones digitales.
- Analizador lógico.
- Visualizador de estados.
- Medidor de frecuencia.
- Visualización de buses.
- Diagramas temporales.

## 8.3. Motor de simulación

Digital Lab debe disponer de una arquitectura de simulación independiente del motor concreto.

Se estudiarán dos enfoques complementarios:

**Simulación lógica:**

- Motor de eventos discretos.
- Evaluación de puertas lógicas.
- Propagación de estados.
- Retardos de propagación.
- Estados desconocidos y alta impedancia.
- Simulación temporal.

**Simulación eléctrica:**

- Posibilidad de integración con ngspice.
- Modelos SPICE de circuitos integrados.
- Comportamiento eléctrico de entradas y salidas.
- Análisis de tiempos y señales analógicas.

La primera versión debe priorizar un motor lógico fiable y sencillo, dejando la simulación eléctrica avanzada para una etapa posterior.

No se debe asumir que todos los componentes digitales tienen un modelo SPICE adecuado.

## 8.4. Validación

El validador deberá poder:

- Comprobar conexiones.
- Detectar entradas sin conectar.
- Detectar salidas incompatibles.
- Identificar cortocircuitos lógicos.
- Detectar buses mal dimensionados.
- Comprobar alimentación cuando el modelo eléctrico lo requiera.
- Comparar el circuito con una solución esperada.
- Generar tablas de verdad.
- Verificar secuencias temporales.

## 8.5. Hardware físico

Digital Lab deberá poder conectarse a estaciones reales que permitan:

- Lectura de entradas digitales.
- Generación de salidas.
- Generación de reloj.
- Captura de señales.
- Comunicación con circuitos integrados.
- Control de matrices de conexión.
- Monitorización de estados.

La arquitectura no debe asumir que Analog Lab y Digital Lab utilizan la misma electrónica de adquisición.

Podrán compartir protocolos, adaptadores y servicios de gestión, pero cada laboratorio tendrá su propio mapeo de hardware.

## 8.6. Prácticas iniciales

Se propone el siguiente itinerario:

| Bloque | Prácticas |
|---|---|
| Fundamentos | Puertas lógicas y tablas de verdad |
| Combinacional | Implementación de funciones booleanas |
| Combinacional | Multiplexores y decodificadores |
| Aritmética | Sumadores y comparadores |
| Secuencial | Flip-flops y registros |
| Secuencial | Contadores |
| Temporal | Diagramas de señales |
| Proyecto | Sistema digital completo |

El proyecto final podrá integrar:

- Entradas digitales.
- Lógica combinacional.
- Contadores.
- Registros.
- Máquina de estados.
- Señal de reloj.
- Visualización mediante analizador lógico.

## 8.7. Estructura específica

```text
digital-lab/
├── src/
│   └── digital_lab/
│       ├── core/
│       │   ├── logic/
│       │   ├── signals/
│       │   ├── circuits/
│       │   ├── timing/
│       │   └── state_machines/
│       ├── application/
│       ├── api/
│       ├── simulation/
│       │   ├── engine/
│       │   ├── events/
│       │   ├── models/
│       │   └── adapters/
│       ├── validation/
│       ├── stations/
│       └── platform/
│
├── frontend/
│   ├── editor/
│   ├── components/
│   ├── instruments/
│   ├── timing-diagrams/
│   └── static/
│
├── components/
│   ├── gates/
│   ├── combinational/
│   ├── sequential/
│   ├── integrated-circuits/
│   └── models/
│
├── practices/
├── adapters/
├── tests/
└── docs/
```

## 8.8. Prioridades de desarrollo

**Primera versión:**

- Editor visual.
- Puertas lógicas básicas.
- Entradas y salidas.
- Tabla de verdad.
- Simulación lógica.
- Validación de circuitos.
- Analizador lógico virtual.
- Prácticas básicas.

**Segunda versión:**

- Circuitos integrados comerciales.
- Multiplexores y decodificadores.
- Flip-flops.
- Contadores.
- Registros.
- Diagramas temporales.

**Tercera versión:**

- Integración con hardware físico.
- Modelos eléctricos.
- Integración avanzada con SPICE.
- Prácticas remotas con estaciones reales.

---

# 9. RF Lab

## 9.1. Objetivo

RF Lab será el laboratorio especializado en radiofrecuencia.

Debe permitir estudiar, simular, analizar y caracterizar circuitos y sistemas de RF, incluyendo componentes pasivos, redes de adaptación, filtros, líneas de transmisión, antenas y sistemas de medida.

Se mantendrá una separación clara entre:

- Simulación electromagnética.
- Simulación de circuitos de RF.
- Medida instrumental.
- Experimentación física.

La primera versión no debe intentar sustituir herramientas profesionales de simulación electromagnética.

## 9.2. Alcance funcional inicial

Se organizará en cinco bloques.

### A. Fundamentos de RF

Conceptos y herramientas:

- Frecuencia.
- Longitud de onda.
- Impedancia.
- Potencia.
- dB y dBm.
- Coeficiente de reflexión.
- ROE / VSWR.
- Parámetros S.
- Adaptación de impedancias.
- Ancho de banda.
- Pérdidas.

### B. Redes y circuitos de RF

Componentes:

- Resistencias.
- Condensadores.
- Inductores.
- Redes RLC.
- Redes LC.
- Transformadores.
- Líneas de transmisión.
- Redes de adaptación.
- Filtros.
- Atenuadores.
- Divisores de potencia.
- Acopladores.

Funcionalidades:

- Diseño de redes.
- Cálculo de impedancias.
- Análisis de respuesta en frecuencia.
- Diagramas de magnitud y fase.
- Carta de Smith.
- Cálculo de parámetros S.
- Análisis de adaptación.

### C. Antenas y propagación

Elementos iniciales:

- Dipolo.
- Monopolo.
- Antena de parche.
- Antena Yagi.
- Antenas de bocina.
- Arrays sencillos.

Funcionalidades iniciales:

- Frecuencia de resonancia.
- Impedancia.
- Ancho de banda.
- Ganancia.
- Directividad.
- Polarización.
- Diagramas de radiación.
- Pérdida de propagación.
- Enlaces radioeléctricos básicos.

La simulación electromagnética completa se dejará como integración futura con motores especializados.

### D. Instrumentación RF

Instrumentos virtuales:

- Generador RF.
- Analizador de espectro.
- Analizador de redes vectorial (VNA).
- Medidor de potencia RF.
- Frecuencímetro.
- Analizador de respuesta en frecuencia.

Cada instrumento deberá definir:

- Parámetros configurables.
- Rango de frecuencia.
- Rango dinámico.
- Resolución.
- Precisión o incertidumbre.
- Limitaciones.
- Tipo de medida.

La simulación instrumental debe distinguir entre valores ideales y valores afectados por incertidumbre o ruido.

### E. Medida y adquisición física

El laboratorio podrá integrarse con:

- Analizadores de espectro.
- Generadores RF.
- VNAs.
- Medidores de potencia.
- SDR.
- Sistemas de adquisición específicos.

Los adaptadores deberán permitir que el laboratorio trabaje tanto con instrumentos reales como con instrumentos simulados.

## 9.3. Motores de simulación

Se establecerá una arquitectura de motores intercambiables.

**Análisis de circuitos:**

- ngspice.
- Análisis AC.
- Análisis transitorio.
- Modelos de componentes.
- Redes equivalentes.

**Análisis de redes RF:**

- Cálculo de parámetros S.
- Impedancias complejas.
- Redes de dos puertos.
- Matrices ABCD.
- Carta de Smith.
- Análisis de frecuencia.

**Análisis electromagnético:**

- Integración futura con herramientas externas.
- Importación y exportación de modelos.
- Procesamiento de resultados.
- Visualización de diagramas de radiación.

Se evaluarán herramientas open source como scikit-rf y openEMS para funcionalidades específicas, comprobando sus licencias, requisitos y posibilidades de distribución antes de incorporarlas.

## 9.4. Validación

El validador deberá poder:

- Comprobar conexiones.
- Detectar impedancias incompatibles.
- Verificar redes de adaptación.
- Comprobar rangos de frecuencia.
- Identificar configuraciones instrumentales incorrectas.
- Comparar respuestas esperadas y obtenidas.
- Verificar parámetros S.
- Calcular ROE.
- Comprobar condiciones de medida.

## 9.5. Prácticas iniciales

| Bloque | Prácticas |
|---|---|
| Fundamentos | Magnitudes y unidades RF |
| Impedancias | Impedancia compleja |
| Adaptación | Redes de adaptación |
| Filtros | Filtros RF |
| Transmisión | Líneas de transmisión |
| Medida | Analizador de espectro |
| Medida | Parámetros S con VNA |
| Antenas | Diagramas de radiación |
| Proyecto | Diseño y caracterización de un enlace RF |

## 9.6. Estructura específica

```text
rf-lab/
├── src/
│   └── rf_lab/
│       ├── core/
│       │   ├── frequency/
│       │   ├── impedance/
│       │   ├── networks/
│       │   ├── transmission_lines/
│       │   ├── antennas/
│       │   └── propagation/
│       ├── application/
│       ├── api/
│       ├── simulation/
│       │   ├── circuits/
│       │   ├── sparameters/
│       │   ├── electromagnetic/
│       │   └── adapters/
│       ├── validation/
│       ├── stations/
│       └── platform/
│
├── frontend/
│   ├── editor/
│   ├── instruments/
│   ├── smith-chart/
│   ├── spectrum/
│   ├── plots/
│   └── static/
│
├── components/
│   ├── passive/
│   ├── filters/
│   ├── transmission-lines/
│   ├── antennas/
│   └── models/
│
├── practices/
├── adapters/
├── tests/
└── docs/
```

## 9.7. Prioridades de desarrollo

**Primera versión:**

- Herramientas de cálculo RF.
- Impedancias complejas.
- Carta de Smith.
- Redes de dos puertos.
- Parámetros S.
- Respuesta en frecuencia.
- Prácticas de fundamentos.

**Segunda versión:**

- Circuitos RF.
- Filtros.
- Líneas de transmisión.
- Redes de adaptación.
- Instrumentación virtual.

**Tercera versión:**

- Antenas.
- Propagación.
- Integración con herramientas electromagnéticas.
- Instrumentación física.
- SDR y adquisición real.

---

# 10. Arquitectura común de simulación

## 10.1. Principio

Los laboratorios compartirán una filosofía de diseño de simulación, pero no necesariamente un único motor.

Se establecerá una interfaz conceptual común:

```python
class SimulationEngine:

    def configure(self, configuration):
        ...

    def execute(self, model):
        ...

    def get_results(self, simulation_id):
        ...

    def cancel(self, simulation_id):
        ...
```

Cada laboratorio implementará los motores adecuados a su dominio.

Ejemplos:

- Analog Lab: ngspice.
- Digital Lab: motor lógico de eventos discretos.
- RF Lab: análisis de redes RF y motores especializados.

## 10.2. Separación entre motor e interfaz

Los motores de simulación no deben depender de la interfaz gráfica.

La interfaz debe consumir resultados estructurados.

Se definirán formatos comunes para:

- Identificadores de simulación.
- Estado de ejecución.
- Errores.
- Resultados.
- Unidades.
- Marcas temporales.
- Metadatos.

Cada dominio podrá añadir sus propios resultados específicos.

## 10.3. Ejecución en navegador y servidor

Se priorizará la ejecución en navegador cuando:

- El motor sea compatible con WebAssembly.
- Los recursos sean suficientes.
- No se necesiten dispositivos físicos.
- No existan requisitos de seguridad que exijan ejecución aislada en servidor.

Se utilizará ejecución en servidor cuando:

- La simulación sea demasiado costosa.
- El motor no sea compatible con navegador.
- Se necesiten herramientas del sistema.
- Se requiera integración con hardware.
- Sea necesario proteger recursos o modelos.

No se debe convertir toda simulación en un servicio remoto por defecto.

---

# 11. Hardware y estaciones físicas

## 11.1. Principio general

La gestión de las estaciones físicas será responsabilidad de REMELEC Core y de los adaptadores especializados.

Los laboratorios definirán qué capacidades necesitan, pero no deben gestionar directamente la infraestructura de red.

## 11.2. Modelo conceptual

Una estación tendrá:

- Identificador.
- Laboratorio compatible.
- Capacidades.
- Instrumentos disponibles.
- Estado.
- Ubicación.
- Configuración.
- Firmware.
- Versión de protocolo.

Ejemplo:

```json
{
  "id": "analog-station-001",
  "laboratory": "remelec-analog",
  "capabilities": [
    "function_generator",
    "oscilloscope",
    "voltage_measurement",
    "current_measurement",
    "relay_matrix"
  ],
  "connection": {
    "protocol": "mqtt"
  }
}
```

## 11.3. Comunicación

Se mantendrá MQTT como mecanismo de comunicación cuando sea adecuado.

Se definirán:

- Convención de topics.
- Identificadores.
- Formatos de mensajes.
- Heartbeats.
- Estados de error.
- Confirmaciones.
- Control de versiones.
- Seguridad y autenticación.

No se debe asumir que todos los laboratorios tendrán el mismo hardware.

## 11.4. Estaciones simuladas

Cada laboratorio debe disponer de una implementación simulada de sus estaciones.

Esto permitirá:

- Probar flujos sin hardware.
- Automatizar tests.
- Desarrollar interfaces.
- Simular fallos.
- Validar integración.
- Realizar demostraciones.

---

# 12. Sistema de despliegue componible

## 12.1. Objetivo

El despliegue debe permitir seleccionar una plataforma REMELEC y los laboratorios que se quieren instalar.

La composición se hará inicialmente mediante Docker Compose.

No se implementará inicialmente un sistema complejo de plugins dinámicos ni un orquestador propio.

## 12.2. Configuración de instalación

Se creará un fichero raíz:

`remelec.yaml`

Ejemplo:

```yaml
installation:
  name: remelec-electronics
  version: 1

platform:
  image: ghcr.io/remelec/server:1.0.0

laboratories:
  - id: analog
    enabled: true
    version: 1.0.0

  - id: digital
    enabled: true
    version: 1.0.0

  - id: rf
    enabled: false
    version: 1.0.0

infrastructure:
  database: true
  redis: true
  mqtt: true
  proxy: true
```

Este fichero describe el estado deseado de la instalación.

## 12.3. Configuración generada

El sistema generará un `compose.yaml` final.

Ejemplo conceptual:

```yaml
services:

  remelec-core:
    image: ghcr.io/remelec/server:1.0.0

  analog-lab:
    image: ghcr.io/remelec/analog-lab:1.0.0

  digital-lab:
    image: ghcr.io/remelec/digital-lab:1.0.0

  redis:
    image: redis:7

  database:
    image: mariadb:11

  mqtt:
    image: eclipse-mosquitto:2

  caddy:
    image: caddy:2
```

El Compose real deberá incorporar redes, healthchecks, secretos, volúmenes, límites de recursos y dependencias de arranque.

## 12.4. Herramienta CLI

Se desarrollará una herramienta `remelec-cli`.

Comandos previstos:

```bash
# Crear una instalación
remelec init my-installation

# Añadir laboratorios
remelec add-lab analog
remelec add-lab digital
remelec add-lab rf

# Retirar un laboratorio
remelec remove-lab digital

# Consultar módulos
remelec list-labs

# Validar compatibilidad
remelec validate

# Generar configuración
remelec build

# Mostrar configuración resultante
remelec config

# Desplegar
remelec deploy

# Actualizar imágenes
remelec update

# Consultar estado
remelec status
```

Durante la primera etapa, la CLI podrá ser un conjunto de scripts Python sencillo.

No se debe desarrollar una herramienta excesivamente compleja antes de validar la arquitectura con Analog Lab.

## 12.5. Perfiles de despliegue

Se establecerán configuraciones de referencia:

- `minimal`: plataforma sin laboratorios.
- `analog`: plataforma y Analog Lab.
- `electronics`: plataforma, Analog Lab y Digital Lab.
- `rf`: plataforma y RF Lab.
- `full`: plataforma y todos los laboratorios.

Los perfiles serán configuraciones reproducibles, no implementaciones diferentes de REMELEC.

---

# 13. Integración con LDE

La integración actual con Learning Design Environment (LDE) debe conservarse durante la refactorización.

Se mantendrán:

- La configuración del entorno.
- Los servicios web y worker necesarios.
- La exportación de laboratorios y recursos.
- El tema visual.
- La sincronización de recursos.
- Los mecanismos actuales de integración.

Se revisará qué elementos pertenecen realmente a la plataforma y cuáles pertenecen a los laboratorios.

La integración con LDE debe convertirse en una responsabilidad del núcleo de REMELEC o de un adaptador específico, no de cada laboratorio.

Los laboratorios deben proporcionar sus contenidos y recursos mediante interfaces documentadas.

No se debe romper el flujo de sincronización actual hasta que exista una alternativa funcional y probada.

---

# 14. Desarrollo local y experiencia de desarrollo

## 14.1. Requisito fundamental

Cada laboratorio debe poder ejecutarse en local sin desplegar toda la infraestructura de REMELEC.

Esto será obligatorio para los tres laboratorios.

## 14.2. Modos de ejecución

Se definirán tres modos:

| Modo | Descripción |
|---|---|
| `standalone` | Aplicación local, simulación y almacenamiento local |
| `standalone-sim` | Aplicación local y estaciones simuladas |
| `remelec` | Integración con la plataforma y servicios externos |

## 14.3. Ejecución de Analog Lab

Ejemplo de interfaz CLI prevista:

```bash
cd labs/analog-lab

python -m venv .venv
source .venv/bin/activate

pip install -e ".[dev]"

analog-lab serve --mode standalone
```

## 14.4. Ejecución de Digital Lab

```bash
cd labs/digital-lab

python -m venv .venv
source .venv/bin/activate

pip install -e ".[dev]"

digital-lab serve --mode standalone
```

## 14.5. Ejecución de RF Lab

```bash
cd labs/rf-lab

python -m venv .venv
source .venv/bin/activate

pip install -e ".[dev]"

rf-lab serve --mode standalone
```

Estos comandos son objetivos de diseño. Se deberán implementar y documentar de acuerdo con el stack tecnológico definitivo de cada aplicación.

## 14.6. Pruebas

Cada laboratorio tendrá:

- Tests unitarios.
- Tests de integración.
- Tests de API.
- Tests de interfaz.
- Tests de simulación.
- Tests de validación.
- Tests de adaptadores.
- Tests de integración con REMELEC.

Las pruebas que no requieran infraestructura externa no deben necesitar Docker.

---

# 15. Estrategia de extracción futura a repositorios independientes

Aunque inicialmente se utilizará un monorepo, la arquitectura debe prepararse para una extracción posterior.

## 15.1. Repositorios futuros

La estructura final prevista será:

```text
REMELEC/
│
├── server/
│
├── analog-lab/
│
├── digital-lab/
│
├── rf-lab/
│
└── deployment/
```

## 15.2. Requisitos para facilitar la extracción

Cada laboratorio deberá disponer de:

- Su propio `pyproject.toml`.
- Dependencias propias.
- README.
- Licencia.
- Tests.
- Documentación.
- Configuración local.
- Manifiesto.
- Versionado.
- Proceso de construcción.
- Imagen Docker independiente.

Las referencias a rutas internas del repositorio deben evitarse.

No se debe importar un módulo utilizando rutas como:

```python
from labs.analog_lab.src...
```

Se debe trabajar con paquetes instalables.

## 15.3. Gestión de dependencias compartidas

No se deben compartir archivos de código mediante imports relativos entre laboratorios.

Si surge una necesidad real de compartir funcionalidad:

1. Comprobar que pertenece a un dominio común.
2. Definir una API estable.
3. Extraerla a `shared/`.
4. Evaluar si debe publicarse como paquete independiente.
5. Versionar sus cambios.

## 15.4. Distribución

La distribución futura se realizará mediante:

- Python packages cuando corresponda.
- Docker images.
- GitHub Container Registry.
- Versiones semánticas.
- Manifiestos.
- Contratos API versionados.

No se utilizarán Git submodules como mecanismo principal de integración.

---

# 16. Versionado y compatibilidad

## 16.1. Versionado semántico

Se utilizará Semantic Versioning:

`MAJOR.MINOR.PATCH`

Ejemplo:

- `1.0.0`: primera versión estable.
- `1.1.0`: nuevas funcionalidades compatibles.
- `1.1.1`: correcciones.
- `2.0.0`: cambios incompatibles.

## 16.2. Compatibilidad

Cada laboratorio declarará las versiones compatibles de REMELEC Core.

El sistema de despliegue deberá comprobar:

- Versión de plataforma.
- Versión de API.
- Versión de manifiesto.
- Dependencias.
- Migraciones.
- Compatibilidad de imágenes.

No se permitirá desplegar automáticamente una combinación incompatible.

## 16.3. Migraciones

Cada laboratorio será responsable de sus migraciones de datos.

Las migraciones deben:

- Estar versionadas.
- Ser reproducibles.
- Permitir detectar errores.
- Evitar alterar datos de otros laboratorios.
- Documentar cambios incompatibles.

---

# 17. Seguridad

La modularidad no debe reducir el nivel de seguridad de la plataforma.

Requisitos:

- No ejecutar contenedores privilegiados por defecto.
- No compartir secretos mediante imágenes.
- Usar variables de entorno y mecanismos seguros de secretos.
- Limitar permisos de cada servicio.
- Separar redes cuando sea necesario.
- Autenticar las comunicaciones entre servicios.
- Validar entradas de API.
- Limitar recursos de simulación.
- Aislar procesos de simulación no confiables.
- Controlar las operaciones sobre estaciones físicas.
- Registrar operaciones sensibles.

La instalación de un laboratorio no debe concederle automáticamente acceso a todos los recursos de REMELEC.

---

# 18. Automatización y CI/CD

## 18.1. Tests

Se configurarán workflows de GitHub Actions.

Durante la etapa monorepo:

- Tests de Core.
- Tests de Analog Lab.
- Tests de Digital Lab.
- Tests de RF Lab.
- Tests de contratos.
- Tests de integración.
- Validación de manifiestos.

Se intentará ejecutar únicamente los tests afectados por los cambios, sin perder una comprobación completa periódica.

## 18.2. Construcción de imágenes

Cada laboratorio tendrá su propio proceso de construcción.

Ejemplo:

```text
labs/analog-lab/
    -> ghcr.io/remelec/analog-lab:1.0.0

labs/digital-lab/
    -> ghcr.io/remelec/digital-lab:1.0.0

labs/rf-lab/
    -> ghcr.io/remelec/rf-lab:1.0.0
```

La imagen de cada laboratorio deberá poder construirse sin construir las imágenes de los otros laboratorios.

## 18.3. Publicación

Las imágenes se publicarán mediante tags:

- Versión.
- Commit.
- `latest`, únicamente como referencia no reproducible para desarrollo.

Las instalaciones estables utilizarán versiones explícitas.

---

# 19. Plan de refactorización y desarrollo

La ejecución se dividirá en fases. No se debe avanzar a la siguiente fase sin comprobar los criterios de aceptación de la anterior.

## Fase 0. Auditoría del estado actual

Objetivo: conocer la arquitectura real del repositorio antes de modificarlo.

Tareas:

1. Revisar la estructura actual de `server`.
2. Identificar responsabilidades del núcleo.
3. Identificar dependencias de `remelec-analog`.
4. Localizar imports cruzados.
5. Identificar servicios Docker utilizados.
6. Revisar la integración con LDE.
7. Documentar la comunicación MQTT.
8. Identificar funcionalidades implementadas y pendientes.
9. Elaborar un mapa de dependencias.
10. Crear una línea base de tests.

Entregables:

- `docs/architecture/current-state.md`
- `docs/architecture/dependency-map.md`
- `docs/architecture/target-architecture.md`

Criterio de aceptación:

Existe una descripción verificable de la arquitectura actual y se conoce qué código debe moverse y qué código debe permanecer en Core.

## Fase 1. Preparación del monorepo modular

Objetivo: crear los límites estructurales sin alterar el comportamiento.

Tareas:

1. Crear la estructura `core/`.
2. Crear `labs/analog-lab/`.
3. Crear `labs/digital-lab/`.
4. Crear `labs/rf-lab/`.
5. Crear `shared/`.
6. Crear `deployment/`.
7. Añadir los manifiestos iniciales.
8. Definir los contratos básicos.
9. Configurar dependencias por laboratorio.
10. Configurar pruebas independientes.

No se debe implementar todavía toda la funcionalidad de Digital Lab o RF Lab.

Criterio de aceptación:

Los tres laboratorios tienen una estructura independiente y el código existente continúa funcionando.

## Fase 2. Extracción lógica de Analog Lab

Objetivo: desacoplar el laboratorio analógico del servidor.

Tareas:

1. Trasladar el núcleo electrónico.
2. Separar la aplicación web.
3. Separar los recursos docentes.
4. Separar el catálogo de componentes.
5. Separar los adaptadores de hardware.
6. Implementar `StandalonePlatformAdapter`.
7. Implementar `RemelecPlatformAdapter`.
8. Implementar almacenamiento local.
9. Implementar estación simulada.
10. Configurar ejecución standalone.
11. Adaptar los tests.
12. Mantener la integración actual con LDE.

Criterio de aceptación:

Analog Lab puede ejecutarse y probarse sin desplegar REMELEC y puede integrarse en el servidor sin regresiones funcionales.

## Fase 3. Contratos y registro de laboratorios

Objetivo: convertir la integración en un mecanismo genérico.

Tareas:

1. Formalizar el esquema de manifiesto.
2. Definir el registro de laboratorios.
3. Definir las APIs de integración.
4. Definir autenticación entre servicios.
5. Definir el contrato de sesiones.
6. Definir el contrato de actividad.
7. Definir el contrato de resultados.
8. Implementar registro de módulos.
9. Implementar validación de compatibilidad.

Criterio de aceptación:

REMELEC Core puede registrar y consultar un laboratorio sin depender de su implementación interna.

## Fase 4. Distribución de Analog Lab

Objetivo: probar el despliegue como módulo independiente.

Tareas:

1. Crear Dockerfile.
2. Crear imagen de Analog Lab.
3. Publicar imagen en GHCR.
4. Añadir servicio al Compose.
5. Configurar redes y volúmenes.
6. Configurar proxy inverso.
7. Configurar autenticación.
8. Comprobar healthchecks.
9. Comprobar persistencia.
10. Comprobar actualizaciones.

Criterio de aceptación:

REMELEC puede desplegar Analog Lab consumiendo una imagen independiente.

## Fase 5. Digital Lab — primera versión

Objetivo: desarrollar un laboratorio digital funcional y autónomo.

Prioridades:

1. Editor de circuitos.
2. Modelo de datos de circuitos digitales.
3. Puertas lógicas básicas.
4. Motor de simulación.
5. Entradas y salidas.
6. Tabla de verdad.
7. Validador.
8. Analizador lógico virtual.
9. Sistema de prácticas.
10. Modo standalone.
11. Manifiesto.
12. Adaptador REMELEC.

Criterio de aceptación:

Digital Lab puede ejecutar prácticas de lógica combinacional sin depender de Analog Lab ni de la infraestructura completa de REMELEC.

## Fase 6. RF Lab — primera versión

Objetivo: desarrollar un laboratorio RF inicial centrado en cálculo y simulación de redes.

Prioridades:

1. Modelo de impedancias complejas.
2. Herramientas de cálculo.
3. Carta de Smith.
4. Redes de dos puertos.
5. Parámetros S.
6. Respuesta en frecuencia.
7. Visualización.
8. Sistema de prácticas.
9. Modo standalone.
10. Manifiesto.
11. Adaptador REMELEC.

Criterio de aceptación:

RF Lab puede ejecutar prácticas de fundamentos y análisis de redes RF sin depender de Analog Lab o Digital Lab.

## Fase 7. Sistema de composición

Objetivo: permitir seleccionar laboratorios para cada instalación.

Tareas:

1. Definir `remelec.yaml`.
2. Crear resolución de dependencias.
3. Crear validación de versiones.
4. Crear generador Compose.
5. Implementar `remelec-cli`.
6. Añadir perfiles.
7. Añadir despliegue.
8. Añadir actualización.
9. Añadir retirada de módulos.
10. Documentar instalaciones reproducibles.

Criterio de aceptación:

Una instalación puede construirse seleccionando Core y uno o varios laboratorios sin modificar manualmente la implementación de Core.

## Fase 8. Extracción a repositorios independientes

Objetivo: separar los proyectos cuando su arquitectura y contratos estén estabilizados.

Tareas:

1. Extraer Analog Lab.
2. Extraer Digital Lab.
3. Extraer RF Lab.
4. Extraer deployment.
5. Publicar paquetes compartidos, si procede.
6. Actualizar CI/CD.
7. Actualizar documentación.
8. Validar instalaciones desde los nuevos repositorios.

Criterio de aceptación:

Cada laboratorio puede desarrollarse, probarse, versionarse y publicarse de forma independiente.

---

# 20. Prioridades y orden de ejecución

El orden recomendado es:

```text
AUDITORÍA
   |
   v
ESTRUCTURA MODULAR
   |
   v
ANALOG LAB STANDALONE
   |
   v
CONTRATOS DE INTEGRACIÓN
   |
   v
ANALOG LAB COMO SERVICIO
   |
   +--------------------+
   |                    |
   v                    v
DIGITAL LAB           RF LAB
   |                    |
   +---------+----------+
             |
             v
     SISTEMA DE COMPOSICIÓN
             |
             v
     EXTRACCIÓN DE REPOSITORIOS
```

No se debe desarrollar primero un sistema genérico de plugins excesivamente sofisticado.

La prioridad es demostrar el modelo con Analog Lab, comprobar que el desacoplamiento es real y utilizar esa experiencia para desarrollar los otros laboratorios.

---

# 21. Reglas de desarrollo para agentes de programación

Este documento será la referencia principal de arquitectura.

Cualquier agente que trabaje sobre el repositorio deberá seguir estas reglas:

1. Leer este documento antes de modificar la arquitectura.
2. Revisar el estado real del código antes de asumir que una funcionalidad existe.
3. No eliminar funcionalidades existentes sin autorización.
4. No reescribir módulos completos cuando sea posible refactorizarlos incrementalmente.
5. No introducir dependencias entre laboratorios.
6. No introducir dependencias del dominio de los laboratorios dentro de Core.
7. Mantener la ejecución standalone como requisito.
8. Mantener los tests existentes.
9. Añadir tests para cada nueva funcionalidad.
10. Documentar decisiones arquitectónicas relevantes.
11. Mantener los manifiestos actualizados.
12. Evitar duplicar lógica común.
13. No introducir Docker como requisito para el desarrollo cotidiano de cada laboratorio.
14. No utilizar Git submodules como solución principal.
15. No introducir servicios adicionales sin justificar su necesidad.
16. No modificar la integración LDE sin comprobar sus consecuencias.
17. No utilizar versiones `latest` en instalaciones estables.
18. Mantener las APIs versionadas.
19. No mezclar cambios funcionales y grandes reorganizaciones sin necesidad.
20. Actualizar este documento o los ADR correspondientes cuando cambien decisiones arquitectónicas.

Cada fase deberá generar un resumen de cambios, decisiones, pruebas ejecutadas y tareas pendientes.

---

# 22. Decisiones arquitectónicas pendientes

Las siguientes decisiones deben investigarse durante la auditoría y no deben resolverse mediante suposiciones.

| Decisión | Estado |
|---|---|
| Mantener Flask o migrar a otro framework | Pendiente de auditoría |
| Estrategia frontend común | Pendiente |
| Contrato HTTP definitivo | Pendiente |
| Mecanismo de autenticación entre servicios | Pendiente |
| Base de datos compartida o aislada | Pendiente |
| Persistencia de resultados | Pendiente |
| Gestión de eventos en tiempo real | Pendiente |
| Motor lógico de Digital Lab | Pendiente |
| Herramientas de simulación RF | Pendiente |
| Sistema de gestión de dependencias | Pendiente |
| Integración definitiva con LDE | Pendiente |
| Herramienta CLI de despliegue | Pendiente |

Las decisiones deberán documentarse como ADR (*Architecture Decision Records*) en:

`docs/decisions/`

Cada ADR incluirá:

- Contexto.
- Problema.
- Alternativas.
- Decisión.
- Justificación.
- Consecuencias.
- Estado.

---

# 23. Resultado final esperado

Al completar esta evolución, REMELEC deberá tener las siguientes características:

## Plataforma

- Núcleo independiente de los laboratorios.
- Gestión común de usuarios y sesiones.
- Registro de módulos.
- Contratos de integración.
- Gestión de recursos y estaciones.
- Integración con LDE.
- Despliegue configurable.

## Laboratorios

- Analog Lab independiente.
- Digital Lab independiente.
- RF Lab independiente.
- Ejecución standalone.
- Adaptadores REMELEC.
- Simuladores propios.
- Contenidos portables.
- Tests independientes.
- Distribución versionada.

## Despliegue

- Selección de módulos.
- Resolución de dependencias.
- Compatibilidad de versiones.
- Generación de Compose.
- Configuraciones reproducibles.
- Actualización controlada.
- Posibilidad de añadir nuevos laboratorios.

## Ecosistema

La arquitectura final permitirá que un equipo desarrolle un nuevo laboratorio sin modificar el núcleo de REMELEC.

El desarrollador tendrá que implementar:

1. El laboratorio.
2. Su manifiesto.
3. Sus contratos.
4. Su adaptador de plataforma.
5. Sus pruebas.
6. Su mecanismo de distribución.

REMELEC se encargará de proporcionar la infraestructura común y gestionar su integración.

---

# 24. Primera tarea que debe ejecutarse

**No comenzar implementando Digital Lab, RF Lab ni la herramienta de composición.**

La primera tarea debe ser una auditoría técnica completa del repositorio actual y una propuesta de migración incremental.

El primer resultado de desarrollo deberá ser:

`docs/architecture/refactoring-plan.md`

Este documento deberá identificar:

- Qué carpetas y módulos actuales se mantienen.
- Qué módulos pasan a `core/`.
- Qué módulos pasan a `labs/analog-lab/`.
- Qué dependencias deben desacoplarse.
- Qué código puede reutilizarse.
- Qué contratos deben implementarse.
- Qué servicios Docker siguen siendo necesarios.
- Qué partes de LDE deben mantenerse.
- Qué cambios son necesarios para ejecutar Analog Lab standalone.
- Qué riesgos existen en la migración.

A partir de esa auditoría se ejecutará la Fase 1 y, posteriormente, la extracción lógica de Analog Lab.

**Criterio rector de todo el proyecto:**

> REMELEC es la plataforma que gestiona y conecta laboratorios remotos especializados. Los laboratorios son módulos independientes que aportan sus propias herramientas, simuladores, prácticas e interfaces. La plataforma no debe depender de la implementación interna de ningún laboratorio, y ningún laboratorio debe necesitar la infraestructura completa de REMELEC para poder desarrollarse, probarse y utilizarse de forma autónoma.
