<#
Lance toute la chaîne de démonstration de la partie C, sans matériel :

    mini broker MQTT -> simulateur -> API factice (imite le backend B) -> dashboard
                                   -> écoute qui vérifie le contrat

Chaque programme s'ouvre dans sa fenêtre ; Entrée dans cette fenêtre-ci arrête tout.

    powershell -ExecutionPolicy Bypass -File lancer_demo.ps1
    powershell -ExecutionPolicy Bypass -File lancer_demo.ps1 -Scenario journee -Vitesse 120
    powershell -ExecutionPolicy Bypass -File lancer_demo.ps1 -Broker test.mosquitto.org
    powershell -ExecutionPolicy Bypass -File lancer_demo.ps1 -Fenetres Minimized   (pour filmer)
#>
param(
    [string]$Scenario = "demo",
    [double]$Vitesse = 4,
    [string]$Broker = "localhost",
    [int]$PortMqtt = 1883,
    [int]$PortHttp = 8000,
    [ValidateSet("Normal", "Minimized", "Hidden")][string]$Fenetres = "Normal",
    [switch]$SansEcoute,
    [switch]$SansNavigateur
)

$ErrorActionPreference = "Stop"
$racine = $PSScriptRoot
$python = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
$lances = @()

function Test-PortOuvert([int]$port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect("127.0.0.1", $port); return $true } catch { return $false } finally { $client.Close() }
}

function Wait-Port([int]$port, [int]$secondes = 10) {
    $limite = (Get-Date).AddSeconds($secondes)
    while ((Get-Date) -lt $limite) {
        if (Test-PortOuvert $port) { return $true }
        Start-Sleep -Milliseconds 250
    }
    return $false
}

function Start-Programme([string]$nom, [string]$arguments) {
    $processus = Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $racine `
        -WindowStyle $Fenetres -PassThru
    Write-Host "  + $nom" -ForegroundColor Green
    return $processus
}

Write-Host "Salle d'étude intelligente : démonstration de la partie C" -ForegroundColor Cyan
try {
    # 1. Broker MQTT (seulement en local, et seulement si aucun broker n'écoute déjà)
    if ($Broker -in @("localhost", "127.0.0.1")) {
        if (Test-PortOuvert $PortMqtt) {
            Write-Host "  = broker déjà présent sur le port $PortMqtt (Mosquitto ?) : il est utilisé tel quel"
        } else {
            $lances += Start-Programme "mini broker MQTT (port $PortMqtt)" "outils/mini_broker.py --port $PortMqtt"
            if (-not (Wait-Port $PortMqtt)) { throw "Le mini broker ne répond pas sur le port $PortMqtt." }
        }
    }

    # 2. API factice qui écoute le broker et publie l'état (rôle du backend B)
    if (Test-PortOuvert $PortHttp) {
        Write-Host "  = le port $PortHttp est déjà utilisé (backend B ?) : l'API factice n'est pas lancée" -ForegroundColor Yellow
    } else {
        $lances += Start-Programme "API factice (http://localhost:$PortHttp)" `
            "outils/api_factice.py --source mqtt --broker $Broker --port $PortMqtt --port-http $PortHttp --publier-etat"
        if (-not (Wait-Port $PortHttp)) { throw "L'API factice ne répond pas sur le port $PortHttp." }
    }

    # 3. Écoute : vérifie chaque message du broker et compare l'état publié à l'état attendu
    if (-not $SansEcoute) {
        $lances += Start-Programme "écoute du contrat" "outils/ecouter.py --broker $Broker --port $PortMqtt"
    }

    # 4. Dashboard, servi par l'API factice
    if (-not $SansNavigateur) {
        Start-Process "http://localhost:$PortHttp/dashboard/?mode=api&api=http://localhost:$PortHttp"
        Write-Host "  + dashboard : http://localhost:$PortHttp/dashboard/" -ForegroundColor Green
        Start-Sleep -Seconds 3
    }

    # 5. Simulateur : joue le scénario
    $lances += Start-Programme "simulateur (scénario $Scenario, vitesse x$Vitesse)" `
        "simulateur/simulateur.py --scenario $Scenario --vitesse $Vitesse --broker $Broker --port $PortMqtt"

    Write-Host ""
    Read-Host "Appuyez sur Entrée pour tout arrêter" | Out-Null
} finally {
    foreach ($p in $lances) {
        if ($p -and -not $p.HasExited) { & taskkill.exe /PID $p.Id /T /F 2>$null | Out-Null }
    }
    Write-Host "Tout est arrêté."
}
