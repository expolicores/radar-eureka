# Eureka Nacional · Uso diario

Guía mínima para usar el panel nacional, registrar revisiones y pedir el
siguiente lote. Todo funciona sin conexión: ningún comando de esta guía
consulta el feed, inventaria, descarga ni hace POST. Las operaciones
reales siguen necesitando una autorización expresa.

Los comandos se ejecutan en PowerShell. Para no repetir la ruta, defina
una vez por sesión:

```powershell
$eureka = "C:\Users\juank\Desktop\EUREKA NACIONAL\backend\scripts\eureka_nacional.ps1"
```

Si PowerShell bloquea scripts locales, use
`powershell -ExecutionPolicy Bypass -File $eureka …` con los mismos
argumentos.

## 1. Regenerar y abrir el panel

```powershell
& $eureka panel
```

Consolida todas las corridas guardadas y abre `panel.html` en el
navegador. El archivo queda en
`.local\eureka-nacional-spike\panel\panel.html` y puede abrirse
directamente después. Use `-NoAbrir` para solo regenerarlo.

El panel abre en la pestaña **Requieren atención**: procesos abiertos con una
señal favorable o con incertidumbre, analizados y sin revisión humana. Cada
fila muestra:

- la señal;
- la fecha y hora de cierre;
- la cláusula y la página (declaración favorable, OCR focalizado o mención
  condicionada);
- las páginas leídas del rector;
- los documentos faltantes;
- el motivo de la revisión;
- el enlace al expediente.

Al registrar una revisión, el proceso sale de esta pestaña, pero sigue
visible en las demás.

Además hay cuatro pestañas:

- **Abiertos**: procesos con cierre futuro. Los que cierran en menos de
  6 horas llevan la marca **Urgente** y el filtro «Solo urgentes».
- **Vigencia por confirmar**: procesos sin fecha de cierre conocida. No
  se dan por abiertos, pero no se pierden.
- **Histórico**: cerrados o vencidos. Nunca se borran.
- **Descartes comerciales**: fuera del perfil comercial vigente.

Cada fila muestra por separado:

- el hallazgo visible;
- el estado formal del clasificador;
- la revisión humana, con la conclusión sobre experiencia y la
  valoración comercial;
- el estado documental (incluido «bloqueado por tamaño») y el enlace al
  expediente SECOP.

Al hacer clic en una fila se ven la evidencia (página y texto), la
versión y procedencia del análisis, el resultado anterior si fue
actualizado y el historial de revisiones.

## 2. Registrar una revisión humana

```powershell
& $eureka revisar CO1.NTC.11292238 -Experiencia sin_exigencia -Comercial interesante -Nota "Invitación p. 2: no se exige experiencia."
```

- `-Experiencia`: `sin_exigencia`, `exige` o `sin_determinar`.
  Opcional.
- `-Comercial`: `interesante`, `no_interesante` o `pendiente`.
  Opcional, pero hay que indicar al menos una de las dos.
- Para SECOP I, el proceso se indica como `secop1:26-13-14853757` o solo
  con la constancia, `26-13-14853757`.
- Otros argumentos opcionales:
  - `-Nota "…"`;
  - `-Evidencia "p. 12: …"` y `-Documento "Invitación"`, que aceptan
    varios valores separados por comas;
  - `-Fecha 2026-11-28`.
- Para corregir una conclusión anterior distinta, agregue
  `-Reemplazar`. La anterior queda en el historial.
- El comando rechaza procesos inexistentes, revisiones repetidas y
  textos con referencias del perfil o del proveedor.

Para ver el historial:

```powershell
& $eureka revisiones CO1.NTC.11292238   # un proceso
& $eureka revisiones                     # todas
```

Una revisión nunca cambia el estado formal del clasificador, la
categoría del hallazgo ni MPNE. Se muestra aparte, y una revisión
favorable hace destacar el proceso.

## 3. Actualizar el panel después de una revisión

`revisar` regenera el panel automáticamente. Basta con recargar la
página en el navegador (F5). Para regenerarlo a mano:
`& $eureka panel -NoAbrir`.

## 4. Generar el siguiente lote

```powershell
& $eureka lote
```

- Muestra los lotes propuestos y guarda el detalle completo en
  `.local\eureka-nacional-spike\panel\next_lot.json`.
