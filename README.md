# IPTV Vídeo — guía de uso actual

Aplicación de escritorio para explorar listas M3U y catálogos **Xtream Codes**,
reproducir televisión, películas y episodios mediante **mpv**, y enviar
contenido a dispositivos **Google Cast**. La aplicación está desarrollada
en Python/Tkinter para Linux. Esta guía describe las funciones disponibles
en la rama principal; el historial de versiones y notas técnicas se conserva
más abajo.

## Arranque rápido

Requisitos mínimos en Ubuntu/Linux Mint:

```bash
sudo apt update
sudo apt install python3 python3-tk python3-venv mpv
git clone https://github.com/raul27868/IPTV.git
cd IPTV
python3 app.py
```

Para las funciones opcionales de Google Cast y transcodificación:

```bash
sudo apt install ffmpeg
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements-cast.txt
.venv/bin/python app.py
```

Si el repositorio ya está descargado: `git switch master`,
`git pull --ff-only origin master`, `python3 app.py`.
Para comprobar el código: `python3 -m unittest discover -p 'test_*.py' -v`.
Las dependencias opcionales pueden variar según el sistema y los dispositivos.

## Recorridos de uso

### 1. Listas M3U y reproducción

- Carga una lista M3U/M3U Plus desde **URL** o **archivo**; busca por
  nombre y utiliza los filtros disponibles. También se puede reproducir
  directamente una URL sin incorporarla al catálogo.
- En **Procesador**, elige **Local (mpv)** o un destino Google Cast.
  En local, el reproductor intenta conservar la ventana y su posición
  al cambiar de canal.
- Para Google Cast, comienza con **Directo (menos CPU)** cuando el
  flujo sea compatible. Los perfiles **Compatible (FFmpeg/HLS)**,
  **Compatible (HLS estable)** y **Compatible (Vídeo ligero 480p)**
  usan el ordenador como intermediario y consumen más recursos.
  En algunos contenedores la aplicación fuerza una ruta compatible.
  La selección o aceptación de Cast no garantiza fotogramas visibles.
- Para investigar una emisión que se congela, utiliza el monitor Cast,
  **Diagnóstico**, y, cuando corresponda, **Reconectar Cast**. El
  reconectado manual y la recuperación automática no son equivalentes:
  en películas/episodios la recuperación automática está desactivada
  para no reiniciar involuntariamente la reproducción.

### 2. Catálogo Xtream Codes (TV, películas y series)

1. En **Xtream Codes**, crea o selecciona un perfil y conéctalo.
2. Cambia entre **TV**, **Películas** y **Series**; selecciona una
   categoría del proveedor y explora los contenidos. Doble clic o
   **Abrir / reproducir selección** utiliza el reproductor habitual.
3. Usa **Buscar global** para localizar títulos en las distintas
   colecciones, o el buscador de la categoría seleccionada.
4. El **botón derecho** sobre un elemento abre **EPG | Info**.
   La EPG corta solo se consulta para canales TV y puede ser genérica,
   inexistente o contener datos incorrectos; **Info** muestra los
   detalles disponibles del proveedor.
5. **Explorar API** permite inspeccionar y exportar respuestas filtradas
   del proveedor. Evita compartir datos sensibles.

### 3. Parrilla de eventos deportivos y multideporte

1. En **Xtream Codes → TV**, selecciona una categoría de eventos
   (el identificador **226** corresponde solo al ejemplo estudiado).
2. Pulsa **Parrilla de eventos…**. La aplicación consulta esa
   categoría, interpreta nombres de partidos y consolida emisiones
   alternativas. La ventana es una **agenda cronológica**, no una EPG
   tradicional: el proveedor no facilita una duración fiable.
3. Elige un **Día** y filtra por equipo/texto, **País** o
   **Competición** o **Deporte**. Las columnas actuales son **Hora**, **Encuentro**,
   **Competición**, **Señales** y **Observaciones**. Las fechas y horas
   corresponden a la zona de visualización configurada.
4. Selecciona un partido y revisa sus alternativas. El valor
   **Calidad no indicada** *no* significa HD. Elige una emisión y
   pulsa **Reproducir emisión**. Se reutilizan mpv/Google Cast según
   la selección activa en la ventana principal.
5. **Actualizar** vuelve a consultar el servidor. La opción
   **Incluir registros antiguos** muestra fechas anómalas que
   normalmente se ocultan.
6. La columna **Observaciones** muestra **Hora de emisión probable**
   únicamente para fechas inferidas con `added`; queda vacía para
   fechas declaradas por el proveedor o corroboradas entre formatos.
   El panel de detalle conserva el nivel de confianza y la procedencia.
   Estas etiquetas indican la evidencia disponible, no certifican el
   horario real ni el estado de emisión.

### 4. Configuración de zonas horarias

En la sección Xtream selecciona **Zonas horarias…**. Hay tres campos
independientes:

