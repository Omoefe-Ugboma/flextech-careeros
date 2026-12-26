# Creates the key that protects two-step sign-in, and stores it as the Fly
# secret SECOND_FACTOR_KEY.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\set-second-factor-key.ps1
#
# The key is created here, copied to the clipboard for your password manager,
# and handed to Fly through standard input. It is never shown, put on a command
# line or written to a file. It must be pasted back before anything is changed,
# which proves it was saved: losing it later stops every authenticator app
# (recovery codes still work). Refused if a key is already set.
# Fly then restarts the app with the same image. Nobody needs a code until they
# set up two-step sign-in in Settings.
#
# Way back: fly secrets unset SECOND_FACTOR_KEY --app careeros-demo
param([switch]$Rehearse) # everything except reading from and writing to Fly

$App = 'careeros-demo'
$Name = 'SECOND_FACTOR_KEY'
$Ready = 'https://fextechcareeros.com/health/ready'

if (-not $Rehearse) {
    $json = (fly secrets list --app $App --json) -join "`n"
    if ($LASTEXITCODE -ne 0 -or -not $json) { Write-Host 'STOPPED: could not read the app from Fly. Nothing was changed.'; exit 1 }
    if (@($json | ConvertFrom-Json | ForEach-Object { $_.name }) -contains $Name) {
        Write-Host "STOPPED: $Name is already set. Replacing it would stop every authenticator app. Nothing was changed."; exit 1
    }
}
$bytes = New-Object byte[] 48
$random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$random.GetBytes($bytes); $random.Dispose()
$value = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
Set-Clipboard -Value $value
Write-Host 'The new key is on your clipboard. Save it in your password manager as "CareerOS two-step sign-in key".'
if ($Rehearse) { $typed = $value } else {
    $secure = Read-Host -AsSecureString 'Now copy it FROM the password manager, paste it here (hidden) and press Enter'
    $typed = (New-Object System.Management.Automation.PSCredential 'x', $secure).GetNetworkCredential().Password.Trim()
}
Set-Clipboard -Value ' '
if ($typed -cne $value) { Write-Host 'REFUSED: that is not the key that was created. Nothing was changed. Run this again.'; exit 1 }
if ($Rehearse) { Write-Host "REHEARSED: a key of $($value.Length) characters. Nothing was changed."; exit 0 }
Write-Host 'Saved copy confirmed. Storing it in Fly; the app restarts...'
$output = "$Name=$value" | fly secrets import --app $App 2>&1 | Out-String
$code = $LASTEXITCODE
$output = $output.Replace($value, '[hidden]')
Remove-Variable value, typed
if ($code -ne 0) { Write-Host $output; Write-Host "NOT CONFIRMED: Fly returned an error ($code)."; exit 1 }
$status = 0
foreach ($try in 1..12) {
    try { $status = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 30 $Ready).StatusCode } catch { $status = 0 }
    if ($status -eq 200) { break }
    Start-Sleep -Seconds 5
}
if ($status -ne 200) { Write-Host 'NOT CONFIRMED: the site does not answer.'; exit 1 }
Write-Host 'KEY STORED. Next: sign in, open Settings, and choose "Set up two-step sign-in".'