- Cada lote incluye:
  - identidades exactas, objeto, departamento, cierre y prioridad;
  - límites, presupuesto y hash completo;
  - los comandos que se usarían al ejecutarlo.
- **No ejecuta nada.**
- `recommended: true` marca el lote de cada tipo con el cierre más
  cercano.
- Los lotes `…_vigencia_por_confirmar` contienen procesos sin fecha de
  cierre. Nunca se recomiendan y van al final.
- `urgent_for_human_decision` lista los procesos que cierran en menos
  de 6 horas. El generador no los incluye, pero se muestran para que
  usted decida.
- `size_blocked_for_human_review` lista los rectores de más de 10 MiB,
  con su enlace para revisión manual.

## 5. Actualizar hallazgos con las reglas vigentes (ocasional)

```powershell
& $eureka actualizar-hallazgos
```

- Vuelve a leer los documentos ya descargados (con OCR local), aplica
  las reglas vigentes y regenera el panel. Puede tardar varios minutos.
- Cada actualización queda en un archivo nuevo en
  `panel\findings_refresh\`, con el resultado anterior, el nuevo y la
  decisión. Nunca reemplaza una lectura guardada más completa.

## Requisitos

- El intérprete de Python es el entorno virtual existente en
  `COMPRAS PUBLICAS\backend\.venv`. Solo se usa, no se modifica. Para
  usar otro intérprete, defina `$env:EUREKA_PYTHON`.
- Tesseract en `C:\Program Files\Tesseract-OCR` (solo para el paso 5).

## 6. Antes de una búsqueda real autorizada

La búsqueda real de oportunidades siempre requiere una autorización expresa. Antes
de lanzarla:

1. Cierre el Edge dedicado y ábralo con el script de siempre (perfil
   `EurekaNacional\EdgeCDP`, puerto 9232). Deje una sola pestaña, en Contratos.
2. Inicie sesión si se la pide y compruebe que el perfil seleccionado es el
   configurado.
3. **Pagine a mano el listado** (por ejemplo, a la página 2) como mucho 15
   minutos antes de la búsqueda.

La búsqueda verifica sin ninguna petición que la pestaña tenga una consulta del
listado reciente, aceptada y del perfil configurado. Si no la encuentra, se
detiene con `session_not_ready` sin gastar créditos. El preflight pasivo sólo
observa peticiones GET y no puede confirmar el token que el proveedor exige para
el listado.

## 7. Interfaz «UCa Nacional sin experiencia»

```powershell
& $eureka interfaz
```

Arranca dos procesos locales y abre el navegador en
`http://localhost:5174/eureka/nacional`:

- la API nacional local, en `127.0.0.1:8010`;
- la copia nacional del frontend, en el puerto 5174.

Eureka Regional sigue en su propio puerto (5173) y no se modifica.

La pestaña muestra los datos almacenados del panel nacional:

- vistas «Requieren atención», «Abiertos», «Vigencia por confirmar»,
  «Histórico» y «Descartes»;
- búsqueda, filtros, orden y detalle;
- enlace al expediente SECOP;
- registro de revisiones humanas con el mecanismo nacional;
- propuesta de lote en solo lectura;
- botón «Regenerar panel (sin conexión)».

Abrirla o filtrar no consulta Licitaciones.info, no descarga documentos
y no gasta créditos. La primera vez enlaza las dependencias del frontend
de Regional, sin modificarlas.

## 8. Botón «Ejecutar búsqueda nacional»

El botón está en la pestaña «UCa Nacional sin experiencia». Lanza **una** búsqueda
de solo descubrimiento con el motor nacional ya validado. El servidor fija todos
los parámetros; el navegador solo envía la confirmación:

- toda Colombia, SECOP I y SECOP II, perfil comercial vigente;
- ventana de 3 días contados desde el inicio de la corrida;
- hasta 18 páginas, 30 créditos y 360 segundos (corte forzoso a los 480 s);
- sin inventarios, descargas, streaming ni envíos documentales.

Pasos:

1. Prepare el navegador como en la sección 6: Edge dedicado, una sola pestaña en
   Contratos, sesión iniciada a mano y el listado paginado a mano hace menos de
   15 minutos.
2. Pulse «Ejecutar búsqueda nacional». La comprobación no gasta créditos. Revisa
   el Edge en el puerto 9232, la pestaña única, la ausencia de marcador
   preventivo, el preflight pasivo (sesión y perfil único) y la consulta reciente
   aceptada. Si algo falla, muestra qué hacer y no permite ejecutar.