| Campo | Valor inicial | Uso |
| --- | --- | --- |
| Mostrar eventos en | `Europe/Madrid` | Hora y día que aparecen en la parrilla |
| Origen: nombres con fecha completa | `UTC` | Interpretar nombres que incluyen fecha |
| Origen: nombres solo con HH:MM | `America/New_York` | Interpretar nombres compactos |

**Importante:** las dos zonas de origen son **hipótesis extraídas de la
muestra**, no información confirmada por el proveedor. Pueden necesitar
ajustes con otra categoría o proveedor. Las zonas se introducen como
identificadores IANA y se aplican al pulsar **Actualizar** en la
parrilla. Se guardan en
`~/.config/iptv-video/events-settings.json`, sin credenciales.

`added` es el instante de alta de la entrada, **no la fecha de
emisión**. Si falta fecha en el nombre, se utiliza como referencia
probable; coincidencias entre fuentes permiten reforzar esa
inferencia. No se fabrican horas de finalización, resultados,
duración ni estado «En directo».

### 5. Exportación, diagnóstico y privacidad

- En una categoría de **TV** seleccionada, **Exportar eventos JSON…**
  produce el esquema `iptv-events-v3`: `events` consolidados,
  `records_processed`, `records_available`,
  `original_event_groups` y `cross_format_pairs_merged`.
  Cada partido conserva `streams`, `stream_id`, `num`,
  `added`, calidad, advertencias, nombres originales y
  `source_variants` si se unieron formatos. El ejemplo del
  11/12/2026 generó **52 encuentros a partir de 98 streams**;
  las cifras cambiarán con cada actualización del servidor.
- La búsqueda y exportación limitan el volumen mostrado/procesado;
  si se indica truncamiento, el JSON no representa necesariamente
  toda la categoría.
- **Exportar diagnóstico VOD…** permite investigar el
  comportamiento de películas/episodios en Cast; no demuestra que
  la imagen del televisor avance correctamente.
- Registro general: `~/.local/state/iptv-video/iptv.log`.
  **No compartas URLs de emisión, listas privadas, contraseñas ni
  capturas que muestren credenciales.** Los enlaces Xtream se
  construyen al reproducir; no se incluyen en el JSON de eventos.

## Módulos útiles para mantenimiento

| Módulo | Responsabilidad |
| --- | --- |
| `app.py` | Ventana principal, mpv y Google Cast |
| `xtream_browser.py` | Catálogo Xtream y accesos a la parrilla/exportación |
| `xtream_search.py` | Búsqueda y metadatos de los canales |
| `xtream_epg.py` | Consulta opcional de EPG corta |
| `events_normalizer.py` | Extraer equipos, hora, fecha y competición del nombre |
| `events_espn.py` | Extraer eventos multideporte con EST/EDT explícitos, plataforma e idioma |
| `events_schedule.py` | Fechas inferidas, países y conversiones de zona horaria |
| `events_merge.py` | Fusionar con prudencia los dos formatos de un mismo partido |
| `event_grid.py` | Interfaz de la parrilla, filtros y selección de emisiones |

Pruebas: `test_events_normalizer.py`, `test_events_schedule.py`,
`test_events_merge.py`, `test_event_grid.py`, además del conjunto
`test_*.py`. Ante un problema, guarda primero una muestra JSON
**sin secretos** e intenta reproducirlo en una prueba automatizada.

---

## Ampliación multideporte: eventos ESPN+ con EST (rama v17)

El proveedor presenta en algunas categorías etiquetas como
`2:50 PM EST Elche CF vs. Sevilla FC (Matchday #16) 12/11 [ESPN+]`.
`events_espn.py` las interpreta sin consultar una EPG externa:

- `EST` se interpreta como **UTC−05:00 fijo** (y `EDT` como
  **UTC−04:00 fijo**, si apareciera). No se emplea la zona de origen
  configurada para los formatos futbolísticos anteriores. La hora se
  convierte a `Europe/Madrid` o la zona de visualización que hayas elegido.
- La fecha `12/11` contiene **mes y día, pero no año**. Se toma el
  año más cercano a la marca temporal `added` únicamente si la
  distancia no supera **60 días**; el año sigue siendo una **inferencia**,
  y se conserva la advertencia `ano_inferido_desde_added`.
  Sin `added` válido no se inventa el año y la entrada no aparece
  como programación fechada.
- Se extraen `sport`, `event_type` (partido, torneo, programa,
  rueda de prensa u otro), `platform` y, cuando aparece
  `En Español-`, el idioma de la **emisión**.
  Se reconocen con indicios explícitos fútbol, hockey sobre hielo,
  golf y dardos. Un partido universitario sin identificación
  suficiente mantiene `sport=null` en lugar de atribuirle baloncesto.
- La **parrilla** dispone de un filtro **Deporte**, con
  **Sin identificar** para eventos que no pueden clasificarse.
  La sección de detalle muestra el deporte y la fuente cuando
  están disponibles.
- Se agrupan señales con el mismo evento y hora, aunque una indique
  `En Español-`. No se confunden señales que empiezan en
  minutos diferentes, como las dos coberturas de Elche–Sevilla.
  **Todavía no se fusionan diferentes categorías Xtream**.
