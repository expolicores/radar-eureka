# Fixture SECOP I: Betéitiva (constancia 26-13-14851414)

Documento público real de SECOP I, usado solo como evidencia offline para pruebas.

| Campo | Valor |
| --- | --- |
| Proceso | CMB-MC-004-2026, Concejo Municipal de Betéitiva (Boyacá) |
| Identidad | `secop1:26-13-14851414` |
| Documento | ESTUDIOS PREVIOS (PDF, 8 páginas según Nacional) |
| `document_id` | `secop1:26-13-14851414:8d5c9bbb0a84e00326e826cd3def37a82723c59c17479377bf8092424aa06d3b` |
| Ruta publicada | `/2020/2020Q2/2026/DA/21509215/26-13-14851414/DA_PROCESO_26-13-14851414_21509215_140899271.pdf` |
| SHA-256 | `48547ead869cce1cada616c42fd82e2e2899d50a4dfe7d40987032dbafd2c311` |
| Tamaño | 255 827 bytes |
| Origen | Eureka Nacional, corrida `en01-target_uc9h1l8y`, intento `stored` |

## Cómo se obtuvo

Lo adquirió Eureka Nacional en una adquisición experimental autorizada allí. Regional **no**
usa esa vía de adquisición: solo ingiere este binario ya verificado. Regional no hace
descarga en vivo de SECOP I.

## Archivos

- `manifest.json`: catálogo `secop1-verified-binaries/v1` (identidad, ruta, hash, tamaño,
  procedencia).
- `sha256/48/<sha256>`: el binario, direccionado por contenido.
- `replay.json`: fila del proceso (contrato `CandidateProcess` de Regional, sin campos
  comerciales nacionales) e inventario de 4 documentos, para la comparación OFF/ON.
  - El inventario se reconstruyó desde el inventario normalizado de Nacional, porque el
    HTML original del proveedor no se conservó.
  - `raw_source_reference.Link` se reconstruyó desde la constancia.

El inventario lista también la Invitación (565 KB). Su binario **no** se versiona, así que
con este fixture la Invitación queda como documento seleccionado sin binario verificado.

## Regenerar (reproducible byte a byte)

```bash
python scripts/secop1_fixture_manifest.py \
  --nacional-root "<EUREKA NACIONAL>/.local/eureka-nacional-spike" \
  --source-run en01-uc9h1l8y --constancia 26-13-14851414 \
  --document-id secop1:26-13-14851414:8d5c9bbb0a84e00326e826cd3def37a82723c59c17479377bf8092424aa06d3b \
  --output tests/fixtures/secop1/beteitiva
```

La herramienta es de preparación de fixtures: no es dependencia runtime de Regional.
