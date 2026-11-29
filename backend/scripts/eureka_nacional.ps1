<#
.SYNOPSIS
  Eureka Nacional: panel, revisiones humanas y siguiente lote. Todo offline: no consulta el
  feed, no inventaria, no descarga y no hace POST.

.EXAMPLE
  .\eureka_nacional.ps1 panel
  .\eureka_nacional.ps1 revisar CO1.NTC.11292238 -Experiencia sin_exigencia -Comercial interesante -Nota "Invitacion p. 2"
  .\eureka_nacional.ps1 revisiones CO1.NTC.11292238
  .\eureka_nacional.ps1 lote
  .\eureka_nacional.ps1 actualizar-hallazgos
  .\eureka_nacional.ps1 interfaz
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('panel', 'revisar', 'revisiones', 'lote', 'actualizar-hallazgos', 'interfaz')]
    [string]$Accion,
    [Parameter(Position = 1)]
    [string]$Proceso,
    [ValidateSet('sin_exigencia', 'exige', 'sin_determinar')]
    [string]$Experiencia,
    [ValidateSet('interesante', 'no_interesante', 'pendiente')]
    [string]$Comercial,
    [string]$Nota,
    [string[]]$Evidencia,
    [string[]]$Documento,
    [string]$Fecha,
    [switch]$Reemplazar,
    [switch]$NoAbrir
)

$ErrorActionPreference = 'Stop'
$scripts = $PSScriptRoot
$backend = Split-Path -Parent $scripts
$python = $env:EUREKA_PYTHON
if (-not $python) {
    $python = Join-Path $backend '..\..\COMPRAS PUBLICAS\backend\.venv\Scripts\python.exe'
}
if (-not (Test-Path $python)) {
    throw "No se encontro Python en '$python'. Defina EUREKA_PYTHON con la ruta del interprete."
}
$env:PYTHONPATH = "$backend\src;$scripts"
$env:PYTHONIOENCODING = 'utf-8'
$panelHtml = Join-Path $backend '..\.local\eureka-nacional-spike\panel\panel.html'

function Invoke-Eureka([string]$Script, [string[]]$Arguments) {
    & $python (Join-Path $scripts $Script) @Arguments
    if ($LASTEXITCODE -ne 0) { throw "El comando termino con codigo $LASTEXITCODE." }
}

function Update-Panel {
    Write-Host 'Regenerando el panel nacional (unos 30 segundos)...'
    Invoke-Eureka 'eureka_nacional_panel.py' @()
    Write-Host "Panel: $((Resolve-Path $panelHtml).Path)"
}

switch ($Accion) {
    'panel' {
        Update-Panel
        if (-not $NoAbrir) { Start-Process (Resolve-Path $panelHtml).Path }
    }
    'revisar' {
        if (-not $Proceso) { throw 'Indique el proceso: CO1.NTC.... o la constancia SECOP I.' }
        $arguments = @('add', $Proceso)
        $experienceMap = @{ sin_exigencia = 'no_requirement'; exige = 'requirement'; sin_determinar = 'undetermined' }
        $commercialMap = @{ interesante = 'interesting'; no_interesante = 'not_interesting'; pendiente = 'pending' }
        if ($Experiencia) { $arguments += @('--experience', $experienceMap[$Experiencia]) }
        if ($Comercial) { $arguments += @('--commercial', $commercialMap[$Comercial]) }
        if ($Nota) { $arguments += @('--note', $Nota) }
        foreach ($item in $Evidencia) { $arguments += @('--evidence', $item) }
        foreach ($item in $Documento) { $arguments += @('--document', $item) }
        if ($Fecha) { $arguments += @('--date', $Fecha) }
        if ($Reemplazar) { $arguments += '--supersede' }
        Invoke-Eureka 'eureka_nacional_reviews.py' $arguments
        Update-Panel
        Write-Host 'Recargue el panel en el navegador para ver la revision.'
    }
    'revisiones' {
        $arguments = @('list')
        if ($Proceso) { $arguments += $Proceso }
        Invoke-Eureka 'eureka_nacional_reviews.py' $arguments
    }
    'lote' {
        Invoke-Eureka 'eureka_nacional_next_lot.py' @()
        Write-Host "Propuesta completa: $((Resolve-Path (Join-Path $backend '..\.local\eureka-nacional-spike\panel\next_lot.json')).Path)"
        Write-Host 'Ningun lote se ejecuta sin autorizacion expresa.'
    }
    'interfaz' {
        # Pestana 'UCa Nacional sin experiencia': API nacional local (8010) y frontend (5174).
        # Solo lee datos almacenados; no consulta Licitaciones.info ni descarga documentos.
        $frontend = Join-Path (Split-Path -Parent $backend) 'frontend'
        $modules = Join-Path $frontend 'node_modules'
        if (-not (Test-Path $modules)) {
            $regional = Join-Path $backend '..\..\COMPRAS PUBLICAS\frontend\node_modules'
            New-Item -ItemType Junction -Path $modules -Target (Resolve-Path $regional).Path | Out-Null
        }
        Start-Process -FilePath $python -ArgumentList @((Join-Path $scripts 'eureka_nacional_api.py'), '--port', '8010') -WindowStyle Minimized
        Start-Process -FilePath 'cmd.exe' -ArgumentList @('/c', 'npx vite --port 5174 --strictPort') -WorkingDirectory $frontend -WindowStyle Minimized
        Start-Sleep -Seconds 4
        if (-not $NoAbrir) { Start-Process 'http://localhost:5174/eureka/nacional' }
        Write-Host 'Pestana nacional: http://localhost:5174/eureka/nacional (Regional sigue en 5173).'
    }
    'actualizar-hallazgos' {
        $tesseract = 'C:\Program Files\Tesseract-OCR\tesseract.exe'
        if (-not (Test-Path $tesseract)) { $tesseract = 'tesseract' }
        Invoke-Eureka 'eureka_nacional_findings_refresh.py' @('--tesseract', $tesseract)
        Update-Panel
    }
}