- Con los **54 registros de la muestra de categoría 330** se obtienen
  **49 eventos programados**, **53 emisiones** conservadas y
  **una entrada informativa sin horario**. Tres duplicados de
  hockey y dos emisiones simultáneas de Almería–Albacete en
  diferentes idiomas se han agrupado correctamente. Es un
  resultado de la muestra, no un censo permanente del proveedor.

Para comprobarlo, selecciona **Xtream Codes → TV → categoría 330 →
Parrilla de eventos…**. Comprueba los partidos de hockey de la madrugada
del día 12 (hora de Madrid) y filtra por **Golf**, **Dardos**,
**Fútbol** o **Sin identificar**.

Las conversiones no prueban que el canal efectivamente se emita,
y la aplicación no establece duraciones ni estados «En directo».

## Historial de desarrollo y notas técnicas

## Cambios v11

- En Información del elemento seleccionado aparece la URL completa, con botón para copiarla. **Atención:** algunas URL incluyen usuario y contraseña.
- Cast: rutas `.ts`, `.m2ts` y enlaces de formato desconocido emplean automáticamente FFmpeg/HLS aunque esté elegido Directo. MP4 y M3U8 siguen usando Directo.
- Si falla HLS, revisar solicitudes al servidor temporal, cortafuegos y trazas FFmpeg.

# IPTV Vídeo Ubuntu — v10

## Cambios de esta versión

- Número de versión visible en la esquina inferior derecha.
- Entrada independiente **Reproducir enlace directo**: acepta URL HTTP(S) de un flujo MP4, HLS (`.m3u8`), MPEG-TS u otro formato compatible. No altera la lista M3U cargada. Utiliza el procesador elegido (mpv local o Google Cast).
- Registro de conexión/receptor Cast, tipo MIME y estado de reproducción.
- En **Compatible (FFmpeg/HLS)**, el registro muestra cuándo se abre el servidor HLS temporal y si el televisor solicita la lista o los segmentos.

**Diagnóstico:** que aparezca el icono Cast en el televisor indica que se ha iniciado el receptor, no que el contenido se pueda descargar/decodificar. Prueba primero la URL directa `https://storage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4` en modo **Directo**. Después una URL de emisión real en **Compatible (FFmpeg/HLS)**. Consulta `~/.local/state/iptv-video/iptv.log`, sin compartir credenciales.

Si la TV no solicita ningún segmento en modo compatible, revisa firewall y conectividad desde Google TV al servidor HLS temporal de Ubuntu. No abras puertos a Internet: la función está destinada a la red local.

---

# IPTV Vídeo para Ubuntu — v6

Explorador de listas M3U/M3U Plus, tanto desde URL como desde archivos locales voluminosos, con reproducción de vídeo en una ventana de `mpv`.

## Requisitos

```bash
sudo apt update
sudo apt install python3 python3-tk mpv
```

## Ejecución

```bash
python3 app.py
```

## Cambios en v4

- Los **archivos locales** se leen incrementalmente (bloques de 64 KiB), sin `read_bytes()` para el fichero completo.
- Los canales se muestran a medida que se leen y pueden reproducirse antes de finalizar la carga.
- Barra textual de progreso con MB y porcentaje para archivos locales; para URL también cuando el servidor facilita `Content-Length`.
- **Cancelar carga** preserva los canales ya incorporados.
- Se muestran como máximo **3000 coincidencias** en la tabla por motivos de rendimiento, aunque todos los canales cargados se mantienen en memoria y se incluyen en la búsqueda. Acota mediante el filtro de grupo o texto si hay más de 3000 coincidencias.
- Tamaño máximo permitido: 512 MiB. Es un límite de seguridad, no una promesa de rendimiento ilimitado: con cientos de miles de canales puede haber consumo elevado de RAM.

## Diagnóstico

El botón `Diagnóstico` muestra el registro de errores. Registro en `~/.local/state/iptv-video/iptv.log`. No compartas URLs con claves, usuarios ni contraseñas.

## Consideraciones

- En archivos locales, la primera fila aparece tras encontrar una entrada M3U completa.
- Una URL puede tardar en empezar a producir resultados si el proveedor prepara el contenido antes de enviarlo.
- Las URLs de los streams pueden contener credenciales: trata los archivos y registros como información privada.
- El archivo `index.ts` puede ser una lista M3U a pesar de su extensión; el contenido determina el formato.


## Nuevo en v5: Procesador → Google Cast

Esta versión añade un desplegable **Procesador**, similar al de VLC, con modo **Local (mpv)** y detección de **Chromecast / televisores Google Cast**.

### Instalar (Ubuntu)

`python3-tk`, `python3-venv` y `mpv` son dependencias del sistema:

```bash
sudo apt update
sudo apt install python3 python3-tk python3-venv mpv
cd iptv_audio_ubuntu
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements-cast.txt
.venv/bin/python app.py
```

