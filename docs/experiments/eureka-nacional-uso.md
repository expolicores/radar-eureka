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

## 9. Nuevos de la última corrida y fechas de trazabilidad

Después de una búsqueda, el resumen de la corrida ofrece «Ver los N candidatos
nuevos». El enlace abre la vista **«Nuevos de la última corrida»**: los candidatos
comercialmente elegibles que Eureka encontró por primera vez en la corrida de
descubrimiento más reciente. Aparecen aunque todavía no tengan inventario ni
análisis documental, y sin importar su vigencia.

«Nuevo» significa nuevo para Eureka, no publicado hoy. Un aviso publicado hace
días puede ser nuevo si ninguna corrida anterior lo había encontrado.

En la tabla y en el detalle se muestran tres fechas, en hora de Colombia:

- **Descubierto el**: primera corrida que encontró el proceso. Se toma de la
  hora de inicio que guarda el motor y no cambia si el proceso se vuelve a
  encontrar.
- **Ingresó a revisión**: primera vez que el proceso pasó a «Requieren
  atención». Se guarda en `panel/review_entries.json`, un registro de solo
  inserción que empezó el 29-11-2026. Los procesos que ya requerían atención o
  ya tenían revisión humana antes de esa fecha figuran como «No disponible»,
  porque la fecha exacta no se puede reconstruir.
- **Última vez observado**: la corrida de descubrimiento más reciente que lo
  encontró. Los inventarios y las validaciones no cuentan como observación.

Estados visibles:

- **Candidato nuevo — pendiente de análisis documental**: entró en la última
  corrida y aún no tiene análisis.
- **Pendiente de análisis documental**: sin análisis, de corridas anteriores.
- **Prioritario para revisión humana**.
- **Hallazgo con incertidumbre**.
- **Favorable — confirmado por revisión humana**: ya lo confirmó una persona; no
  es un pendiente de revisión.
- **Experiencia exigida — confirmada por revisión humana**.