3. Revise el resumen y pulse «Confirmar ejecución». La confirmación vale para una
   sola corrida y vence a los 10 minutos. Un doble clic, una recarga o una
   segunda pestaña no inician otra corrida. Mientras hay una en curso, el botón
   queda bloqueado.
4. Mientras corre, la pantalla muestra las páginas procesadas y los avisos
   recibidos. Al terminar muestra:
   - los créditos usados;
   - los procesos únicos, cuántos son nuevos y cuántos ya se conocían;
   - los candidatos nuevos;
   - el periodo realmente observado.

   Si la corrida termina bien, el panel se regenera sin conexión y aparece el
   enlace a «Requieren atención».

Si la paginación no llegó al inicio de la ventana, la pantalla lo dice: la
ventana **no** se da por cubierta. Si la corrida se detiene (por ejemplo, con
`session_not_ready` o al vencer la sesión), el resultado queda guardado con el
motivo y **no** se reintenta. Cada registro se guarda en `panel/ui_runs/`, con:

- el inicio y el fin;
- el estado;
- los créditos;
- las páginas;
- la cobertura;
- los códigos de error.

No se guardan cookies, tokens ni identificadores de perfil.

Por la propia arquitectura, el backend Regional (8000) no participa. Los botones
«Operación» y «Licitaciones.info (CDP)» de Regional siguen funcionando igual.

## 9. Nuevos de la última corrida, etiquetas y orden

Después de una búsqueda, el resumen de la corrida separa dos cifras: todos los
procesos nuevos (por ejemplo, 78) y los nuevos que superaron los filtros
comerciales (por ejemplo, 7). El botón «Ver los N nuevos» abre la vista
**«Nuevos de la última corrida»**.

«Nuevo» significa que Eureka encontró el proceso por primera vez en la última
corrida de descubrimiento. No significa «publicado hoy» y no depende del estado
documental ni de la clasificación de experiencia. Por eso:

- **Insignia aparte:** «Nuevo» se muestra junto a la etiqueta real de
  hallazgo, sin reemplazarla.
- **Etiqueta real:** cada proceso conserva la que respaldan las reglas y las
  revisiones, por ejemplo «Pendiente de análisis documental», «Hallazgo con
  incertidumbre» o «Experiencia exigida».
- **Vistas que se cruzan:** un proceso nuevo puede aparecer también en
  «Requieren atención».

### Vistas

Las vistas no son categorías excluyentes. Dentro de cada vista no hay
duplicados, porque se deduplica por identidad SECOP.

- **Nuevos de la última corrida:** lo descrito arriba.
- **Requieren atención:** procesos con análisis documental, todavía sin revisión
  humana, con una señal favorable o con incertidumbre. Al registrar una
  revisión humana, el proceso sale de esta vista y sigue en las demás que le
  correspondan.
- **Abiertos, Vigencia por confirmar, Histórico y Descartes:** según la
  vigencia y el filtro comercial.

### Cambiar la etiqueta de hallazgo

Use «Cambiar etiqueta» en la fila o en el detalle del proceso:

| Decisión | Etiqueta visible |
|---|---|
| Confirmo que no exige experiencia | Favorable — confirmado por revisión humana |
| Confirmo que exige experiencia | Experiencia exigida — confirmada por revisión humana |
| No se pudo determinar; conservar incertidumbre | Incertidumbre confirmada por revisión humana |

Puede añadir una observación y una evidencia (documento y página). La decisión
se guarda como revisión humana en el registro nacional.

- Si ya había una conclusión distinta, la interfaz avisa y la nueva la
  sustituye de forma explícita (`supersede`). La anterior queda en el
  historial marcada como «sustituida».
- El estado formal y el hallazgo automático del clasificador no cambian y
  siguen visibles: en la fila aparecen como «Hallazgo automático» y en el
  detalle como «Conclusión del clasificador».
- No se actualizan el MPNE, sus pesos ni las reglas.

### Orden

Por defecto, primero lo más reciente:

- **Nuevos, Abiertos, Vigencia por confirmar, Histórico y Descartes:** por fecha
  de descubrimiento.
- **Requieren atención:** por fecha de ingreso a revisión. Los procesos cuya
  fecha original de ingreso se desconoce van después, ordenados por fecha de
  descubrimiento. Esa fecha figura como «No disponible» y no se inventa.