Si no deseas usar Google Cast, puedes seguir ejecutando `python3 app.py` sin instalar el paquete opcional.

### Uso

1. Asegura que Ubuntu y Chromecast estén en la misma red local (sin aislamiento Wi-Fi).
2. Pulsa **Buscar dispositivos**; selecciona el Chromecast encontrado en **Procesador**.
3. Selecciona un canal y pulsa **Ver vídeo**.
4. Para volver al PC, elige **Local (mpv)** y reproduce un canal.
5. **Detener** ordena detener el Cast iniciado por la aplicación.

### Límites técnicos

* Compatible **únicamente con Google Cast**, no DLNA/UPnP, AirPlay ni Miracast. No transcodifica flujos.
* El dispositivo reproduce **directamente la URL**: debe poder acceder por su cuenta al servidor y aceptar el protocolo, códecs y contenedor.
* IPTV `.ts`, servidores que dependen de cookies/cabeceras, enlaces `localhost`, URLs caducadas o certificados no admitidos pueden fallar aunque `mpv` reproduzca el canal. El tipo MIME se deduce por la extensión y puede ser incorrecto para ciertos proveedores.
* Recibir confirmación de envío de la orden **no garantiza** que el televisor esté reproduciendo. La reproducción real necesita verificación en el receptor.
* La dirección enviada al Chromecast puede contener tokens de acceso: úsalo solo en redes y dispositivos de confianza. No compartas registros ni listas privadas.

## Nuevo en v6: Google TV / Android TV — modo compatible

Esta versión ofrece dos modos, junto al selector **Procesador**:

- **Directo (menos CPU):** envía la URL al televisor. Se recomienda probar primero.
- **Compatible (FFmpeg/HLS):** el PC recibe el flujo, lo transforma a H.264/AAC (máximo 720p) y lo publica temporalmente como HLS mediante HTTP en la red local. Puede funcionar con emisiones MPEG-TS o códecs que no reproduzca el modo directo. Consume más CPU y añade latencia.

Instala también FFmpeg:

```bash
sudo apt install ffmpeg
```

En el modo compatible, el televisor debe poder llegar **por HTTP a la IP LAN de Ubuntu**. Comprueba el cortafuegos (`ufw`), el aislamiento de dispositivos del Wi-Fi y que ambos están en la misma red. La aplicación abre un puerto TCP aleatorio mientras está activa la emisión; no abras puertos del router hacia Internet. El acceso HLS utiliza un identificador aleatorio temporal: es un control básico de acceso, **no cifra el vídeo**. Utiliza una red local de confianza.

El arranque de FFmpeg puede tardar unos segundos; el PC debe permanecer encendido. El botón **Detener** libera el proceso, apaga el servidor y elimina los segmentos temporales. Esta versión no soporta DRM, autenticaciones que requieran cabeceras/cookies personalizadas, flujos UDP/RTSP para Cast, ni garantiza la reproducción de todas las emisiones. Google Cast informa de la aceptación de una orden, no de la reproducción correcta: verifícalo en el televisor.

**Pruebas sugeridas:** primero un canal en modo Directo; si hay pantalla negra, cambia a Compatible. Si no hay imagen, consulta **Diagnóstico** y prueba que Ubuntu puede reproducir la emisión con mpv. Si el televisor no alcanza el PC por red local, HLS no funcionará.

No compartas URLs de reproducción que contengan credenciales. La aplicación no almacena las URLs completas en el registro, pero el proceso FFmpeg recibe la URL y el sistema operativo podría mostrarla en herramientas de inspección de procesos.


## Diagnóstico Google TV (v7)

El programa ahora registra los cambios `UNKNOWN / BUFFERING / PLAYING / IDLE` y el
`idle_reason` del receptor durante los primeros 22 segundos. `Envío solicitado`
no confirmaba la reproducción en versiones anteriores. Revisa el botón Diagnóstico
o `~/.local/state/iptv-video/iptv.log`.

**Prueba de control:** usa una lista M3U local con una única entrada de vídeo MP4
público compatible para distinguir problemas de Google Cast de incompatibilidad
con el IPTV. No publiques URLs IPTV completas ni credenciales al compartir el log.

**Modo compatible:** el televisor debe poder abrir HTTP en el puerto temporal
del ordenador. Verifica la misma LAN, la ausencia de aislamiento Wi-Fi y el
cortafuegos UFW; el descubrimiento mDNS por sí solo no garantiza ese acceso.

## Corregido en v8: vida útil de Google Cast / Zeroconf

La v7 cerraba el navegador Zeroconf al acabar la búsqueda, pero conservaba
objetos de conexión dependientes de él. Además, intentaba reutilizar conexiones
fallidas. La v8 conserva el servicio de descubrimiento, crea un objeto de
conexión nuevo en cada intento y desconecta los anteriores. Los cierres se
realizan también al terminar la aplicación.

Diagnóstico independiente (sin IPTV):

```bash
python google_tv_probe.py
```

