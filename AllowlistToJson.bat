@echo off
set "SCRIPTDIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$c=Get-Content -LiteralPath '%~f0' -Raw; $m='#PS'+'_START#'; Invoke-Expression $c.Substring($c.IndexOf($m))"
exit /b
#PS_START#
# ============================================================
#  Allowlist -> JSON converter
#  Reads a CSV with columns: AllowedValues, DisallowedValues
#  Stacks Allowed on top of Disallowed, numbers them 1..N,
#  and writes a JSON .txt next to the chosen file.
# ============================================================

try {
    $ErrorActionPreference = 'Stop'
    $dir = $env:SCRIPTDIR
    if (-not $dir) { $dir = (Get-Location).Path }

    # --- list CSV files in this folder ---
    $csvs = @(Get-ChildItem -LiteralPath $dir -Filter *.csv | Sort-Object Name)
    if ($csvs.Count -eq 0) {
        Write-Host ""
        Write-Host "No .csv files found in this folder:" -ForegroundColor Yellow
        Write-Host "  $dir"
        Read-Host "Press Enter to exit"
        return
    }

    Write-Host ""
    Write-Host "CSV files in this folder:"
    Write-Host "-------------------------"
    for ($i = 0; $i -lt $csvs.Count; $i++) {
        Write-Host ("  {0}. {1}" -f ($i + 1), $csvs[$i].Name)
    }
    Write-Host ""

    # --- pick a file ---
    $sel = Read-Host "Enter the number of the file to convert"
    $idx = 0
    if (-not [int]::TryParse($sel, [ref]$idx) -or $idx -lt 1 -or $idx -gt $csvs.Count) {
        Write-Host "Invalid selection." -ForegroundColor Red
        Read-Host "Press Enter to exit"
        return
    }
    $file = $csvs[$idx - 1]

    # --- read the CSV ---
    $rows = @(Import-Csv -LiteralPath $file.FullName)
    if ($rows.Count -eq 0) {
        Write-Host "That file has no data rows." -ForegroundColor Red
        Read-Host "Press Enter to exit"
        return
    }

    # --- find the two columns (tolerant of spacing/case); fall back to col 1 & 2 ---
    $cols = $rows[0].PSObject.Properties.Name
    $allowedCol = $cols | Where-Object { ($_ -replace '\s','').ToLower() -eq 'allowedvalues' } | Select-Object -First 1
    $disallowedCol = $cols | Where-Object { ($_ -replace '\s','').ToLower() -eq 'disallowedvalues' } | Select-Object -First 1
    if (-not $allowedCol)    { $allowedCol = $cols[0] }
    if (-not $disallowedCol -and $cols.Count -ge 2) { $disallowedCol = $cols[1] }

    # --- collect: allowed first, then disallowed (skip blanks) ---
    $values = New-Object System.Collections.Generic.List[string]
    foreach ($r in $rows) {
        $v = [string]$r.$allowedCol
        if ($v) { $v = $v.Trim() }
        if ($v) { $values.Add($v) }
    }
    if ($disallowedCol) {
        foreach ($r in $rows) {
            $v = [string]$r.$disallowedCol
            if ($v) { $v = $v.Trim() }
            if ($v) { $values.Add($v) }
        }
    }

    if ($values.Count -eq 0) {
        Write-Host "No values found in the Allowed/Disallowed columns." -ForegroundColor Red
        Read-Host "Press Enter to exit"
        return
    }

    # --- build JSON in the exact portal format ---
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.AppendLine("[")
    for ($i = 0; $i -lt $values.Count; $i++) {
        $val = $values[$i] -replace '\\','\\\\' -replace '"','\"'
        $line = '  { "code": ' + ($i + 1) + ', "value": "' + $val + '" }'
        if ($i -lt $values.Count - 1) { $line += ',' }
        [void]$sb.AppendLine($line)
    }
    [void]$sb.Append("]")
    $json = $sb.ToString()

    # --- write next to the source file as <name>.txt (UTF-8, no BOM) ---
    $outName = [System.IO.Path]::GetFileNameWithoutExtension($file.Name) + ".txt"
    $outPath = Join-Path $dir $outName
    [System.IO.File]::WriteAllText($outPath, $json, (New-Object System.Text.UTF8Encoding($false)))

    Write-Host ""
    Write-Host ("Done. {0} values written." -f $values.Count) -ForegroundColor Green
    Write-Host ("Output: {0}" -f $outPath)
}
catch {
    Write-Host ""
    Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
}

Read-Host "Press Enter to exit"