El selector «Orden» conserva «Cierre más próximo» y las demás opciones.

### Fechas de trazabilidad

En hora de Colombia:

- **Descubierto el:** primera corrida que encontró el proceso. Se toma de la
  hora de inicio que guarda el motor y no cambia si el proceso se vuelve a
  encontrar.
- **Ingresó a revisión:** primera vez que el proceso pasó a «Requieren
  atención». Se guarda en `panel/review_entries.json`, un registro de solo
  inserción que empezó el 29-11-2026. Los procesos que ya requerían atención o
  ya tenían revisión humana antes de esa fecha figuran como «No disponible».
- **Última vez observado:** la corrida de descubrimiento más reciente que lo
  encontró. Los inventarios y las validaciones no cuentan como observación.

## 10. Cuantía, lectura del rector y análisis documental desde la interfaz

### Límite de cuantía

La capacidad comercial se limita a procesos con presupuesto oficial
**estrictamente inferior a 30.000.000 COP**. El límite está en
`backend/config/eureka_nacional_budget.v1.json` (`max_budget_exclusive_cop`) y se
puede cambiar ahí, sin tocar código.

| Presupuesto | Tratamiento |
|---|---|
| Menor que el límite | Elegible por cuantía |
| Igual o superior | Fuera de las oportunidades operativas: pasa a «Descartes» con el motivo «Cuantía igual o superior al límite» |
| Desconocido, cero o no numérico | «Cuantía por verificar». Nunca se toma como cero |

- **Revisiones humanas:** un proceso revisado y con cuantía alta también sale de
  las listas operativas, pero conserva su etiqueta y su revisión. No se borra
  nada.
- **Dónde se aplica:** vistas, «Nuevos de la última corrida», propuesta de
  lotes y flujo documental.
- **Filtro:** «Cuantía» en la lista.

### Lectura progresiva del documento rector (`estructura-v2`)

En los rectores escaneados el OCR ya no avanza página por página desde el
inicio:

1. Lee la portada y el índice; si el índice señala la sección, va directo a ella.
2. Sondea páginas repartidas a lo largo del documento (50 %, 35 %, 65 %…).
3. Cuando encuentra la sección de requisitos habilitantes, experiencia o
   condiciones de participación, sigue leyendo hacia adelante.
4. Si tras 12 páginas el caso sigue sin resolverse, hace una sola ampliación de
   12 páginas dentro del mismo documento. Solo la hace si quedan al menos 24
   páginas del presupuesto de OCR de la corrida para los demás documentos.

Los límites de la corrida no cambian: 60 páginas y 360 s de OCR por corrida, y
14 s por pasada de OCR.

La lectura se detiene al encontrar una exigencia explícita al proponente. El
clasificador no cambió: solo concluye «no exige experiencia» con el rector
completo, así que una lectura parcial nunca se convierte en ausencia. Una duda
real sigue como incertidumbre.

Comparación offline sobre los rectores almacenados:

```powershell
& $python scripts\eureka_nacional_reading_compare.py            # todos
& $python scripts\eureka_nacional_reading_compare.py --only CO1.NTC.…
```

El informe se guarda en `panel/reading_comparison/`. No usa red ni descarga
nada.

### Motivo de pendiente documental

La columna «Documentos» y el detalle indican el motivo real:

- Análisis no iniciado
- Inventario fallido o incompleto
- Rector identificado, aún no descargado
- Documento inaccesible
- Bloqueado por tamaño
- Sin documento rector identificado
- Rector descargado, análisis pendiente
- Lectura parcial del rector

«No iniciado» nunca se muestra como un fallo de acceso.

### «Analizar documentos de los nuevos elegibles»

El botón está debajo del resultado de la búsqueda. Primero muestra el plan, sin
conexión:

- **Entran:** procesos SECOP II nuevos de la última corrida con cuantía
  operativa, sin revisión humana ni evidencia suficiente y que no cierran en
  las próximas 6 h. Se ordenan por cierre más próximo y entran como máximo 8.
- **No entran:** el resto, con su motivo. SECOP I aparece como «requiere
  adquisición asistida», porque su descarga exige el inicio de sesión manual.

Si algún proceso necesita inventario, se comprueba la sesión como en la
búsqueda: Edge dedicado, perfil único y listado de Contratos en la página 2. Si
no está lista, no se ejecuta nada.

