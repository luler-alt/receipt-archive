<#
.SYNOPSIS
    Prüft ein Prüfpaket des Belegarchivs - ohne Installation (Windows PowerShell 5.1 oder neuer).

.DESCRIPTION
    Unabhängige Prüfung eines entpackten Prüfpakets (GeBüV Art. 3 Integrität,
    Art. 8 Protokoll, Art. 9 Zeitpunkt der Speicherung). Das Skript braucht
    weder das Programm Belegarchiv noch Python; es verwendet nur Windows
    PowerShell und .NET. Es verändert nichts.

    Geprüft wird:
      1. Vollständigkeit: jede Datei aus PRUEFSUMMEN.sha256 vorhanden und unverändert.
      2. Protokoll: Hashkette über alle Monatsdateien (seq lückenlos ab 1,
         prev_hash, entry_hash = SHA-256 der Zeile ohne das Feld entry_hash;
         die Zeilen sind kanonisches JSON, der Hash wird über die gespeicherten
         Bytes gerechnet).
      3. Belege: SHA-256 und SHA-512 des Originals = Manifest, SHA-256 des
         Originals und des Manifests = Protokoll, Zeitstempel-Dateien (*.tsr)
         und OpenTimestamps-Nachweis (*.ots) = Protokoll.
      4. Siegel: jedes protokollierte Siegel vorhanden und passend zur Hashkette
         (Schutz gegen ein gekürztes Protokoll), Zeitstempel-Dateien = Protokoll.
      5. Re-Siegel: Datei = Protokoll, Gesamt-Hash der Liste, aufgeführte Dateien unverändert.
      6. Prüfbericht des Programms = Protokoll.
      7. Stammzertifikate der Zeitstempelstellen (SHA-256-Fingerabdruck).
      8. Alle Zeitstempel kryptografisch: mit OpenSSL, falls vorhanden (geprüft
         zum Zeitpunkt des Zeitstempels mit -attime), sonst ohne Installation mit
         den .NET-Bordmitteln von Windows: CMS-Signatur (SignedCms), Signer-
         Zertifikat mit Zweck "Zeitstempel" und an die Signatur gebunden (ESS),
         Zertifikatskette Signatur für Signatur bis zum Stammzertifikat
         tsa-certs/<tsa>/root.pem (nicht über den Zertifikatsspeicher von
         Windows), jedes Zertifikat gültig zum Zeitpunkt genTime, Hash der Daten.
         Immer: genTime im Zeitstempel = Protokoll.
      9. Zeitnachweis (ab Version 1.1): Die Zeiten im Protokoll und die
         Archivierungszeit der Belege stammen von der PC-Uhr und könnten
         zurückgestellt worden sein; genTime der Zeitstempelstellen nicht. Jeder
         Beleg und jeder Protokolleintrag muss innert -FristTage (7) Tagen durch
         einen Zeitstempel bestätigt sein. Zeugen: Siegel und Re-Siegel (sie
         nennen einen Protokollstand) und die Zeitstempel der Belege im Paket
         (ihr Manifest nennt den Protokollstand bei der Archivierung). Sonst
         WARNUNG; die Zeile "ZEITNACHWEIS" nennt, seit wann das Protokoll
         lückenlos nachgewiesen ist.

    Die Frist ist fest 7 Tage (nur mit -FristTage änderbar). Ist im Programm
    in config.json eine andere Frist eingestellt (paket.json,
    time_proof_grace), wird das als HINWEIS gemeldet; geprüft wird trotzdem
    mit 7 Tagen.

    Ergebnis am Ende (darüber die Zeile ZEITNACHWEIS):
      "ERGEBNIS: BESTANDEN"                          Exit-Code 0
      "ERGEBNIS: BESTANDEN MIT WARNUNGEN" (Warnungen darunter aufgelistet)
                                                     Exit-Code 4 (bis 1.1.0: 0)
      "ERGEBNIS: NICHT VOLLSTÄNDIG GEPRÜFT – Signaturen der Zeitstempel nicht
       geprüft" (keine Fehler, aber weder OpenSSL noch .NET konnten prüfen)
                                                     Exit-Code 2
      "ERGEBNIS: NICHT BESTANDEN" mit den Gründen    Exit-Code 1
      Fehler im Skript selbst                        Exit-Code 3

    Dieses Skript liegt im Paket, das es prüft. Vor dem Ausführen seinen
    SHA-256 (Get-FileHash .\pruefen.ps1) mit dem Wert in der unterschriebenen
    Verfahrensdokumentation bzw. der Prüfanleitung dieser Version vergleichen
    oder eine eigene Kopie des Skripts verwenden.

.PARAMETER Paket
    Ordner des entpackten Prüfpakets (Standard: der Ordner dieses Skripts).

.PARAMETER OpenSsl
    Pfad zu openssl.exe (Standard: Umgebungsvariable OPENSSL, sonst PATH).

.PARAMETER OhneOpenSsl
    Zeitstempel nicht mit OpenSSL prüfen (auch wenn OpenSSL vorhanden ist);
    dann wird mit .NET geprüft.

.PARAMETER OhneDotNet
    Zeitstempel nicht mit .NET prüfen. Zusammen mit -OhneOpenSsl werden die
    Signaturen nicht geprüft (Ergebnis NICHT VOLLSTÄNDIG GEPRÜFT, Exit-Code 2).

.PARAMETER FristTage
    Frist für den Zeitnachweis in Tagen (Standard 7 = Standard des Programms).

.PARAMETER Zeitstempel
    Einzelprüfung: nur diese Zeitstempel-Datei (*.tsr) mit .NET prüfen, zusammen
    mit -Daten (die gestempelte Datei) und -TsaOrdner (Ordner mit root.pem,
    optional chain.pem). Exit-Code 0 = gültig, 1 = ungültig, 2 = nicht prüfbar.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1 -OpenSsl "C:\Program Files\Git\usr\bin\openssl.exe"

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1 -Zeitstempel archiv\2026\12\2026-12-001\manifest.json.digicert.tsr -Daten archiv\2026\12\2026-12-001\manifest.json -TsaOrdner tsa-certs\digicert
#>
[CmdletBinding()]
param(
    [string]$Paket = "",
    [string]$OpenSsl = "",
    [switch]$OhneOpenSsl,
    [switch]$OhneDotNet,
    [double]$FristTage = 7,
    [string]$Zeitstempel = "",
    [string]$Daten = "",
    [string]$TsaOrdner = ""
)