Se enviará un MP4 público a la TV seleccionada. Esta prueba permite aislar
los problemas de conectividad Cast de los problemas de compatibilidad IPTV.
No garantiza que todos los modelos/firmwares Google TV acepten el contenido.

### Versión 12 — mantener posición y tamaño de la ventana mpv

Al reproducir otro canal en **Local (mpv)**, la aplicación reutiliza el mismo proceso
mpv mediante un socket IPC Unix privado y el comando `loadfile <URL> replace`.
Por ello se conservan la posición, las dimensiones y el estado de ventana completa.
Si mpv se ha cerrado, se inicia una ventana nueva; si IPC falla, se reinicia
el reproductor y el problema se registra en el diagnóstico. Para cerrar la
ventana local, utiliza **Detener**. El comando funciona igualmente para un enlace
M3U o una URL directa. El socket IPC se elimina al detener el reproductor.


## Diagnóstico de reproducción Google Cast

Al reproducir en un Chromecast, IPTV muestra **Salida efectiva** debajo de los controles.
Si se elige **Directo** pero el origen es MPEG-TS (`.ts`) o el formato es desconocido,
la interfaz informa de que se utiliza **Directo → Compatible automáticamente**; para
otros contenedores conocidos se envía la URL directamente al receptor.

Antes de ejecutar una conversión FFmpeg/HLS se intenta una comprobación HTTP
`HEAD` (hasta 3 segundos) contra el recurso del canal. Esto **no descarga vídeo**
ni sustituye la petición real del reproductor. Solo rechaza anticipadamente
respuestas explícitas 502, 503 o 504. Muchos servidores Xtream no permiten HEAD:
en caso de 403, 404, 405, redirecciones o errores de red se continúa con FFmpeg,
para evitar bloquear canales compatibles que responden de otra manera al GET.

Los fallos se distinguen en la interfaz:
- **Origen IPTV:** HTTP 502/503/504, 401/403 o 404/410 cuando FFmpeg indica
  explícitamente el estado.
- **FFmpeg / códec:** errores reconocidos de decodificación/conversión.
- **Conexión Google Cast:** fallo al iniciar la sesión o comunicarse con el receptor.
- **Receptor Google Cast:** `IDLE/ERROR` o `LOAD_FAILED` indica que no se pudo
  reproducir; podría deberse a códecs incompatibles, URL inaccesible o errores
  del receptor. **No permite confirmar por sí solo una incompatibilidad de códec.**

El diagnóstico no muestra URLs Xtream privadas ni contraseñas. El resultado de
HEAD es indicativo; el servidor puede responder de manera distinta a GET.
Los fallos de mpv local siguen requiriendo una comprobación independiente.


## PR #10 — Estabilidad de Chromecast antiguo (experimental)

El selector **Modo** incorpora la tercera opción **Compatible (HLS estable)**.
No cambia el modo **Directo** ni el modo **Compatible (FFmpeg/HLS)** existente.

| Perfil HLS | Duración objetivo del segmento | Segmentos en lista | Segmentos antiguos adicionales |
| --- | ---: | ---: | ---: |
| Compatible normal | 2 s | 6 | 3 |
| Compatible (HLS estable) | 3 s | 12 | 8 |

El perfil estable aumenta la ventana de disponibilidad de los segmentos para
Chromecast antiguos que se retrasen al descargarlos; consume más almacenamiento
temporal y puede aumentar la latencia. Los valores son una hipótesis de ajuste,
no una promesa de que desaparezcan todas las congelaciones.

**Monitor Cast:** bajo los controles se muestra continuamente si FFmpeg sigue
activo, si genera segmentos recientes y cuándo fue la última solicitud **atendida
correctamente** del Chromecast. No se interpreta un 404 como descarga exitosa.
Tras un margen inicial de 45 segundos, se avisa si los segmentos quedan obsoletos
(30 s) o el receptor deja de solicitarlos (40 s). Son umbrales iniciales
conservadores, susceptibles de ajuste tras las pruebas. El monitor también
consulta el estado Cast; un estado `PLAYING` por sí solo no certifica que haya
fotogramas visibles.

El botón **Reconectar Cast** permite reiniciar la última sesión Cast
**manualmente**, reutilizando el destino y contenido anterior. No ejecuta
reintentos automáticos para evitar bucles, límites de conexiones del proveedor o
cambios imprevistos de canal. Al pulsar **Detener**, cambiar de canal o cerrar la
aplicación se cancela el monitor de la sesión anterior.

**Prueba sugerida:** comparar en el mismo canal, durante varios minutos, primero
el perfil Compatible normal y después HLS estable. Mantener
`+ Local (mpv)` desmarcado. Si se congela, anotar si siguen generándose
segmentos, si Chromecast sigue solicitándolos y si se recupera tras pulsar
Reconectar. No compartir enlaces Xtream que contengan credenciales.


### PR #10 — Segunda iteración: recuperación escalonada y perfil ligero

Tras observar congelaciones en los tres modos con Chromecast antiguo, la
aplicación incorpora una **segunda iteración experimental** de recuperación.
La PR #10 sigue en borrador y requiere validación real antes de fusionar.