Al pulsar «Confirmar análisis documental» se ejecutan los comandos existentes,
con argumentos fijos:

1. reevaluación de la ventana (sin conexión);
2. plan, preflight pasivo e inventario (`eureka_nacional_inventory_batch.py`,
   hasta 30 créditos internos y 360 s);
3. panel;
4. plan, descarga directa y análisis del rector
   (`eureka_nacional_targeted_documents.py`: 10 MiB y 12 s por documento,
   Edge solo ante un HTTP 403, un único intento por documento, OCR local).

Reglas del flujo:

- **Confirmación única:** vale para el plan mostrado. Si el plan cambió, hay que
  revisarlo de nuevo.
- **Un solo proceso a la vez:** un candado compartido con la búsqueda impide
  correr ambos al mismo tiempo.
- **Sin reintentos:** un paso fallido detiene el flujo y el resultado queda
  guardado.
- **Retomar:** lo ya obtenido no se vuelve a descargar, así que un flujo
  posterior continúa solo con lo pendiente.

El progreso, el resultado por proceso y el motivo de lo pendiente se ven en la
pestaña. El registro se guarda en `panel/ui_document_flows/`.

## 11. Cola documental: «Analizar documentos pendientes»

El botón trabaja sobre **todos los pendientes documentales elegibles**, no solo
los nuevos de la última corrida. Un proceso es elegible si cumple todo esto:

- está en «Abiertos» o en «Vigencia por confirmar», sin motivo de exclusión
  comercial;
- su cuantía es menor que el límite, o está por verificar;
- no tiene revisión humana;
- no tiene ya evidencia documental, salvo lectura parcial;
- no cierra en las próximas 6 h;
- no está oculto por la limpieza reversible de pendientes antiguos.

### Motivos de pendiente

| Motivo | Significado |
|---|---|
| Pendiente — aún no iniciado | Nunca se intentó |
| Diferido por límite del lote | Quedó fuera de un lote de 8. **No es un fallo ni un descarte**: sigue pendiente |
| Requiere adquisición asistida (SECOP I) | Necesita el inicio de sesión manual del operador |
| Bloqueado por tamaño, inventario incompleto, acceso documental fallido, lectura parcial | Requiere intervención manual. **Nunca se reintenta solo** |

El diferido se deduce de registros que ya existían, sin una cola paralela:

- los lotes de inventario ejecutados: un proceso seleccionado en una corrida
  cuyo lote se ejecutó sin incluirlo;
- las listas de diferidos de `panel/next_lot.json`;
- los flujos iniciados desde la interfaz (`panel/ui_document_flows/`).

### Vista previa

Muestra:

- cuántos pendientes elegibles hay en total;
- cuáles entran al próximo lote (máximo 8);
- cuántos quedan para lotes siguientes;
- cuáles requieren intervención manual;
- los excluidos, con el conteo por motivo.

Nada se consulta ni se descarga sin «Confirmar análisis documental». Cada lote
termina por sí solo. Luego se puede revisar y confirmar el siguiente sin repetir
la búsqueda; nunca se encadenan lotes automáticamente.

### Prioridad (determinista)

1. Abiertos que cierran en menos de 48 h.
2. Diferidos antes, para que no queden indefinidamente detrás de los nuevos.
3. El resto de abiertos.
4. Los de vigencia por confirmar.

Dentro de cada grupo se ordena por cierre más próximo y luego por la fecha de
descubrimiento más antigua. Un proceso retomado conserva su fecha original de
descubrimiento y nunca se trata como nuevo.

Para el inventario, cada proceso parte de la corrida de descubrimiento más
reciente que lo observó. Lo ya descargado o intentado no se vuelve a pedir.

## 12. Frescura del feed y comprobación de cobertura de Casanare

### Advertencia de frescura

El resumen de cada búsqueda muestra:

- el aviso más reciente recibido;
- su antigüedad respecto del inicio de la búsqueda;
- uno de estos niveles:

| Nivel | Cuándo aparece |
|---|---|
| Feed al día | En horario hábil, con un atraso dentro de lo habitual |
| Búsqueda fuera del horario hábil (informativo) | De noche, en fin de semana o en festivo. Según nuestro historial, lo publicado en esas franjas ha aparecido el siguiente día hábil. Recomienda repetir la búsqueda un día hábil después de las 9:00. Es una recomendación basada en el historial, no una garantía |
| Atraso anormal del feed (advertencia) | El aviso más reciente es más de 3 h anterior a la última franja hábil. Indica que la fuente podría estar pendiente de actualización. No afirma que el proveedor falló |

