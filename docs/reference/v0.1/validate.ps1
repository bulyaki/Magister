# PowerShell 7.5+ with JSON Schema 2020-12 support. No external schema references.
$ErrorActionPreference = 'Stop'
$schema = Join-Path $PSScriptRoot 'magister.schema.json'
$files = @(Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'examples') -File -Filter '*.json' | Sort-Object Name)
if ($files.Count -ne 9) { throw 'Expected nine reference files.' }
foreach ($file in $files) {
    if (-not (Test-Json -LiteralPath $file.FullName -SchemaFile $schema)) {
        throw "Invalid example $($file.Name)"
    }
    Write-Output "PASS $($file.Name)"
}
$invalid = [Collections.Generic.List[string]]::new()
function Read-MagisterSample([int]$Number) {
    return Get-Content -Raw -LiteralPath $files[$Number - 1].FullName | ConvertFrom-Json -AsHashtable
}
$example = Read-MagisterSample 1
$example.root.children[0].children[0].children[0].children[1].sensitive = $true
$invalid.Add(($example | ConvertTo-Json -Depth 40))
$example = Read-MagisterSample 1
$example.root.children[0].children[0].box = @(0,0,0,900)
$invalid.Add(($example | ConvertTo-Json -Depth 40))
$example = Read-MagisterSample 2
$example.verb = 'type'
$invalid.Add(($example | ConvertTo-Json -Depth 40))
$example = Read-MagisterSample 3
$example.ops[0].fields['id'] = 'reuse'
$invalid.Add(($example | ConvertTo-Json -Depth 40))
$example = Read-MagisterSample 6
$example.capabilities.pointer = $true
$invalid.Add(($example | ConvertTo-Json -Depth 40))
$example = Read-MagisterSample 7
$example.profiles.demo.via = 'semantic'
$invalid.Add(($example | ConvertTo-Json -Depth 40))
foreach ($body in $invalid) {
    if (Test-Json -Json $body -SchemaFile $schema -ErrorAction SilentlyContinue) { throw 'Schema accepted an invalid fixture' }
}
Write-Output "PASS rejected $($invalid.Count) deliberately invalid documents"