- **Registro de cortes:** cuando el monitor detecta interrupciones, registra el
  inicio, duración y resultado de recuperación (natural, recarga de receptor,
  reinicio completo o interrupción sin resolver al detener). No guarda URLs,
  usuarios ni contraseñas. El mensaje del monitor refleja la duración del corte
  actual y del último recuperado. Se trata de salud de los segmentos/estado
  Cast: no certifica fotogramas visibles.
- **Auto-recuperar:** casilla activada inicialmente; desactivarla evita nuevas
  actuaciones automáticas. Respeta las órdenes de detener y cambiar de canal.
  Tras 15 s sostenidos de problema del receptor, intenta **una sola recarga Cast**
  reutilizando el servidor HLS; si se prolonga hasta 35 s, reconstruye la
  sesión completa. Si FFmpeg se detiene o deja de crear segmentos, espera 20 s
  desde el aviso y reconstruye FFmpeg/HLS. En ambos casos impone 20 s de
  enfriamiento por intento y **un máximo de dos reinicios completos por 10 min**.
  No hay reintentos infinitos; los fallos automáticos no provocan ventanas
  modales repetidas.
- **Compatible (Vídeo ligero 480p):** perfil experimental independiente que
  emplea H.264 a 854×480 máx., 25 fps, ~1,2 Mbps de vídeo y 96 kbps de audio;
  reutiliza el búfer HLS estable (3 s / 12 segmentos / 8 antiguos). El modo
  Compatible estándar conserva sus valores originales.
- **Recomendación:** compara primero Compatible normal frente a Vídeo ligero,
  con `+ Local (mpv)` desactivado, anotando cuánto tarda en congelarse y si
  aparece `recuperación natural`, `receiver` o `full` en el monitor.

**Precaución:** Google Cast puede informar `PLAYING` aunque la imagen no
avance. Un monitor que ve segmentos activos mide actividad de red, no prueba
que el vídeo siga mostrando nuevos fotogramas. Para distinguir un bloqueo de
decodificación persistente hará falta correlacionarlo con observaciones reales
en el televisor.


## PR #11 (v16 beta) — Diagnóstico y reproducción VOD (películas / episodios)

Esta versión experimental distingue explícitamente **TV**, **películas** y
**episodios** obtenidos por Xtream; no cambia los perfiles de TV.

- **Google Cast directo VOD:** solicita `BUFFERED` en lugar de `LIVE`.
  Chromecast continúa decidiendo si el contenedor y códecs son compatibles.
- **Google Cast con FFmpeg/HLS VOD:** añade `-re` antes de la URL de entrada.
  La lectura del archivo se regula aproximadamente a la velocidad del vídeo
  para evitar que FFmpeg produzca segmentos muy por delante del televisor y
  los elimine antes de su descarga. **La salida sigue siendo HLS deslizante
  tipo LIVE**, ya que no se genera una lista VOD estática y buscable.
- **Instrumentación:** FFmpeg publica valores numéricos de progreso
  (velocidad, fps y tiempo generado), el servidor HLS contabiliza códigos
  HTTP (incluyendo 404), el monitor registra cambios de estado Cast,
  posición del receptor cuando la informa y duración de las interrupciones.
- **Exportación:** el botón `Exportar diagnóstico VOD…` guarda un JSON
  limitado a las últimas 720 muestras (aprox. una hora a 5 s/muestra),
  con contadores HTTP y eventos. Excluye URL, contraseña, usuario,
  título, IP del Chromecast y nombres de proveedores. También puede
  exportarse durante la reproducción.
- **Precaución:** por ahora la **recuperación automática está desactivada
  para películas y episodios** aunque esté marcada la casilla global, porque
  reconstruir el HLS deslizante reiniciaría el vídeo desde el principio.
  El botón manual `Reconectar Cast` sigue disponible, pero puede reiniciar
  la película. Recuperar la posición y un HLS VOD buscable quedan para una
  segunda etapa tras estudiar estos datos.

### Prueba recomendada

1. Selecciona película/episodio y Chromecast, con `+ Local (mpv)` desmarcado.
2. Prueba **Directo** en un MP4 y después **Compatible (HLS estable)**.
3. Cuando aparezca una congelación, espera unos segundos y utiliza
   `Exportar diagnóstico VOD…` antes de detener, o inmediatamente después.
4. Compara `http_response_counts` (especialmente 404), `ffmpeg.speed`,
   `ffmpeg.output_seconds`, `receiver_position_s`, cambios de
   `receiver_state` y `producer_ahead_estimate_s`. La última cifra es
   una aproximación, no una medida exacta de la caché del Chromecast.
5. Compara un contenido corto y uno largo. La lectura `-re` es una
   hipótesis a validar; no se ajusta automáticamente ningún búfer por ahora.

El informe recopila actividad de red y reproducción, pero **no puede demostrar
que el fotograma visible esté avanzando**. Este diagnóstico es la base para
decidir después si interesa caché adaptativa, control de descarga, HLS con
búsqueda o recuperación de posición sin reiniciar.