El cálculo usa solo los metadatos guardados de la corrida y no hace ninguna
consulta. La franja hábil (lunes a viernes, de 9:00 a 18:30), el umbral y los
festivos están en `backend/config/eureka_nacional_business_calendar.v1.json`.
Los festivos trasladables de Colombia deben agregarse a ese archivo.

### Comprobación de cobertura de Casanare (pendiente de autorización)

**Caso:** Personería Municipal de Sabanalarga, SECOP I 26-13-14853913,
invitación publicada el 28-11-2026.

**El filtro por departamento se aplica en el proveedor.** `ubicacion_filter`
viaja en cada solicitud. Las corridas previas limitadas a Boyacá y Huila
recibieron 234 de 240 avisos de esos dos departamentos; los demás eran avisos
multidepartamentales, que el control local marca. Por eso una página de la
comprobación son los avisos más recientes de Casanare dentro del perfil, no avisos
nacionales filtrados después.

**Archivo de geografía:**
`backend/scripts/eureka_nacional_geography_casanare(from_licitaciones_info).v1.json`.

- Tiene 19 ubicaciones, con prefijo 4009, derivadas de la captura nacional.
- La geografía nacional habitual no cambia.
- El código 4009 se dedujo del orden de los prefijos y se corroboró con las
  anclas 4006 (Boyacá) y 4017 (Huila) y con los 19 municipios de Casanare.
- Cada corrida verifica el departamento de cada aviso recibido.

**Comando.** Ejecutarlo solo con autorización y en un día hábil después de las
9:00. Antes, preparar el navegador como para cualquier búsqueda (Edge dedicado,
sesión y listado en la página 2) y no usar el botón de la interfaz mientras
corre:

```powershell
cd "C:\Users\juank\Desktop\EUREKA NACIONAL\backend"
$env:PYTHONPATH = "$PWD\src;$PWD\scripts"
$py = "C:\Users\juank\Desktop\COMPRAS PUBLICAS\backend\.venv\Scripts\python.exe"
& $py scripts\eureka_nacional_en01.py --exploratory --discovery-only --include-secop1 `
  --processes 15 --discovery-pages 2 --recent-days 7 `
  --geography "scripts\eureka_nacional_geography_casanare(from_licitaciones_info).v1.json"
```

**Costo:** como máximo 3 unidades internas de procesamiento (comprobación de
sesión y hasta 2 páginas de 30 avisos). Sin inventarios, descargas ni envíos. Se
detiene antes si la página ya pasa del inicio de la ventana.

**Lectura del resultado,** sin consultas, con el nombre `en01-…` que imprime la
corrida:

```powershell
& $py scripts\eureka_nacional_coverage_check.py en01-xxxxxxxx
```

| Resultado | Condición | Significado |
|---|---|---|
| Positivo | El proceso llegó, por constancia o por código PMSC-MC-No. 03-2026 | Estaba pendiente de indexación el 29-11 y el perfil sí lo incluye |
| Negativo | No llegó, aunque la corrida terminó limpia, las filas son de Casanare, el feed ya trae avisos posteriores al fin de semana y las páginas llegan a antes del 28-11 | El perfil no lo incluye o el proveedor no lo indexó; hay que revisar el perfil antes de concluir |
| Inconcluso | Cualquier otro caso: error de sesión o de corrida, feed todavía en el 27-11 18:25, páginas que no llegan al 28-11, o filas que no son de Casanare | No se afirma ausencia |

La comprobación no altera «Nuevos de la última corrida»: esa vista solo
considera búsquedas nacionales.

## 13. Análisis documental operativo: corrida completa, inventario y adquisición SECOP I

### 13.1 «Analizar documentos de esta corrida» (SECOP II)

Disponible después de una búsqueda nacional. Toma los candidatos nuevos de la
última corrida y arma una vista previa con los procesos concretos.

- **Hasta 3 lotes de 8** (máximo 24 procesos) con una sola confirmación. Cada
  lote mantiene sus límites individuales: inventario, rector y análisis local.