$ErrorActionPreference = "Stop"
# SignedCms (System.Security.dll) is part of every .NET Framework 4.x of Windows; if it
# cannot be loaded, the timestamps are reported as not checked (never as valid).
$script:DotNetReady = $true
try { Add-Type -AssemblyName System.Security } catch { $script:DotNetReady = $false }
# $PSScriptRoot is not available in param() defaults of Windows PowerShell 5.1.
if (-not $Paket) { $Paket = $PSScriptRoot }
$Paket = (Resolve-Path -LiteralPath $Paket).Path.TrimEnd('\')

# ------------------------------------------------------------------ output
# Redirected output (e.g. into a file) is written as UTF-8 bytes; in a console
# window Write-Host shows umlauts correctly. The console itself is not changed.
$script:Utf8 = New-Object System.Text.UTF8Encoding($false, $true)
$script:Redirected = $true
try { $script:Redirected = [Console]::IsOutputRedirected } catch { $script:Redirected = $true }
$script:StdOut = $null
if ($script:Redirected) { $script:StdOut = [Console]::OpenStandardOutput() }
$script:Errors = New-Object System.Collections.Generic.List[string]
$script:Warnings = New-Object System.Collections.Generic.List[string]
$script:Notes = New-Object System.Collections.Generic.List[string]
$script:Unchecked = New-Object System.Collections.Generic.List[string]

function Write-Line([string]$Text) {
    if ($script:Redirected) {
        $bytes = $script:Utf8.GetBytes($Text + "`r`n")
        $script:StdOut.Write($bytes, 0, $bytes.Length)
        $script:StdOut.Flush()
    } else {
        Write-Host $Text
    }
}
function Write-Ok([string]$Text) { Write-Line ("OK       " + $Text) }
function Write-Info([string]$Text) { Write-Line ("         " + $Text) }
function Write-Fehler([string]$Text) { $script:Errors.Add($Text); Write-Line ("FEHLER   " + $Text) }
function Write-Warnung([string]$Text) { $script:Warnings.Add($Text); Write-Line ("WARNUNG  " + $Text) }
function Write-Hinweis([string]$Text) { $script:Notes.Add($Text); Write-Line ("HINWEIS  " + $Text) }
function Write-NichtGeprueft([string]$Text) { $script:Unchecked.Add($Text); Write-Line ("NICHT GEPRÜFT  " + $Text) }
function Write-Abschnitt([string]$Text) { Write-Line ""; Write-Line ("== " + $Text) }

# ----------------------------------------------------------------- hashing
# Note: PowerShell variable names are case-insensitive; the hash object has a
# name that no other variable of this script uses.
$script:Sha256Algorithm = [System.Security.Cryptography.SHA256]::Create()
function Get-BytesSha256([byte[]]$Bytes) {
    return ([BitConverter]::ToString($script:Sha256Algorithm.ComputeHash($Bytes))).Replace("-", "").ToLowerInvariant()
}
function Get-FileSha([string]$Path, [string]$Algorithm = "SHA256") {
    return (Get-FileHash -LiteralPath $Path -Algorithm $Algorithm).Hash.ToLowerInvariant()
}
function Get-PrefixSha256([string]$Path, [long]$Size) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    $stream = [IO.File]::OpenRead($Path)
    try {
        if ($stream.Length -lt $Size) { return $null }
        $buffer = New-Object byte[] $Size
        $read = 0
        while ($read -lt $Size) {
            $n = $stream.Read($buffer, $read, [int]($Size - $read))
            if ($n -le 0) { return $null }
            $read += $n
        }
        return Get-BytesSha256 $buffer
    } finally {
        $stream.Dispose()
    }
}
function Get-RelPath([string]$Rel) { return [IO.Path]::Combine($Paket, $Rel.Replace('/', '\')) }
function Read-Utf8([string]$Path) { return [IO.File]::ReadAllText($Path, $script:Utf8) }

function Get-UnixTime([string]$Iso) {
    try {
        $styles = [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal
        return [DateTimeOffset]::Parse($Iso, [Globalization.CultureInfo]::InvariantCulture, $styles).ToUnixTimeSeconds()
    } catch {
        return $null
    }
}

function Format-Argument([string]$Value) {
    if ($Value -match '[\s"]') { return '"' + $Value.Replace('"', '\"') + '"' }
    return $Value
}
function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Exe
    $info.Arguments = (($Arguments | ForEach-Object { Format-Argument $_ }) -join " ")
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.CreateNoWindow = $true
    $process = [System.Diagnostics.Process]::Start($info)
    $out = $process.StandardOutput.ReadToEndAsync()
    $err = $process.StandardError.ReadToEnd()
    $process.WaitForExit()
    return @{ Code = $process.ExitCode; Output = ($out.Result + $err) }
}

# Pinned root certificates of the default TSAs (same values as in the program and in the Prüfanleitung).
$script:KnownRoots = @{
    "digicert" = "552f7bdcf1a7af9e6ce672017f4f12abf77240c78e761ac203d1d9d20ac89988"
    "sectigo"  = "e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2"
    "freetsa"  = "a6379e7cecc05faa3cbf076013d745e327bbbaa38c0b9af22469d4701d18aabc"
}

# Regular expressions on the canonical JSON lines (keys sorted, no spaces).
$script:ReLine = New-Object regex '^(\{"app_version":"[^"]*","data":(\{.*\})),"entry_hash":"([0-9a-f]{64})"(,"event":"([a-z_]+)","prev_hash":"([0-9a-f]{64})","seq":([0-9]+),"ts_utc":"([^"]*)"\})$'
$script:ReArchived = New-Object regex '^\{"id":"([^"]+)","manifest_sha256":"([0-9a-f]{64})","sha256":"([0-9a-f]{64})","supersedes":(null|"[^"]*")\}$'
$script:ReToken = New-Object regex '^\{"gen_time":"([^"]+)","id":"([^"]+)","serial":"([0-9]+)","target":"manifest","tsa":"([a-z0-9_-]+)","tsr_sha256":"([0-9a-f]{64})"\}$'
$script:ReOts = New-Object regex '"id":"([^"]+)","ots_sha256":"([0-9a-f]{64})","target":"manifest"\}$'
$script:ReSealed = New-Object regex '^\{"entry_hash":"([0-9a-f]{64})","seal_file":"([^"]+)","seq":([0-9]+),"tsas":\[(.*)\]\}$'
$script:ReResealed = New-Object regex '^\{"entries":([0-9]+),"file":"([^"]+)","file_sha256":"([0-9a-f]{64})","log_seq":([0-9]+),"reason":"(?:[^"\\]|\\.)*","root_hash":"([0-9a-f]{64})","tsas":\[(.*)\]\}$'
$script:ReTsaItem = New-Object regex '\{"gen_time":"([^"]+)","serial":"([0-9]+)","tsa":"([a-z0-9_-]+)","tsr_sha256":"([0-9a-f]{64})"\}'
$script:ReReportItem = New-Object regex '\{"path":"([^"]+)","sha256":"([0-9a-f]{64})"\}'
$script:ReResealEntry = New-Object regex '\{"path":"((?:[^"\\]|\\.)*)","sha256":"([0-9a-f]{64})","size":([0-9]+)\}'

function Get-TsaItems([string]$Text) {
    $items = New-Object System.Collections.Generic.List[object]
    foreach ($m in $script:ReTsaItem.Matches($Text)) {
        $items.Add(@{ GenTime = $m.Groups[1].Value; Tsa = $m.Groups[3].Value; Sha = $m.Groups[4].Value })
    }
    return ,$items
}

# ------------------------------------------------------------ DER reader
# Small reader for the parts of RFC 3161 tokens and certificates needed here
# (definite lengths only; a token it cannot read counts as "not checked").
function Read-DerNode([byte[]]$B, [int]$Pos) {
    if ($Pos + 2 -gt $B.Length) { throw "DER: abgeschnitten" }
    $tag = [int]$B[$Pos]
    $p = $Pos + 1
    $len = [int]$B[$p]
    $p++
    if ($len -band 0x80) {
        $n = $len -band 0x7f
        if ($n -eq 0 -or $n -gt 4) { throw "DER: Längenangabe nicht unterstützt" }
        $len = 0
        for ($i = 0; $i -lt $n; $i++) { $len = ($len -shl 8) -bor [int]$B[$p]; $p++ }
    }
    if ($len -lt 0 -or $p + $len -gt $B.Length) { throw "DER: abgeschnitten" }
    return @{ Tag = $tag; Start = $Pos; Content = $p; End = $p + $len }
}
function Get-DerChildren([byte[]]$B, $Node) {
    $list = New-Object System.Collections.Generic.List[object]
    $p = $Node.Content
    while ($p -lt $Node.End) { $child = Read-DerNode $B $p; $list.Add($child); $p = $child.End }
    return ,$list
}
function Get-DerBytes([byte[]]$B, [int]$Start, [int]$End) {
    $result = New-Object byte[] ($End - $Start)
    [Array]::Copy($B, $Start, $result, 0, $End - $Start)
    return ,$result
}
function Get-OidText([byte[]]$B, $Node) {
    $parts = New-Object System.Collections.Generic.List[string]
    $value = [long]0
    $first = $true
    for ($i = $Node.Content; $i -lt $Node.End; $i++) {
        $value = ($value -shl 7) -bor ([int]$B[$i] -band 0x7f)
        if (([int]$B[$i] -band 0x80) -eq 0) {
            if ($first) {
                $top = [Math]::Min([long][Math]::Floor($value / 40), 2)
                $parts.Add([string]$top); $parts.Add([string]($value - 40 * $top)); $first = $false
            } else { $parts.Add([string]$value) }
            $value = 0
        }
    }
    return ($parts -join ".")
}
function ConvertTo-Hex([byte[]]$Bytes) { return ([BitConverter]::ToString($Bytes)).Replace("-", "").ToLowerInvariant() }
function Get-BytesHash([byte[]]$Bytes, [string]$Name) {
    $algorithm = [System.Security.Cryptography.HashAlgorithm]::Create($Name)
    try { return ConvertTo-Hex $algorithm.ComputeHash($Bytes) } finally { $algorithm.Dispose() }
}

$script:HashOids = @{ "2.16.840.1.101.3.4.2.1" = "SHA256"; "2.16.840.1.101.3.4.2.2" = "SHA384"; "2.16.840.1.101.3.4.2.3" = "SHA512"; "1.3.14.3.2.26" = "SHA1" }
$script:SignatureOids = @{
    "1.2.840.113549.1.1.5"  = @("RSA", "SHA1");   "1.2.840.113549.1.1.11" = @("RSA", "SHA256")
    "1.2.840.113549.1.1.12" = @("RSA", "SHA384"); "1.2.840.113549.1.1.13" = @("RSA", "SHA512")
    "1.2.840.10045.4.3.2"   = @("ECDSA", "SHA256"); "1.2.840.10045.4.3.3" = @("ECDSA", "SHA384"); "1.2.840.10045.4.3.4" = @("ECDSA", "SHA512")
}

# TSTInfo (DER bytes) -> genTime (UTC), hash algorithm, hash of the data.
function Read-TstInfo([byte[]]$Tst) {
    $fields = Get-DerChildren $Tst (Read-DerNode $Tst 0)
    $imprint = Get-DerChildren $Tst $fields[2]
    $algorithm = Get-DerChildren $Tst $imprint[0]
    $gen = $fields[4]
    if ($gen.Tag -ne 0x18) { throw "genTime fehlt" }
    $text = [Text.Encoding]::ASCII.GetString($Tst, $gen.Content, $gen.End - $gen.Content)
    $m = [regex]::Match($text, '^(\d{14})(?:\.(\d+))?Z$')
    if (-not $m.Success) { throw "genTime unlesbar: $text" }
    $styles = [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal
    $time = [DateTime]::ParseExact($m.Groups[1].Value, "yyyyMMddHHmmss", [Globalization.CultureInfo]::InvariantCulture, $styles)
    if ($m.Groups[2].Success) { $time = $time.AddTicks([long](($m.Groups[2].Value + "0000000").Substring(0, 7))) }
    return @{
        GenTime = $time
        Hash = $script:HashOids[(Get-OidText $Tst $algorithm[0])]
        Imprint = ConvertTo-Hex (Get-DerBytes $Tst $imprint[1].Content $imprint[1].End)
    }
}
# The signed token (ContentInfo) inside a TimeStampResp (.tsr file).
function Get-TokenBytes([byte[]]$Tsr) {
    $response = Get-DerChildren $Tsr (Read-DerNode $Tsr 0)
    if ($response.Count -lt 2) { throw "Antwort enthält keinen Zeitstempel" }
    return ,(Get-DerBytes $Tsr $response[1].Start $response[1].End)
}
# TSTInfo read directly from the .tsr (without signature check; for genTime = log and the OpenSSL path).
function Read-TsrInfo([byte[]]$Tsr) {
    $token = Get-TokenBytes $Tsr
    $contentInfo = Get-DerChildren $token (Read-DerNode $token 0)
    $signedData = Read-DerNode $token $contentInfo[1].Content
    $encap = (Get-DerChildren $token $signedData)[2]
    $parts = Get-DerChildren $token $encap
    if ((Get-OidText $token $parts[0]) -ne "1.2.840.113549.1.9.16.1.4") { throw "Inhalt ist kein TSTInfo" }
    $octets = Read-DerNode $token $parts[1].Content
    if ($octets.Tag -ne 0x04) { throw "TSTInfo nicht als einfacher OCTET STRING kodiert" }
    return Read-TstInfo (Get-DerBytes $token $octets.Content $octets.End)
}

function Read-PemCertificates([string]$Path) {
    $list = New-Object System.Collections.Generic.List[object]
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return ,$list }
    $pemText = [IO.File]::ReadAllText($Path)
    foreach ($m in [regex]::Matches($pemText, '-----BEGIN CERTIFICATE-----([A-Za-z0-9+/=\s]+)-----END CERTIFICATE-----')) {
        $list.Add((New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 (,[Convert]::FromBase64String(($m.Groups[1].Value -replace '\s', '')))))
    }
    return ,$list
}

# ECDSA signatures in certificates are DER SEQUENCE { r, s }; .NET expects r || s.
function ConvertTo-P1363([byte[]]$Der, [int]$Size) {
    $parts = Get-DerChildren $Der (Read-DerNode $Der 0)
    $result = New-Object byte[] (2 * $Size)
    for ($k = 0; $k -lt 2; $k++) {
        $start = $parts[$k].Content
        while ($start -lt $parts[$k].End - 1 -and $Der[$start] -eq 0) { $start++ }
        $length = $parts[$k].End - $start
        if ($length -gt $Size) { throw "ECDSA-Signatur unlesbar" }
        [Array]::Copy($Der, $start, $result, $k * $Size + $Size - $length, $length)
    }
    return ,$result
}
# Is $Cert signed by the key of $Issuer? (RSA PKCS#1 v1.5 or ECDSA; other algorithms: no)
function Test-CertificateSignature($Cert, $Issuer) {
    try {
        $raw = $Cert.RawData
        $parts = Get-DerChildren $raw (Read-DerNode $raw 0)
        $tbs = Get-DerBytes $raw $parts[0].Start $parts[0].End
        $algorithm = $script:SignatureOids[(Get-OidText $raw (Get-DerChildren $raw $parts[1])[0])]
        if ($null -eq $algorithm) { return $false }
        $signature = Get-DerBytes $raw ($parts[2].Content + 1) $parts[2].End  # BIT STRING without the unused-bits byte
        $hashName = [System.Security.Cryptography.HashAlgorithmName]::($algorithm[1])
        if ($algorithm[0] -eq "RSA") {
            $key = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($Issuer)
            if ($null -eq $key) { return $false }
            return $key.VerifyData($tbs, $signature, $hashName, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
        }
        $key = [System.Security.Cryptography.X509Certificates.ECDsaCertificateExtensions]::GetECDsaPublicKey($Issuer)
        if ($null -eq $key) { return $false }
        return $key.VerifyData($tbs, (ConvertTo-P1363 $signature (($key.KeySize + 7) -shr 3)), $hashName)
    } catch {
        return $false
    }
}
function Test-ValidAt($Cert, [DateTime]$At) {
    return ($At -ge $Cert.NotBefore.ToUniversalTime() -and $At -le $Cert.NotAfter.ToUniversalTime())
}
function Test-IsCa($Cert) {
    foreach ($ext in $Cert.Extensions) {
        if ($ext -is [System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]) { return $ext.CertificateAuthority }
    }
    return $false
}
# Certificate path from the TSA signer up to a pinned root of root.pem, every
# certificate valid at genTime. Built by hand (signature by signature) instead
# of with X509Chain: X509Chain also uses the Windows certificate store and may
# end at another (cross-signed) root - the result would depend on the PC.
# Returns "" if a path exists, else the reason.
function Find-TrustPath($Signer, $Pool, $Roots, [DateTime]$At) {
    $current = $Signer
    for ($depth = 0; $depth -lt 8; $depth++) {
        if (-not (Test-ValidAt $current $At)) { return "Zertifikat '$($current.Subject)' war zum Zeitpunkt genTime nicht gültig" }
        if ($depth -gt 0 -and -not (Test-IsCa $current)) { return "Zertifikat '$($current.Subject)' ist keine Zertifizierungsstelle" }
        foreach ($root in $Roots) {
            if ($current.IssuerName.Name -eq $root.SubjectName.Name -and (Test-CertificateSignature $current $root)) {
                if (-not (Test-ValidAt $root $At)) { return "Stammzertifikat war zum Zeitpunkt genTime nicht gültig" }
                return ""
            }
        }
        $next = $null
        foreach ($candidate in $Pool) {
            if ($candidate.Thumbprint -eq $current.Thumbprint) { continue }
            if ($current.IssuerName.Name -eq $candidate.SubjectName.Name -and (Test-CertificateSignature $current $candidate)) { $next = $candidate; break }
        }
        if ($null -eq $next) { return "keine Zertifikatskette bis zum Stammzertifikat (tsa-certs/<tsa>/root.pem)" }
        $current = $next
    }
    return "Zertifikatskette zu lang"
}
# ESS signing-certificate attribute (RFC 2634/5035): binds the signer certificate to the signature.
function Test-EssBinding($SignerInfo, $Signer) {
    foreach ($attribute in $SignerInfo.SignedAttributes) {
        $oid = $attribute.Oid.Value
        if ($oid -ne "1.2.840.113549.1.9.16.2.47" -and $oid -ne "1.2.840.113549.1.9.16.2.12") { continue }
        $raw = $attribute.Values[0].RawData
        $certs = Get-DerChildren $raw (Read-DerNode $raw 0)
        $first = Get-DerChildren $raw (Get-DerChildren $raw $certs[0])[0]
        $hashName = "SHA1"
        $hashNode = $first[0]
        if ($oid -eq "1.2.840.113549.1.9.16.2.47") {
            $hashName = "SHA256"  # ESSCertIDv2 default
            if ($first[0].Tag -eq 0x30) {
                $hashName = $script:HashOids[(Get-OidText $raw (Get-DerChildren $raw $first[0])[0])]
                $hashNode = $first[1]
            }
        }
        if (-not $hashName) { return $false }
        return ((ConvertTo-Hex (Get-DerBytes $raw $hashNode.Content $hashNode.End)) -ceq (Get-BytesHash $Signer.RawData $hashName))
    }
    return $false
}

# Complete check of one token without OpenSSL (.NET of Windows):
# CMS signature (SignedCms.CheckSignature, signature only), signer certificate
# bound by the ESS attribute, timeStamping usage, path to the pinned root at
# genTime, hash of the data = messageImprint. Result: Ok ($true / $false /
# $null = could not be checked), Message, GenTime (UTC).
function Test-TokenDotNet([string]$DataPath, [string]$TsrPath, [string]$TsaDir) {
    try {
        $tsr = [IO.File]::ReadAllBytes($TsrPath)
        $tokenBytes = Get-TokenBytes $tsr
        $cms = New-Object System.Security.Cryptography.Pkcs.SignedCms
        $cms.Decode($tokenBytes)
    } catch {
        return @{ Ok = $null; Message = "Zeitstempel mit .NET nicht lesbar: $($_.Exception.Message)" }
    }
    try {
        $roots = Read-PemCertificates (Join-Path $TsaDir "root.pem")
        if ($roots.Count -eq 0) { return @{ Ok = $false; Message = "Stammzertifikat tsa-certs/<tsa>/root.pem fehlt" } }
        $pool = New-Object System.Collections.Generic.List[object]
        foreach ($cert in $cms.Certificates) { $pool.Add($cert) }
        foreach ($name in @("chain.pem", "signers.pem")) { foreach ($cert in (Read-PemCertificates (Join-Path $TsaDir $name))) { $pool.Add($cert) } }
        $extra = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2Collection
        foreach ($cert in $pool) { [void]$extra.Add($cert) }
        if ($cms.SignerInfos.Count -ne 1) { return @{ Ok = $false; Message = "Zeitstempel hat nicht genau eine Signatur" } }
        if ($cms.ContentInfo.ContentType.Value -ne "1.2.840.113549.1.9.16.1.4") { return @{ Ok = $false; Message = "Inhalt ist kein TSTInfo" } }
        try { $cms.CheckSignature($extra, $true) } catch { return @{ Ok = $false; Message = "Signatur ungültig ($($_.Exception.GetBaseException().Message.Trim()))" } }
        $signerInfo = $cms.SignerInfos[0]
        $signer = $signerInfo.Certificate
        if ($null -eq $signer) { return @{ Ok = $false; Message = "Signer-Zertifikat nicht gefunden" } }
        $info = Read-TstInfo ([byte[]]$cms.ContentInfo.Content)
        if (-not (Test-EssBinding $signerInfo $signer)) { return @{ Ok = $false; Message = "Signer-Zertifikat nicht an die Signatur gebunden (ESS)"; GenTime = $info.GenTime } }
        $usage = $false
        foreach ($ext in $signer.Extensions) {
            if ($ext -is [System.Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]) {
                foreach ($u in $ext.EnhancedKeyUsages) { if ($u.Value -eq "1.3.6.1.5.5.7.3.8") { $usage = $true } }
            }
        }
        if (-not $usage) { return @{ Ok = $false; Message = "Signer-Zertifikat ist nicht für Zeitstempel bestimmt (EKU)"; GenTime = $info.GenTime } }
        $path = Find-TrustPath $signer $pool $roots $info.GenTime
        if ($path) { return @{ Ok = $false; Message = $path; GenTime = $info.GenTime } }
        if (-not $info.Hash) { return @{ Ok = $false; Message = "Hash-Verfahren des Zeitstempels nicht unterstützt"; GenTime = $info.GenTime } }
        if ((Get-BytesHash ([IO.File]::ReadAllBytes($DataPath)) $info.Hash) -cne $info.Imprint) {
            return @{ Ok = $false; Message = "Zeitstempel gehört zu anderen Daten (Hash stimmt nicht)"; GenTime = $info.GenTime }
        }
        return @{ Ok = $true; Message = "gültig"; GenTime = $info.GenTime }
    } catch {
        return @{ Ok = $null; Message = "Prüfung mit .NET nicht möglich: $($_.Exception.Message)" }
    }
}
function Format-Utc([DateTime]$Time) { return $Time.ToString("dd.MM.yyyy HH:mm", [Globalization.CultureInfo]::InvariantCulture) + " UTC" }
function Format-Duration([double]$Seconds) {
    $Seconds = [Math]::Abs($Seconds)
    if ($Seconds -lt 7200) { return "$([Math]::Max(1, [Math]::Round($Seconds / 60))) Minuten" }
    if ($Seconds -lt 172800) { return "$([Math]::Round($Seconds / 3600)) Stunden" }
    return "$([Math]::Round($Seconds / 86400)) Tage"
}
function ConvertFrom-UtcText([string]$Iso) {
    try {
        $styles = [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal
        return [DateTimeOffset]::Parse($Iso, [Globalization.CultureInfo]::InvariantCulture, $styles).UtcDateTime
    } catch {
        return $null
    }
}

# ------------------------------------------------- single token (-Zeitstempel)
if ($Zeitstempel) {
    $single = 2
    try {
        if (-not $script:DotNetReady) { throw ".NET (System.Security) nicht verfügbar" }
        $tsaFolder = $TsaOrdner
        if (-not $tsaFolder) { $tsaFolder = Split-Path -Parent (Resolve-Path -LiteralPath $Zeitstempel).Path }
        $r = Test-TokenDotNet (Resolve-Path -LiteralPath $Daten).Path (Resolve-Path -LiteralPath $Zeitstempel).Path (Resolve-Path -LiteralPath $tsaFolder).Path
        if ($r.Ok -eq $true) { Write-Line "OK       Zeitstempel gültig, genTime $(Format-Utc $r.GenTime) (geprüft mit .NET)."; $single = 0 }
        elseif ($r.Ok -eq $false) { Write-Line "FEHLER   Zeitstempel ungültig: $($r.Message)"; $single = 1 }
        else { Write-Line "NICHT GEPRÜFT  $($r.Message)" }
    } catch {
        Write-Line "NICHT GEPRÜFT  $($_.Exception.Message)"
    }
    exit $single
}

$exitCode = 0
try {
    Write-Line "Prüfung eines Prüfpakets des Belegarchivs (pruefen.ps1, PowerShell $($PSVersionTable.PSVersion))"
    Write-Line "Paket: $Paket"

    # ------------------------------------------------------- 1. checksums
    Write-Abschnitt "1. Vollständigkeit des Pakets (PRUEFSUMMEN.sha256)"
    $listed = @{}
    $sumsPath = Get-RelPath "PRUEFSUMMEN.sha256"
    if (-not (Test-Path -LiteralPath $sumsPath -PathType Leaf)) {
        Write-Fehler "PRUEFSUMMEN.sha256 fehlt."
    } else {
        $bad = 0
        foreach ($line in [IO.File]::ReadAllLines($sumsPath, $script:Utf8)) {
            if (-not $line) { continue }
            $m = [regex]::Match($line, '^([0-9a-f]{64}) \*(.+)$')
            if (-not $m.Success) { Write-Fehler "PRUEFSUMMEN.sha256: unlesbare Zeile '$line'"; $bad++; continue }
            $rel = $m.Groups[2].Value
            $listed[$rel] = $m.Groups[1].Value
            $full = Get-RelPath $rel
            if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { Write-Fehler "Datei fehlt im Paket: $rel"; $bad++; continue }
            if ((Get-FileSha $full) -cne $m.Groups[1].Value) {
                Write-Fehler "Datei im Paket verändert: $rel (SHA-256 stimmt nicht mit PRUEFSUMMEN.sha256)"
                $bad++
            }
        }
        foreach ($file in @(Get-ChildItem -LiteralPath $Paket -Recurse -File -Force)) {
            $rel = $file.FullName.Substring($Paket.Length + 1).Replace('\', '/')
            if ($rel -eq "PRUEFSUMMEN.sha256" -or $listed.ContainsKey($rel)) { continue }
            Write-Warnung "Zusätzliche Datei, nicht in PRUEFSUMMEN.sha256: $rel"
        }
        if ($bad -eq 0) { Write-Ok "$($listed.Count) Dateien vorhanden und unverändert." }
    }
    $paketInfo = $null
    $paketJson = Get-RelPath "paket.json"
    if (Test-Path -LiteralPath $paketJson -PathType Leaf) {
        $paketInfo = ConvertFrom-Json (Read-Utf8 $paketJson)
        Write-Info "Auswahl: $($paketInfo.selection.label) $($paketInfo.selection.from) bis $($paketInfo.selection.to) (nach $($paketInfo.selection.basis)), $($paketInfo.count) Beleg(e)"
        Write-Info "Erstellt: $($paketInfo.created_at_utc) (UTC) mit Belegarchiv $($paketInfo.app_version), Protokollstand seq $($paketInfo.log_head.seq)"
    } else {
        Write-Fehler "paket.json fehlt."
    }

    # ----------------------------------------------------------- 2. log
    Write-Abschnitt "2. Protokoll (Hashkette)"
    $logDir = Get-RelPath "log"
    $months = @()
    if (Test-Path -LiteralPath $logDir -PathType Container) {
        $months = @(Get-ChildItem -LiteralPath $logDir -File | Where-Object { $_.Name -match '^\d{4}-(0[1-9]|1[0-2])\.jsonl$' } | Sort-Object Name)
    }
    $expected = [long]1
    $prev = "0" * 64
    $chainOk = $true
    $count = 0
    $hashBySeq = @{}
    $archived = @{}
    $tokens = @{}
    $otsVersions = @{}
    $seals = New-Object System.Collections.Generic.List[object]
    $reseals = New-Object System.Collections.Generic.List[object]
    $reports = @{}
    $entries = New-Object System.Collections.Generic.List[object]  # for the time proof (section 9)
    $belegTime = @{}  # Beleg-ID -> archiving time, log head named by the manifest, manifest = log
    if ($months.Count -eq 0) { Write-Fehler "Kein Protokoll im Paket (log/JJJJ-MM.jsonl fehlt)."; $chainOk = $false }
    foreach ($month in $months) {
        $bytes = [IO.File]::ReadAllBytes($month.FullName)
        $start = 0
        $lineNo = 0
        while ($start -lt $bytes.Length) {
            $end = [Array]::IndexOf($bytes, [byte]10, $start)
            if ($end -lt 0) {
                if ($chainOk) { Write-Fehler "log/$($month.Name): letzte Zeile unvollständig (abgebrochener Schreibvorgang oder gekürzt)."; $chainOk = $false }
                break
            }
            $lineNo++
            $where = "log/$($month.Name) Zeile $lineNo"
            $line = $null
            try { $line = $script:Utf8.GetString($bytes, $start, $end - $start) } catch { $line = $null }
            $start = $end + 1
            if ($null -eq $line) {
                if ($chainOk) { Write-Fehler "$($where): kein gültiges UTF-8 (verändert)."; $chainOk = $false }
                continue
            }
            $m = $script:ReLine.Match($line)
            if (-not $m.Success) {
                if ($chainOk) { Write-Fehler "$($where): hat nicht das Format eines Protokolleintrags (verändert, leer oder beschädigt)."; $chainOk = $false }
                continue
            }
            $seq = [long]$m.Groups[7].Value
            $hash = $m.Groups[3].Value
            if ($chainOk) {
                if ($seq -ne $expected) {
                    Write-Fehler "$($where): Sequenzbruch - erwartet seq $expected, gefunden seq $seq (Eintrag oder Monatsdatei gelöscht, eingefügt oder vertauscht)."
                    $chainOk = $false
                } elseif ($m.Groups[6].Value -cne $prev) {
                    Write-Fehler "$($where) (seq $seq): prev_hash passt nicht zum vorherigen Eintrag (Kette unterbrochen)."
                    $chainOk = $false
                } else {
                    $calc = Get-BytesSha256 ($script:Utf8.GetBytes($m.Groups[1].Value + $m.Groups[4].Value))
                    if ($calc -cne $hash) {
                        Write-Fehler "$($where) (seq $seq): Eintrag wurde verändert (entry_hash stimmt nicht)."
                        $chainOk = $false
                    }
                }
                if ($chainOk) { $prev = $hash; $expected++; $count++ }
            }
            $hashBySeq[$seq] = $hash
            $event = $m.Groups[5].Value
            $data = $m.Groups[2].Value
            # Entries written by sealing itself and the backup's receipts need no witness of their own (as in the program).
            $neutral = ($event -eq "log_sealed" -or $event -eq "backup_confirmed" -or $event -eq "backup_files_confirmed" -or $event -eq "backup_failed") -or (($event -eq "timestamp_failed" -or $event -eq "clock_skew_detected") -and $data.Contains('"target":"seal"'))
            $entries.Add(@{ Seq = $seq; Ts = (ConvertFrom-UtcText $m.Groups[8].Value); Neutral = $neutral; Id = $null })
            if ($event -eq "beleg_archived") {
                $d = $script:ReArchived.Match($data)
                if ($d.Success) {
                    $archived[$d.Groups[1].Value] = @{ Seq = $seq; ManifestSha = $d.Groups[2].Value; Sha = $d.Groups[3].Value }
                    $entries[$entries.Count - 1].Id = $d.Groups[1].Value
                }
            } elseif ($event -eq "timestamp_obtained") {
                $d = $script:ReToken.Match($data)
                if ($d.Success) {
                    $id = $d.Groups[2].Value
                    if (-not $tokens.ContainsKey($id)) { $tokens[$id] = @{} }
                    if (-not $tokens[$id].ContainsKey($d.Groups[4].Value)) {
                        $tokens[$id][$d.Groups[4].Value] = @{ Sha = $d.Groups[5].Value; GenTime = $d.Groups[1].Value }
                    }
                }
            } elseif ($event -eq "ots_stamped" -or $event -eq "ots_upgraded") {
                $d = $script:ReOts.Match($data)
                if ($d.Success) {
                    $id = $d.Groups[1].Value
                    if (-not $otsVersions.ContainsKey($id)) { $otsVersions[$id] = New-Object System.Collections.Generic.List[string] }
                    $otsVersions[$id].Add($d.Groups[2].Value)
                }
            } elseif ($event -eq "log_sealed") {
                $d = $script:ReSealed.Match($data)
                if ($d.Success) {
                    $seals.Add(@{ EntrySeq = $seq; Hash = $d.Groups[1].Value; File = $d.Groups[2].Value; Seq = [long]$d.Groups[3].Value; Tokens = (Get-TsaItems $d.Groups[4].Value) })
                }
            } elseif ($event -eq "archive_resealed") {
                $d = $script:ReResealed.Match($data)
                if ($d.Success) {
                    $reseals.Add(@{ EntrySeq = $seq; File = $d.Groups[2].Value; FileSha = $d.Groups[3].Value; RootHash = $d.Groups[5].Value; Tokens = (Get-TsaItems $d.Groups[6].Value) })
                }
            } elseif ($event -eq "archive_verified") {
                foreach ($r in $script:ReReportItem.Matches($data)) { $reports[$r.Groups[1].Value] = $r.Groups[2].Value }
            }
        }
    }
    $lastSeq = $expected - 1
    if ($chainOk) { Write-Ok "Hashkette ununterbrochen: $count Einträge (seq 1 bis $lastSeq), letzter entry_hash $prev." }
    if ($paketInfo -and $paketInfo.log_head -and $chainOk -and [long]$paketInfo.log_head.seq -gt $lastSeq) {
        Write-Fehler "Protokoll ist kürzer als beim Erstellen des Pakets (seq $($paketInfo.log_head.seq) erwartet, endet bei $lastSeq)."
    }

    # --------------------------------------------------------- 3. Belege
    Write-Abschnitt "3. Belege (Original, Manifest, Zeitstempel-Dateien)"
    $checks = New-Object System.Collections.Generic.List[object]   # for OpenSSL: data, tsr, tsa, genTime
    $belegFolders = @{}
    $archivDir = Get-RelPath "archiv"
    if (Test-Path -LiteralPath $archivDir -PathType Container) {
        foreach ($year in @(Get-ChildItem -LiteralPath $archivDir -Directory)) {
            foreach ($monthDir in @(Get-ChildItem -LiteralPath $year.FullName -Directory)) {
                foreach ($folder in @(Get-ChildItem -LiteralPath $monthDir.FullName -Directory)) { $belegFolders[$folder.Name] = $folder.FullName }
            }
        }
    }
    if ($paketInfo) {
        foreach ($id in @($paketInfo.belege)) {
            if (-not $belegFolders.ContainsKey($id)) { Write-Fehler "Beleg $id fehlt im Paket (laut paket.json enthalten)." }
        }
    }
    $okBelege = 0
    foreach ($id in @($belegFolders.Keys | Sort-Object)) {
        $folder = $belegFolders[$id]
        $folderRel = $folder.Substring($Paket.Length + 1).Replace('\', '/')
        if (-not $archived.ContainsKey($id)) { Write-Fehler "$($id): Beleg-Ordner $folderRel hat keinen Protokolleintrag (beleg_archived)."; continue }
        $rec = $archived[$id]
        $before = $script:Errors.Count
        $manifestPath = Join-Path $folder "manifest.json"
        if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { Write-Fehler "$($id): manifest.json fehlt."; continue }
        if ((Get-FileSha $manifestPath) -cne $rec.ManifestSha) {
            Write-Fehler "$($id): Manifest wurde verändert (SHA-256 von manifest.json stimmt nicht mit dem Protokoll überein)."
        }
        $manifest = $null
        try { $manifest = ConvertFrom-Json (Read-Utf8 $manifestPath) } catch { Write-Fehler "$($id): manifest.json ist kein gültiges JSON."; continue }
        # For the time proof: archiving time (PC clock) and the log head the manifest names (only if it is in the chain).
        $archivedAt = $manifest.archived_at_utc
        if ($archivedAt -is [DateTime]) { $archivedAt = $archivedAt.ToUniversalTime() } else { $archivedAt = ConvertFrom-UtcText ([string]$archivedAt) }
        $headSeq = $null
        if ($manifest.log_head_at_ingest -and $manifest.log_head_at_ingest.seq) {
            $candidateSeq = [long]$manifest.log_head_at_ingest.seq
            if ($hashBySeq.ContainsKey($candidateSeq) -and $hashBySeq[$candidateSeq] -ceq [string]$manifest.log_head_at_ingest.entry_hash) { $headSeq = $candidateSeq }
        }
        $belegTime[$id] = @{ Archived = $archivedAt; Head = $headSeq; ManifestOk = ((Get-FileSha $manifestPath) -ceq $rec.ManifestSha) }
        $originalPath = Join-Path $folder ([string]$manifest.stored_filename)
        if (-not (Test-Path -LiteralPath $originalPath -PathType Leaf)) {
            Write-Fehler "$($id): Original $($manifest.stored_filename) fehlt."
        } else {
            $sha = Get-FileSha $originalPath
            if ($sha -cne [string]$manifest.sha256) { Write-Fehler "$($id): Original wurde verändert (SHA-256 stimmt nicht mit dem Manifest überein)." }
            if ($sha -cne $rec.Sha) { Write-Fehler "$($id): SHA-256 des Originals stimmt nicht mit dem Protokoll überein." }
            if ((Get-FileSha $originalPath "SHA512") -cne [string]$manifest.sha512) { Write-Fehler "$($id): SHA-512 des Originals stimmt nicht mit dem Manifest überein." }
        }
        $logged = @{}
        if ($tokens.ContainsKey($id)) {
            foreach ($tsa in @($tokens[$id].Keys | Sort-Object)) {
                $t = $tokens[$id][$tsa]
                $name = "manifest.json.$tsa.tsr"
                $logged[$name] = $true
                $tsr = Join-Path $folder $name
                if (-not (Test-Path -LiteralPath $tsr -PathType Leaf)) { Write-Fehler "$($id): Zeitstempel $name fehlt."; continue }
                if ((Get-FileSha $tsr) -cne $t.Sha) { Write-Fehler "$($id): Zeitstempel $name wurde verändert (SHA-256 ≠ Protokoll)."; continue }
                $checks.Add(@{ Data = $manifestPath; Tsr = $tsr; Tsa = $tsa; GenTime = $t.GenTime; Label = "$id $tsa"; Kind = "beleg"; Ref = $id })
            }
        }
        foreach ($extra in @(Get-ChildItem -LiteralPath $folder -File -Filter "manifest.json.*.tsr")) {
            if (-not $logged.ContainsKey($extra.Name)) { Write-Warnung "$($id): $($extra.Name) ist nicht im Protokoll verzeichnet." }
        }
        $otsPath = Join-Path $folder "manifest.json.ots"
        if ($otsVersions.ContainsKey($id)) {
            if (-not (Test-Path -LiteralPath $otsPath -PathType Leaf)) { Write-Fehler "$($id): OpenTimestamps-Nachweis fehlt." }
            elseif ((Get-FileSha $otsPath) -cne $otsVersions[$id][$otsVersions[$id].Count - 1]) { Write-Fehler "$($id): OpenTimestamps-Nachweis wurde verändert (SHA-256 ≠ Protokoll)." }
        }
        if ($script:Errors.Count -eq $before) {
            $okBelege++
            $n = 0
            if ($tokens.ContainsKey($id)) { $n = $tokens[$id].Count }
            Write-Ok "$($id): Original (SHA-256 und SHA-512), Manifest und $n Zeitstempel-Datei(en) stimmen mit Manifest und Protokoll überein."
        }
    }
    if ($belegFolders.Count -eq 0) { Write-Fehler "Das Paket enthält keine Belege (Ordner archiv/ leer)." }

    # ----------------------------------------------------------- 4. seals
    Write-Abschnitt "4. Protokoll-Siegel (Schutz gegen ein gekürztes Protokoll)"
    $sealNames = @{}
    $newestSeal = $null
    foreach ($s in $seals) {
        $sealNames[$s.File] = $true
        $path = Get-RelPath $s.File
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { Write-Fehler "Siegel $($s.File) fehlt (protokolliert in seq $($s.EntrySeq))."; continue }
        $doc = Read-Utf8 $path
        $docHash = [regex]::Match($doc, '"entry_hash":"([0-9a-f]{64})"').Groups[1].Value
        $docSeq = [regex]::Match($doc, '"seq":([0-9]+)').Groups[1].Value
        if ($docHash -cne $s.Hash -or $docSeq -ne [string]$s.Seq) { Write-Fehler "Siegel $($s.File) passt nicht zum Protokolleintrag seq $($s.EntrySeq) (verändert)."; continue }
        if (-not $hashBySeq.ContainsKey([long]$s.Seq) -or [long]$s.Seq -gt $lastSeq) {
            Write-Fehler "Protokoll wurde gekürzt: Siegel $($s.File) bestätigt Eintrag seq $($s.Seq), das Protokoll endet bei seq $lastSeq."
        } elseif ($hashBySeq[[long]$s.Seq] -cne $s.Hash) {
            Write-Fehler "Protokoll wurde verändert: Eintrag seq $($s.Seq) passt nicht zum Siegel $($s.File)."
        }
        foreach ($t in $s.Tokens) {
            $tsr = "$path.$($t.Tsa).tsr"
            if (-not (Test-Path -LiteralPath $tsr -PathType Leaf)) { Write-Fehler "Zeitstempel $($s.File).$($t.Tsa).tsr des Siegels fehlt."; continue }
            if ((Get-FileSha $tsr) -cne $t.Sha) { Write-Fehler "Zeitstempel $($s.File).$($t.Tsa).tsr des Siegels wurde verändert."; continue }
            $covers = $null
            if ($hashBySeq.ContainsKey([long]$s.Seq) -and $hashBySeq[[long]$s.Seq] -ceq $s.Hash) { $covers = [long]$s.Seq }
            $checks.Add(@{ Data = $path; Tsr = $tsr; Tsa = $t.Tsa; GenTime = $t.GenTime; Label = "Siegel $($s.File) $($t.Tsa)"; Kind = "seal"; Ref = $covers })
        }
        if ($null -eq $newestSeal -or $s.Seq -gt $newestSeal.Seq) { $newestSeal = $s }
    }
    $unloggedSeals = New-Object System.Collections.Generic.List[string]
    $sealDir = Get-RelPath "log/seals"
    if (Test-Path -LiteralPath $sealDir -PathType Container) {
        foreach ($file in @(Get-ChildItem -LiteralPath $sealDir -File -Filter "*.json")) {
            $rel = "log/seals/$($file.Name)"
            if (-not $sealNames.ContainsKey($rel)) {
                $unloggedSeals.Add($rel)
                Write-Warnung "Siegel $rel ist nicht im Protokoll verzeichnet; mit gültigem Zeitstempel (siehe 8.) beweist es ein gekürztes Protokoll."
                foreach ($tsr in @(Get-ChildItem -LiteralPath $sealDir -File -Filter "$($file.Name).*.tsr")) {
                    $tsa = $tsr.Name.Substring($file.Name.Length + 1, $tsr.Name.Length - $file.Name.Length - 5)
                    $checks.Add(@{ Data = $file.FullName; Tsr = $tsr.FullName; Tsa = $tsa; GenTime = ""; Label = "Siegel $rel $tsa"; Unlogged = $true; Kind = "unlogged"; Ref = $null })
                }
            }
        }
    }
    if ($seals.Count -eq 0) { Write-Hinweis "Kein Protokoll-Siegel im Paket (das Programm versiegelt täglich, sobald es online ist)." }
    elseif ($newestSeal) { Write-Ok "$($seals.Count) Siegel passen zur Hashkette; das neueste bestätigt das Protokoll bis seq $($newestSeal.Seq)." }

    # --------------------------------------------------------- 5. re-seals
    Write-Abschnitt "5. Re-Siegel (jährliche Erneuerung der Zeitstempel)"
    foreach ($r in $reseals) {
        $path = Get-RelPath $r.File
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { Write-Fehler "Re-Siegel $($r.File) fehlt."; continue }
        if ((Get-FileSha $path) -cne $r.FileSha) { Write-Fehler "Re-Siegel $($r.File) wurde verändert (SHA-256 ≠ Protokoll)."; continue }
        $doc = Read-Utf8 $path
        $listText = New-Object System.Text.StringBuilder
        $entryCount = 0
        $checked = 0
        $notInPackage = 0
        $before = $script:Errors.Count
        foreach ($e in $script:ReResealEntry.Matches($doc)) {
            $entryCount++
            $rel = $e.Groups[1].Value
            $sha = $e.Groups[2].Value
            $size = [long]$e.Groups[3].Value
            [void]$listText.Append("$sha $size $rel`n")
            $full = Get-RelPath $rel
            $inPackage = Test-Path -LiteralPath $full -PathType Leaf
            if ($rel.StartsWith("archiv/")) {
                $parts = $rel.Split('/')
                if (-not $belegFolders.ContainsKey($parts[3])) { $notInPackage++; continue }
            } elseif ($rel.StartsWith("pruefberichte/") -and -not $inPackage) { $notInPackage++; continue }
            if (($rel.StartsWith("log/") -and $rel.EndsWith(".jsonl")) -or $rel.StartsWith("tsa-certs/")) {
                if ((Get-PrefixSha256 $full $size) -cne $sha) { Write-Fehler "$rel ist kürzer oder anders als beim Re-Siegel $($r.File) (nur Anhängen erlaubt)." }
                $checked++
                continue
            }
            if (-not $inPackage) { Write-Fehler "$rel fehlt (im Re-Siegel $($r.File) aufgeführt)."; continue }
            $current = Get-FileSha $full
            if ($current -cne $sha) {
                $upgraded = $false
                if ($rel.EndsWith("/manifest.json.ots")) {
                    $id = $rel.Split('/')[3]
                    if ($otsVersions.ContainsKey($id)) {
                        $versions = $otsVersions[$id]
                        $upgraded = ($versions.Contains($sha) -and $current -ceq $versions[$versions.Count - 1])
                    }
                }
                if (-not $upgraded) { Write-Fehler "$rel wurde nach dem Re-Siegel $($r.File) verändert." }
            }
            $checked++
        }
        $root = Get-BytesSha256 ($script:Utf8.GetBytes($listText.ToString()))
        $docRoot = [regex]::Match($doc, '"root_hash":"([0-9a-f]{64})"').Groups[1].Value
        if ($root -cne $docRoot -or $root -cne $r.RootHash) { Write-Fehler "Re-Siegel $($r.File): Gesamt-Hash stimmt nicht mit der Liste bzw. dem Protokoll überein." }
        foreach ($t in $r.Tokens) {
            $tsr = "$path.$($t.Tsa).tsr"
            if (-not (Test-Path -LiteralPath $tsr -PathType Leaf)) { Write-Fehler "Zeitstempel $($r.File).$($t.Tsa).tsr des Re-Siegels fehlt."; continue }
            if ((Get-FileSha $tsr) -cne $t.Sha) { Write-Fehler "Zeitstempel $($r.File).$($t.Tsa).tsr des Re-Siegels wurde verändert."; continue }
            # The re-seal names the log head at its creation: a time witness if that head is in the chain.
            $head = [regex]::Match($doc, '"log_head":\{"entry_hash":"([0-9a-f]{64})","seq":([0-9]+)\}')
            $covers = $null
            if ($head.Success -and $hashBySeq.ContainsKey([long]$head.Groups[2].Value) -and $hashBySeq[[long]$head.Groups[2].Value] -ceq $head.Groups[1].Value) { $covers = [long]$head.Groups[2].Value }
            $checks.Add(@{ Data = $path; Tsr = $tsr; Tsa = $t.Tsa; GenTime = $t.GenTime; Label = "Re-Siegel $($r.File) $($t.Tsa)"; Kind = "reseal"; Ref = $covers })
        }
        if ($script:Errors.Count -eq $before) {
            Write-Ok "Re-Siegel $($r.File): $entryCount Einträge, Gesamt-Hash stimmt; $checked im Paket enthaltene Dateien unverändert ($notInPackage betreffen Belege ausserhalb des Pakets)."
        }
    }
    if ($reseals.Count -eq 0) { Write-Hinweis "Kein Re-Siegel im Paket (wird jährlich erstellt)." }

    # ------------------------------------------------------ 6. Prüfbericht
    Write-Abschnitt "6. Prüfbericht des Programms"
    $reportDir = Get-RelPath "pruefberichte"
    $reportFiles = @()
    if (Test-Path -LiteralPath $reportDir -PathType Container) { $reportFiles = @(Get-ChildItem -LiteralPath $reportDir -Recurse -File) }
    foreach ($file in $reportFiles) {
        $rel = $file.FullName.Substring($Paket.Length + 1).Replace('\', '/')
        if (-not $reports.ContainsKey($rel)) { Write-Warnung "Prüfbericht $rel ist nicht im Protokoll verzeichnet."; continue }
        if ((Get-FileSha $file.FullName) -cne $reports[$rel]) { Write-Fehler "Prüfbericht $rel wurde verändert (SHA-256 ≠ Protokoll)."; continue }
        Write-Ok "Prüfbericht $rel stimmt mit dem Protokoll überein."
        if ($rel.EndsWith(".txt")) {
            foreach ($line in [IO.File]::ReadAllLines($file.FullName, $script:Utf8)) {
                # Quoted from the program's own earlier report, clearly labelled so it is
                # never mistaken for the result of THIS check (see ERGEBNIS at the end).
                if ($line.StartsWith("Ergebnis:") -or $line.StartsWith("Geprüft:") -or $line.StartsWith("Zeitnachweis:")) { Write-Info "(laut damaligem Prüfbericht) $line" }
            }
        }
    }
    if ($reportFiles.Count -eq 0) { Write-Hinweis "Kein Prüfbericht im Paket." }

    # ------------------------------------------------ 7. trust anchors
    Write-Abschnitt "7. Stammzertifikate der Zeitstempelstellen (tsa-certs/<tsa>/root.pem)"
    $certDir = Get-RelPath "tsa-certs"
    if (Test-Path -LiteralPath $certDir -PathType Container) {
        foreach ($dir in @(Get-ChildItem -LiteralPath $certDir -Directory | Sort-Object Name)) {
            $pem = Join-Path $dir.FullName "root.pem"
            if (-not (Test-Path -LiteralPath $pem -PathType Leaf)) { continue }
            $prints = New-Object System.Collections.Generic.List[string]
            foreach ($b in [regex]::Matches((Read-Utf8 $pem), '-----BEGIN CERTIFICATE-----([A-Za-z0-9+/=\s]+)-----END CERTIFICATE-----')) {
                $prints.Add((Get-BytesSha256 ([Convert]::FromBase64String(($b.Groups[1].Value -replace '\s', '')))))
            }
            if ($script:KnownRoots.ContainsKey($dir.Name)) {
                if ($prints.Contains($script:KnownRoots[$dir.Name])) { Write-Ok "$($dir.Name): Stammzertifikat entspricht dem bekannten Fingerabdruck $($script:KnownRoots[$dir.Name].Substring(0, 16))…" }
                else { Write-Fehler "$($dir.Name): root.pem ist NICHT das bekannte Stammzertifikat (SHA-256 $($prints -join ', ')); Zeitstempel damit nicht prüfen." }
            } else {
                Write-Hinweis "$($dir.Name): eigene Zeitstempelstelle, Stammzertifikat SHA-256 $($prints -join ', ') - bitte unabhängig bestätigen."
            }
        }
    }

    # ------------------------------------------- 8. timestamps (crypto)
    Write-Abschnitt "8. Zeitstempel kryptografisch prüfen (OpenSSL oder .NET)"
    # genTime and hash are read from each token itself; the genTime in the log must be the one in the token.
    foreach ($c in $checks) {
        $c.Verified = $null
        try { $c.Info = Read-TsrInfo ([IO.File]::ReadAllBytes($c.Tsr)) } catch { $c.Info = $null }
        if ($null -eq $c.Info) {
            if (-not $c.ContainsKey("Unlogged")) { Write-Fehler "$($c.Label): Zeitstempel nicht lesbar." }
            continue
        }
        if ($c.GenTime) {
            $logged = ConvertFrom-UtcText $c.GenTime
            if ($null -eq $logged -or $logged -ne $c.Info.GenTime) { Write-Fehler "$($c.Label): genTime im Zeitstempel ($(Format-Utc $c.Info.GenTime)) weicht vom Protokoll ($($c.GenTime)) ab." }
        }
    }
    $exe = $null
    if (-not $OhneOpenSsl) {
        if ($OpenSsl) { if (Test-Path -LiteralPath $OpenSsl -PathType Leaf) { $exe = $OpenSsl } else { Write-Warnung "OpenSSL nicht gefunden: $OpenSsl" } }
        elseif ($env:OPENSSL -and (Test-Path -LiteralPath $env:OPENSSL -PathType Leaf)) { $exe = $env:OPENSSL }
        else {
            $cmd = Get-Command openssl -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($cmd) { $exe = $cmd.Source }
        }
    }
    function Get-VerifyArguments($c) {
        $tsaDir = Get-RelPath "tsa-certs/$($c.Tsa)"
        $list = @("ts", "-verify", "-data", $c.Data, "-in", $c.Tsr, "-CAfile", (Join-Path $tsaDir "root.pem"))
        $chain = Join-Path $tsaDir "chain.pem"
        if (Test-Path -LiteralPath $chain -PathType Leaf) { $list += @("-untrusted", $chain) }
        if ($c.GenTime) {
            $at = Get-UnixTime $c.GenTime
            if ($null -ne $at) { $list += @("-attime", [string]$at) }
        }
        return ,$list
    }
    $toVerify = @($checks | Where-Object { $null -ne $_.Info -or $_.ContainsKey("Unlogged") })
    $loggedCount = @($toVerify | Where-Object { -not $_.ContainsKey("Unlogged") }).Count
    $method = ""
    if ($null -ne $exe) {
        $method = "OpenSSL"
        Write-Info "OpenSSL: $exe"
        foreach ($c in $toVerify) {
            $result = Invoke-Native $exe (Get-VerifyArguments $c)
            $c.Verified = ($result.Code -eq 0 -and $result.Output -match 'Verification: OK')
            $c.Detail = (($result.Output -split "`n") | Where-Object { $_ -match '\S' } | Select-Object -Last 2) -join ' / '
        }
    } elseif (-not $OhneDotNet -and $script:DotNetReady) {
        $method = ".NET"
        foreach ($c in $toVerify) {
            $r = Test-TokenDotNet $c.Data $c.Tsr (Get-RelPath "tsa-certs/$($c.Tsa)")
            $c.Verified = $r.Ok
            $c.Detail = $r.Message
            if ($null -eq $r.Ok -and -not $c.ContainsKey("Unlogged")) { Write-NichtGeprueft "$($c.Label): $($r.Message)" }
        }
    } else {
        $why = "OpenSSL nicht gefunden"
        if (-not $script:DotNetReady) { $why += " und .NET-Prüfung nicht verfügbar" } elseif ($OhneDotNet) { $why += ", .NET-Prüfung abgeschaltet (-OhneDotNet)" }
        if ($loggedCount -gt 0) { Write-NichtGeprueft "$loggedCount Zeitstempel: Signaturen nicht kryptografisch geprüft ($why)." }
        Write-Info "Befehle (im Paket-Ordner; -attime = Zeitpunkt des Zeitstempels, damit auch nach Ablauf der Zertifikate):"
        foreach ($c in @($toVerify | Select-Object -First 3)) {
            $relArgs = (Get-VerifyArguments $c) | ForEach-Object { if ($_.StartsWith($Paket)) { Format-Argument $_.Substring($Paket.Length + 1).Replace('\', '/') } else { $_ } }
            Write-Info ("openssl " + ($relArgs -join " "))
        }
    }
    if ($method) {
        $okCount = 0
        foreach ($c in $toVerify) {
            if ($c.ContainsKey("Unlogged")) {
                if ($c.Verified -eq $true) { Write-Fehler "$($c.Label): gültig zeitgestempeltes Siegel ohne Protokolleintrag - das Protokoll wurde gekürzt." }
                continue
            }
            if ($c.Verified -eq $true) { $okCount++ }
            elseif ($c.Verified -eq $false) { Write-Fehler "$($c.Label): Zeitstempel ungültig - $($c.Detail)" }
        }
        if ($okCount -gt 0 -and $okCount -eq $loggedCount) {
            if ($method -eq "OpenSSL") { Write-Ok "$okCount Zeitstempel mit OpenSSL geprüft: Verification: OK (Signatur, Zertifikatskette bis zum Stammzertifikat, Hash der Daten); genTime wie im Protokoll." }
            else { Write-Ok "$okCount Zeitstempel ohne OpenSSL mit .NET geprüft: Signatur, Signer-Zertifikat (Zeitstempel-Zweck, ESS-Bindung), Zertifikatskette bis zum Stammzertifikat (gültig zum Zeitpunkt genTime), Hash der Daten; genTime wie im Protokoll." }
        }
    }

    # ------------------------------------------------ 9. time proof
    Write-Abschnitt "9. Zeitnachweis (Zeitpunkt der Speicherung durch Zeitstempel belegt?)"
    $graceSeconds = $FristTage * 86400
    $reference = $null
    if ($paketInfo -and $paketInfo.created_at_utc) { $reference = ConvertFrom-UtcText ([string]$paketInfo.created_at_utc) }
    if ($null -eq $reference) { $reference = [DateTime]::UtcNow }
    if (-not $method) { Write-Info "Vorbehalt: Signaturen der Zeitstempel nicht geprüft (siehe 8.); genTime ungeprüft aus den Zeitstempeln gelesen." }
    Write-Info "Frist $FristTage Tage; Bezugszeit für noch nicht versiegelte Einträge: Erstellung des Pakets ($(Format-Utc $reference))."
    # 1.1.1: config.json can change the program's grace period without a trace
    # in the log; the program warns in its Prüfbericht, this script keeps 7 days
    # (or -FristTage) and only mentions the setting.
    if ($paketInfo -and $paketInfo.time_proof_grace -and ($paketInfo.time_proof_grace.PSObject.Properties.Name -contains "configured")) {
        $configured = $paketInfo.time_proof_grace.configured
        $isDefault = ($configured -is [int] -or $configured -is [long] -or $configured -is [double] -or $configured -is [decimal]) -and ([double]$configured -eq 7)
        if (-not $isDefault) {
            $shown = if ($null -eq $configured) { "null" } elseif ($configured -is [string]) { '"' + $configured + '"' } else { [string]$configured }
            $byOption = if ($FristTage -eq 7) { "" } else { " (-FristTage)" }
            Write-Hinweis "Im Programm ist die Frist des Zeitnachweises abweichend eingestellt (config.json: timestamps.proof_grace_days = $shown, vom Programm verwendet: $($paketInfo.time_proof_grace.effective) Tage; Standard 7). Dieses Skript prüft mit $FristTage Tagen$byOption."
        }
    }
    # Witnesses: (covered log seq, genTime, label) of every token that is not invalid.
    $witnesses = New-Object System.Collections.Generic.List[object]
    $belegTimes = @{}
    foreach ($id in $belegTime.Keys) { $belegTimes[$id] = New-Object System.Collections.Generic.List[DateTime] }
    foreach ($c in $checks) {
        if ($c.ContainsKey("Unlogged") -or $null -eq $c.Info -or $c.Verified -eq $false) { continue }
        if (($c.Kind -eq "seal" -or $c.Kind -eq "reseal") -and $c.Ref) { $witnesses.Add(@{ Seq = [long]$c.Ref; Time = $c.Info.GenTime; Label = $c.Label }) }
        elseif ($c.Kind -eq "beleg" -and $belegTime.ContainsKey($c.Ref) -and $belegTime[$c.Ref].ManifestOk) {
            $belegTimes[$c.Ref].Add($c.Info.GenTime)
            if ($belegTime[$c.Ref].Head) { $witnesses.Add(@{ Seq = [long]$belegTime[$c.Ref].Head; Time = $c.Info.GenTime; Label = "Zeitstempel $($c.Label)" }) }
        }
    }
    foreach ($id in @($belegTime.Keys | Sort-Object)) {
        $archivedAt = $belegTime[$id].Archived
        if ($null -eq $archivedAt) { continue }
        $times = $belegTimes[$id]
        if ($times.Count -eq 0) {
            if (($reference - $archivedAt).TotalSeconds -gt $graceSeconds) { Write-Warnung "$($id): Archivierungszeit nicht nachgewiesen: kein gültiger Zeitstempel, archiviert am $(Format-Utc $archivedAt)." }
            continue
        }
        $firstTime = ($times | Sort-Object | Select-Object -First 1)
        $delta = ($firstTime - $archivedAt).TotalSeconds
        if ($delta -gt $graceSeconds) {
            Write-Warnung "$($id): Archivierungszeit nicht nachgewiesen: Speicherung erst ab $(Format-Utc $firstTime) belegt ($(Format-Duration $delta) nach der angegebenen Archivierung am $(Format-Utc $archivedAt)). Möglich bei langer Offline-Erfassung - sonst ein Hinweis auf nachträglich erstellte Belege."
        } elseif ($delta -gt 86400) {
            Write-Hinweis "$($id): Zeitstempel erst $(Format-Duration $delta) nach der Archivierung (z.B. offline erfasst); Speicherung nachgewiesen ab $(Format-Utc $firstTime)."
        }
    }
    $timed = @()
    if ($chainOk) { $timed = @($entries | Where-Object { -not $_.Neutral -and $null -ne $_.Ts }) }
    $days = [string]$FristTage
    $summary = "kein Protokoll"
    if ($timed.Count -gt 0) {
        # Earliest witness covering each entry: running minimum from the newest entry backwards.
        $ordered = @($witnesses | Sort-Object -Property @{ Expression = { $_.Seq }; Descending = $true })
        $cover = New-Object object[] $timed.Count
        $best = $null
        $w = 0
        for ($n = $timed.Count - 1; $n -ge 0; $n--) {
            while ($w -lt $ordered.Count -and $ordered[$w].Seq -ge $timed[$n].Seq) {
                if ($null -eq $best -or $ordered[$w].Time -lt $best.Time) { $best = $ordered[$w] }
                $w++
            }
            $cover[$n] = $best
        }
        $states = New-Object string[] $timed.Count
        for ($n = 0; $n -lt $timed.Count; $n++) {
            if ($null -eq $cover[$n]) {
                if (($reference - $timed[$n].Ts).TotalSeconds -gt $graceSeconds) { $states[$n] = "late" } else { $states[$n] = "pending" }
            } elseif (($cover[$n].Time - $timed[$n].Ts).TotalSeconds -gt $graceSeconds) { $states[$n] = "late" } else { $states[$n] = "ok" }
        }
        $stretches = New-Object System.Collections.Generic.List[object]
        for ($n = 0; $n -lt $timed.Count; $n++) {
            if ($states[$n] -ne "late") { continue }
            if ($stretches.Count -gt 0 -and $stretches[$stretches.Count - 1][1] -eq $n - 1) { $stretches[$stretches.Count - 1][1] = $n }
            else { $stretches.Add(@($n, $n)) }
        }
        $shown = 0
        foreach ($range in $stretches) {
            if ($shown -ge 10) { break }
            $shown++
            $e1 = $timed[$range[0]]; $e2 = $timed[$range[1]]
            $span = if ($range[0] -eq $range[1]) { "seq $($e1.Seq)" } else { "seq $($e1.Seq)-$($e2.Seq)" }
            $claimed = if ($range[0] -eq $range[1]) { Format-Utc $e1.Ts } else { "$(Format-Utc $e1.Ts) bis $(Format-Utc $e2.Ts)" }
            $witness = $cover[$range[0]]
            if ($null -eq $witness) { $proof = "durch keinen Zeitstempel im Paket nachgewiesen" }
            else { $proof = "zeitlich erst ab $(Format-Utc $witness.Time) nachgewiesen ($($witness.Label); $(Format-Duration ($witness.Time - $e1.Ts).TotalSeconds) nach dem ersten Eintrag)" }
            $ids = @($timed[$range[0]..$range[1]] | Where-Object { $_.Id } | ForEach-Object { $_.Id })
            $belegeText = ""
            if ($ids.Count -gt 0) {
                $belegeText = " Betroffene Belege: " + (($ids | Select-Object -First 10) -join ", ")
                if ($ids.Count -gt 10) { $belegeText += " ..." }
                $belegeText += "."
            }
            Write-Warnung "Zeitnachweis: Protokolleinträge $span (Zeit laut PC-Uhr $claimed) sind $proof.$belegeText Möglich nach langer Offline-Erfassung - sonst ein Hinweis, dass diese Einträge nachträglich (z.B. mit zurückgestellter PC-Uhr) erstellt wurden."
        }
        if ($stretches.Count -gt 10) { Write-Warnung "Zeitnachweis: ... und $($stretches.Count - 10) weitere Abschnitte ohne rechtzeitigen Zeitnachweis." }
        $young = @(for ($n = 0; $n -lt $timed.Count; $n++) { if ($states[$n] -eq "pending") { $timed[$n].Ts } })
        $tail = ""
        if ($young.Count -gt 0) { $tail = "; die neuesten $($young.Count) Einträge (seit $(Format-Utc $young[0])) sind noch durch kein Siegel bestätigt (jünger als $days Tage)" }
        if ($stretches.Count -eq 0) {
            $summary = "Protokoll lückenlos zeitlich nachgewiesen seit Beginn ($(Format-Utc $timed[0].Ts)): jeder Eintrag innert $days Tagen durch einen Zeitstempel bestätigt$tail."
            Write-Ok "Zeitnachweis: $summary"
        } else {
            $after = $stretches[$stretches.Count - 1][1] + 1
            if ($after -lt $timed.Count) {
                $summary = "Protokoll lückenlos zeitlich nachgewiesen erst seit $(Format-Utc $timed[$after].Ts) - davor $($stretches.Count) Abschnitt(e) ohne Zeitstempel innert $days Tagen (siehe WARNUNG Zeitnachweis)$tail."
            } else {
                $summary = "Protokoll zeitlich NICHT lückenlos nachgewiesen: die neuesten Einträge (seit $(Format-Utc $timed[$stretches[$stretches.Count - 1][0]].Ts)) sind nicht innert $days Tagen durch einen Zeitstempel bestätigt."
            }
            Write-Info "=> $summary"
        }
    }

    # ---------------------------------------------------------- summary
    Write-Line ""
    Write-Line "ZEITNACHWEIS: $summary"
    $totals = "$okBelege Beleg(e), Protokoll mit $count Einträgen, $($seals.Count) Siegel, $($reseals.Count) Re-Siegel geprüft"
    if ($script:Errors.Count -gt 0) {
        Write-Line "ERGEBNIS: NICHT BESTANDEN - $($script:Errors.Count) Fehler:"
        foreach ($e in $script:Errors) { Write-Line "  - $e" }
        $exitCode = 1
    } elseif ($script:Unchecked.Count -gt 0) {
        Write-Line "ERGEBNIS: NICHT VOLLSTÄNDIG GEPRÜFT – Signaturen der Zeitstempel nicht geprüft (keine Fehler gefunden; $totals; $($script:Warnings.Count) Warnung(en), $($script:Notes.Count) Hinweis(e))."
        foreach ($wtext in $script:Warnings) { Write-Line "  - WARNUNG: $wtext" }
        $exitCode = 2
    } elseif ($script:Warnings.Count -gt 0) {
        Write-Line "ERGEBNIS: BESTANDEN MIT WARNUNGEN - keine Fehler, aber $($script:Warnings.Count) Warnung(en) ($totals; $($script:Notes.Count) Hinweis(e)):"
        foreach ($wtext in $script:Warnings) { Write-Line "  - WARNUNG: $wtext" }
        $exitCode = 4  # 1.1.1: distinguishable from a clean pass
    } else {
        Write-Line "ERGEBNIS: BESTANDEN - $totals; 0 Warnung(en), $($script:Notes.Count) Hinweis(e) (Zeitstempel geprüft mit $method)."
        $exitCode = 0
    }
} catch {
    Write-Line ("FEHLER   Unerwarteter Fehler im Prüfskript: " + $_.Exception.Message)
    Write-Line "ERGEBNIS: NICHT BESTANDEN - die Prüfung konnte nicht abgeschlossen werden."
    $exitCode = 3
}
exit $exitCode