## Xtream — Pestañas EPG | Info y ventana API ampliada (rama EPG)

- **Explorar API:** tamaño inicial adaptado a la pantalla y botones
  `Enviar GET`, `Copiar JSON filtrado` y `Exportar JSON filtrado`
  anclados abajo para mantenerlos visibles incluso con una ventana más baja.
- **Botón derecho sobre un canal Xtream:** abre una ventana de dos pestañas.
  `EPG` es la pestaña seleccionada por defecto y lanza, de manera asíncrona,
  `action=get_short_epg&stream_id=<id>&limit=10` con el `stream_id`
  numérico del canal, aprovechando las credenciales ya cargadas del perfil.
  Muestra inicio/fin local, título y descripción, decodificando textos
  Base64 habituales de Xtream cuando corresponde. Si el servidor no ofrece
  programación se muestra un aviso sin impedir usar la otra pestaña.
- **Info:** conserva el contenido actual de la ficha Xtream con ocultación
  de URLs y datos sensibles. Su consulta es independiente de la petición EPG.
- **Películas y episodios:** `EPG` informa que no aplica esta operación;
  `Info` sigue mostrando la ficha habitual. No se envían peticiones EPG
  con identificadores de película o serie.
- **Privacidad:** las respuestas se filtran mediante `request_api()`,
  que limita tamaño, impide redirecciones y oculta credenciales/URLs.
  No se imprimen URLs privadas en errores.

Prueba en Ubuntu: selecciona un canal de **TV** dentro de Xtream, botón
derecho y comprueba la pestaña EPG con los diez registros que entregue el
servidor; después abre Info. Comprueba también un canal sin programación
y una película. El repositorio no incluye credenciales para pruebas reales.


## Eventos deportivos del proveedor: normalización para la futura parrilla

El módulo `events_normalizer.py` transforma registros de `get_live_streams`
con los eventos contenidos en su campo `name`, **sin consultar EPG ni
requerir acceso a redes externas**. Está diseñado para procesar múltiples
categorías Xtream; no depende de `category_id=226`.

- **Formato con fecha completa:** `Football Event 03ⓧ: Saudi Arabia,
  Saudi Professional League | Al Kholood vs. Al Hilal Rijad | Friday,
  11 December 2026 14:50`. Extrae fecha ISO, hora, país (si existe),
  competición y equipos. También admite títulos `Bundesliga 01ⓧ`,
  `La Liga 01ⓧ`, etc.
- **Formato compacto:** `09:50 ◘ Al Kholood vs. Al Hilal ◘ Saudi Pro League ◘`.
  Extrae la hora, equipos y competición; **no inventa fecha ni zona
  horaria**. La variante `SD` se marca como calidad de la emisión.
- **Alternativas:** se agrupan registros con igual formato, fecha,
  hora, competición y partido, sin perder `stream_id`, `num` y calidad.
  En esta primera etapa se conservan separados; la segunda agrupación
  posterior combina coincidencias corroboradas sin perder `stream_id`.
- **Advertencias:** fecha ausente, nombre no interpretable, discordancia
  entre día de la semana y fecha, o evento anterior a la fecha de
  referencia. La fecha pasada permanece en los datos para auditoría.
- **Campos de la futura parrilla:** `date`, `time`, `timezone=None`,
  `competition`, `country`, `home`, `away`, `streams`,
  `warnings`. La fecha/hora final de emisión es `end_time=None`
  mientras el proveedor no la ofrezca.

En la muestra **EventsforFootball.txt (11/12/2026)** se obtienen 98
registros, 62 eventos agrupados (41 con fecha completa y 21 con hora
únicamente) y 36 alternativas adicionales. Entre esas alternativas
hay emisiones duplicadas y variantes SD. **Estos resultados son de la
muestra adjunta, no un censo de eventos reales ni una verificación de
los horarios.**

El módulo permanece desacoplado de la interfaz; el enriquecimiento de
horarios y la parrilla se describen en las secciones posteriores.

### Enriquecimiento de fechas, países y husos (fase previa a parrilla)

`events_schedule.py` añade a las salidas de `events_normalizer.py`:

- `added` es un instante Unix de creación, **no la fecha del partido**.
  En la muestra del 11/12/2026 hay tres valores (12:32:01, 12:35:32
  y 13:11:31 UTC), correspondientes a 41, 29 y 28 registros.
- Cuando el nombre solo tiene hora, la fecha del día local de `added`
  se utiliza como **hipótesis probable**, no como fecha confirmada.
  `date_confidence=probable` y `date_source=inferencia_desde_added`.
  Un cruce con otro registro fechado del mismo partido y el mismo instante
  permite `date_confidence=alta`. Si no hay un `added` válido, se
  conserva la fecha vacía.
- País por competición: diccionario conservador de ligas inequívocas;
  nombres ambiguos como `Bundesliga` o `Premier League` sin país
  explícito quedan sin asignar. País explícito del proveedor prevalece.