- **Prioridad:** abiertos con margen suficiente, el cierre más cercano primero y,
  a igual día de cierre, prioridad comercial A antes que B.
- **Exclusiones:** procesos con revisión humana, ya analizados, cerrados, por
  encima de $30M o con cierre en menos de 6 h.
- **La confirmación muestra el máximo autorizado** (procesos, lotes, unidades de
  inventario, descargas de rector). Está ligada al hash del plan: si el plan
  cambia, se rechaza y hay que volver a revisarlo. Vence a los 10 minutos y sirve
  una sola vez.
- **Avance:** antes de cada lote se revalida la sesión con la comprobación pasiva.
  Si la sesión vence o la pestaña no es válida, la ejecución queda **pausada**:
  lo hecho queda guardado y, al confirmar de nuevo, se continúa con lo pendiente
  sin repetir inventarios ni descargas. Ante fallos se detiene; no reintenta.
- **Panel:** se regenera tras cada lote y se muestra «Lotes completados».

«Analizar documentos pendientes» conserva el comportamiento anterior: un lote
sobre toda la cola.

### 13.2 Inventario automático SECOP I

En la misma confirmación se incluyen hasta **3 lotes de 5** procesos SECOP I
elegibles en estado «SECOP I: inventario pendiente». El flujo:

1. Crea la cola de candidatos a partir de los registros persistidos.
2. Reutiliza el inventario existente con la sesión de Licitaciones.info, con
   1 unidad por constancia y el hash del lote.

Si se detiene por sesión o presupuesto, la ejecución queda pausada. El
inventario **no descarga** documentos.

Estados visibles: *inventario pendiente*, *inventariado: requiere adquisición
asistida* y *analizado*. Inventariado no equivale a adquirido, ni adquirido a
analizado.

### 13.3 Adquisición asistida SECOP I desde la interfaz

La tarjeta «Adquisición asistida SECOP I» lista las colas inventariadas
pendientes. El flujo:

1. **Preparar adquisición.** Muestra los documentos (máximo 5), el hash del
   lote y los límites de tamaño y tiempo.
2. **Abrir ventana de inicio de sesión.** Se abre una ventana desechable del
   Edge dedicado. **Usted** inicia sesión; Eureka nunca lo hace.
3. **Ya inicié sesión.** Se ejecuta la comprobación pasiva.
4. **Confirmar lote `<hash>`.** Solo se acepta el hash mostrado. Se hace un envío
   por documento; la adquisición se detiene tras 2 fallos seguidos y no reintenta.
5. Los rectores adquiridos se analizan localmente y el panel se actualiza.

«Detener» aborta en cualquier momento. Los documentos ya intentados no se
repiten. Lo no atendido queda pendiente. Ya no hace falta crear archivos de
bandera a mano.

## 14. Prioridad operativa: análisis documental efectivo (desde el 05-12)

La corrida del 05-12 (`en01-m1fwa9jv`) halló 540 avisos y 195 nuevos elegibles
(108 SECOP II y 87 SECOP I), pero solo se ejecutó el **descubrimiento**: 18
páginas, 20 unidades, 95 s, sin inventarios, descargas ni OCR. El análisis
documental era otra acción que nunca se lanzó. Además la interfaz mostraba la
ventana como cubierta (fechas solo-día a las 00:00 en las páginas 12-13), aunque
la corrida paró por el tope de páginas: faltaron unas 3 h (4 %), del 02-12
11:47 al 02-12 14:44.

Diagnóstico sin conexión de cualquier corrida:

```powershell
& $py scripts\eureka_nacional_run_diagnosis.py en01-m1fwa9jv
```

### 14.1 Flujo desde la interfaz

1. **«Buscar y analizar»** (botón principal). Descubre la ventana completa y, al
   terminar, muestra de inmediato **«Revisar y autorizar el análisis»**.
2. La vista previa lista el **conjunto finito** de la corrida: todos los SECOP II
   automáticos y todos los SECOP I a inventariar, junto con las operaciones
   externas máximas. Una sola confirmación autoriza ese conjunto y nada más.
3. El trabajo avanza en **lotes técnicos** de 8 (SECOP II) y de 5 (inventario
   SECOP I). Se puede **cancelar**. Si la sesión requiere intervención, la
   ejecución **se pausa**. Al volver a confirmar continúa sin repetir lo hecho.
4. Al terminar se informan los procesos que **siguen sin lectura** y su motivo;
   nunca se anuncia «terminado» sin esa lista.

**«Solo descubrimiento»** queda como opción secundaria. Si la ventana no quedó
cubierta, **«Continuar descubrimiento»** sigue desde la página siguiente, con la
misma ventana y sin volver a consultar las páginas leídas.

### 14.2 Límites internos retirados o convertidos en topes de seguridad

| Antes | Ahora |
|---|---|
| 18 páginas / 30 unidades de descubrimiento | Hasta el inicio de la ventana; tope de seguridad de 80 páginas / 90 unidades / 900 s, con continuación |
| 8 procesos y 3 lotes por confirmación | Todo el conjunto elegible por confirmación (tope de seguridad de 400), en lotes técnicos |
| 3 lotes SECOP I de 5 | Todos los SECOP I sin inventario, en lotes de 5 |
| Inventario: 30 unidades / 360 s por lote | El peor caso del propio lote (1 + 10 páginas por proceso) / 900 s |
| OCR: 12 páginas + una ampliación de 12; 60 páginas / 360 s por ejecución | 12 páginas selectivas y ampliaciones de 12 hasta completar el rector o concluir; tope de seguridad de 144 páginas por documento y 1 200 páginas / 3 600 s por ejecución |
| Cierre en menos de 6 h: excluido | Va primero y se muestra como urgente, con enlace al expediente |

Las «unidades» son control interno del programa, no créditos de
Licitaciones.info.

### 14.3 Protecciones que permanecen

- El inicio de sesión lo hace el operador, con comprobación pasiva antes de cada
  lote; nunca se eluden autenticación ni CAPTCHA.
- Un solo flujo a la vez, con bloqueo compartido y confirmación de un solo uso
  ligada al hash del plan.
- Documentos rectores de hasta 10 MiB y 12 s; un intento por documento, sin
  reintentos.
- Validación de tipo y hash de cada binario.
- Detención ante errores graves.

### 14.4 Documentos inaccesibles, pesados o no procesados

Cada proceso muestra su motivo:

- inventario pendiente;
- inventariado: requiere adquisición asistida o aportar el rector;
- rector inaccesible;
- demasiado pesado;
- lectura incompleta, con las páginas faltantes y la razón.

En «Requieren intervención humana», el operador puede **aportar el PDF del
rector**: lo descarga del expediente y lo carga. Se valida (firma PDF, marcador
final, hasta 16 MiB en SECOP II y 10 MiB en SECOP I), se guarda por SHA-256 con
`manual_provenance.json` y se analiza al instante sin conexión.

Un rector ya descargado cuya lectura quedó parcial con la política anterior se
**vuelve a leer** sin descargarlo.

### 14.5 Papel documental de invitaciones con encabezado de plantilla (06-12)

Algunas entidades imprimen en cada página el encabezado de su sistema de calidad, por ejemplo
«FORMATO INVITACIÓN PÚBLICA SELECCIÓN DE MÍNIMA CUANTÍA · Código … Versión … Vigencia …». La
regla de portada lo interpretaba como un formato (soporte) aunque el documento fuera la invitación
rectora. Ahora, cuando ese encabezado aparece al inicio de una portada que nombra una invitación
concreta («INVITACIÓN No. MC-…-2026»), el documento queda como **posible rector** y solo pasa a
rector si su contenido leído lo confirma: «requisitos habilitantes» y condiciones de participación
en al menos tres páginas. Se registran la página y la frase.

- Un anexo en blanco con el mismo encabezado no se vuelve rector: queda como posible rector
  pendiente de confirmar, no como soporte ni como rector.
- Siguen sin cambios los estudios previos, los formatos de experiencia, «Formatos …» en plural,
  las adendas (conservan su precedencia), los avisos y los documentos excluidos.
- Las reglas de experiencia no cambiaron.

### 14.6 Estado «Detenido por su solicitud tras completar el lote»

«Detener al terminar el lote» termina con el estado `detenida_por_solicitud` y los lotes
completados. «Cancelar análisis» interrumpe el lote en curso y queda como `cancelada`. Un fallo
queda como `detenida`. Los registros anteriores a este estado no se reescriben: se presentan como
detención solicitada solo si se pidió detener tras el lote, no hubo cancelación, se completó al
menos un lote y ningún paso falló (`stored_status` conserva el valor guardado).