- Para cambiar zonas horarias en la aplicación: seleccionar **Xtream
  Codes → Zonas horarias…**. Valores iniciales **Europe/Madrid** para
  mostrar, **UTC** para el formato fechado y **America/New_York** para
  los nombres `HH:MM`. Las dos últimas zonas son **hipótesis de la
  muestra** (dos lotes con cinco horas de diferencia en diciembre), no
  datos garantizados por el proveedor. Introduce cualquier zona IANA
  admitida en el campo editable. Se guarda en
  `~/.config/iptv-video/events-settings.json` sin contraseñas.
- En el navegador Xtream, seleccionar categoría de TV y pulsar
  **Exportar eventos JSON…** para obtener un archivo de registros
  agrupados, datos de fecha/confianza, zona de origen, día/hora en la
  zona de visualización y alternativas `stream_id`, sin URLs de
  reproducción ni credenciales. Se respeta el límite del buscador
  (3000 entradas) y se señala el truncamiento.

**Limitaciones**: la duración no se conoce, la fecha de `added`
no demuestra que el partido sea de ese día y los horarios no están
verificados por un calendario externo. Para otras categorías/proveedores
se deben revisar las zonas de origen, que pueden ser diferentes.

### Segunda agrupación: un encuentro, múltiples alternativas (fase 1 final)

La salida del normalizador se consolida con `events_merge.py`.
Se emparejan únicamente registros de **formato fechado y compacto** cuando:

- El evento compacto ya fue **corroborado contra uno fechado**
  (`date_source=cruce_con_evento_fechado`).
- Coinciden **exactamente** el instante convertido a la zona de
  visualización y el identificador de categoría Xtream.
- Coinciden ambos equipos con las reglas conservadoras actuales. Los
  alias explícitos `Al Ittihad [Jeddah]`, `Al Ahli [Jeddah]`,
  `UD Almería` y `Albacete Balompié` cubren las diferencias conocidas
  de los dos lotes del fichero de ejemplo.
- No hay más de un candidato: ante una correspondencia ambigua,
  **no se fusiona**.

Se conserva cada `stream_id`, su `num`, `added` y `quality`,
junto a los nombres originales, advertencias y detalles de ambas
fuentes (`source_variants`). La salida del navegador Xtream pasa a
`schema=iptv-events-v3` e informa `original_event_groups` y
`cross_format_pairs_merged`. No contiene URLs privadas.

**Validación sobre la muestra del 11/12/2026**: 98 streams, 62 entradas
normalizadas iniciales, **10 parejas fusionadas y 52 encuentros**.
Ninguna de las 98 alternativas de reproducción se pierde. Las horas
de origen siguen siendo configurables y el resultado sigue siendo
una interpretación de los metadatos del proveedor, no una EPG oficial.
La parrilla actual utiliza la misma estructura `events` del JSON v3.

### Parrilla de eventos Xtream (primera versión)

Desde la pestaña **Xtream Codes**:

1. Conectar un perfil, elegir **TV** y seleccionar la categoría de
   eventos del proveedor (por ejemplo `226` de la muestra de prueba).
2. Pulsar **Parrilla de eventos…**. Se abre una ventana independiente
   que consulta la categoría en segundo plano, normaliza las fechas y
   agrupa los partidos con sus distintas señales.
3. Elegir **Día**, buscar equipos y filtrar por **País** o
   **Competición**. Las horas y los días se muestran en la zona de
   visualización configurada (por defecto `Europe/Madrid`).
4. Seleccionar un encuentro, elegir una señal y pulsar
   **Reproducir emisión**. El canal se envía al reproductor Xtream ya
   existente, incluyendo su salida/casting configurado.
5. **Actualizar** vuelve a leer los datos del proveedor; **Zonas
   horarias…** abre la configuración existente (tras guardar, pulsar
   **Actualizar** para recalcular la parrilla).

La agenda muestra la **hora de inicio** y no inventa la duración ni
califica un evento de `En directo` únicamente porque su hora haya
pasado. Presenta tres orígenes de fecha (declarada, corroborada o
probable), señala cuando el horario depende de una zona de origen
configurada y **no atribuye resolución HD** a streams sin información
de calidad. Los registros con advertencia
`fecha_muy_anterior_a_added` están ocultos por defecto; se consultan
marcando **Incluir registros antiguos**.

La carga de red y la normalización se realizan fuera del hilo Tk.
No se guardan las URLs privadas en la parrilla, exportaciones ni
registros de diagnóstico: la URL se crea solo al reproducir y se
entrega al reproductor actual. Los fallos de red/playback aparecen
sin publicar las credenciales.

La interfaz es una **agenda cronológica**, no una EPG con duración
estimada. Sus columnas son **Hora**, **Encuentro**, **Competición**,
**Señales** y **Observaciones** (solo `Hora de emisión probable`
para fechas inferidas). El código de presentación está en `event_grid.py`, con
filtros y ordenación probados en `test_event_grid.py`. Es una primera
versión para validación manual con el servidor y el reproductor.
