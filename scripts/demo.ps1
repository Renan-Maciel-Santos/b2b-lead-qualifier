# B2B Lead Qualifier - End-to-End Demonstration Script (PowerShell)
# Simulates four leads of a marketing agency against the demo rule set version 3 (ADR 0009):
#   A. E-commerce owner, R$ 15k/month in ads, starting this month (Black Friday) -> tier A
#   B. Dental clinic director, R$ 30k/month, only researching                    -> tier B
#   C. Referred manager, R$ 2k/month, wants to start now; the assistant asks the
#      segment because it could still move the lead to tier A                     -> tier C
#   X. Personal request (birthday artwork)                                        -> knockout
# Messages are written without accents so Windows PowerShell 5.1 sends them unchanged.

param(
    [string]$ApiBaseUrl = "http://127.0.0.1:8000",
    [string]$ApiKey = $(if ($env:API_KEY) { $env:API_KEY } else { "b2b_live_demo_acme_111111111111111111111111" })
)

$ErrorActionPreference = "Stop"

Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host " B2B Lead Qualifier - End-to-End Demonstration (marketing agency, 4 leads)" -ForegroundColor Cyan
Write-Host " Target API: $ApiBaseUrl" -ForegroundColor Cyan
Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host ""

Write-Host "[1/6] Checking API Health..." -ForegroundColor Yellow
try {
    $health = Invoke-RestMethod -Uri "$ApiBaseUrl/health" -Method Get
    Write-Host "   Status:   $($health.status)" -ForegroundColor Green
    Write-Host "   Database: $($health.database)" -ForegroundColor Green
} catch {
    Write-Host "   ERROR: API is unreachable at $ApiBaseUrl. Make sure the server is running." -ForegroundColor Red
    exit 1
}
Write-Host ""

$headers = @{
    "Authorization" = "Bearer $ApiKey"
    "Content-Type"  = "application/json"
}

function Send-Turn([string]$Phone, [string]$Text) {
    $body = @{
        message_id   = "demo_" + [guid]::NewGuid().ToString("N").Substring(0, 12)
        phone_number = $Phone
        user_message = $Text
    } | ConvertTo-Json
    $res = Invoke-RestMethod -Uri "$ApiBaseUrl/v1/conversations/turns" -Method Post -Headers $headers -Body $body
    Write-Host "   Lead:       $Text" -ForegroundColor White
    Write-Host "   Assistant:  $($res.reply_message)" -ForegroundColor Gray
    Write-Host "   State:      $($res.current_state)" -ForegroundColor Gray
}

Write-Host "[2/6] Lead A (+5511999991111) - expected tier A: call today" -ForegroundColor Yellow
Send-Turn "+5511999991111" "Oi! Sou dona de um e-commerce de cosmeticos e quero gestao de anuncios."
Send-Turn "+5511999991111" "Investimos uns 15 mil por mes em anuncios."
Send-Turn "+5511999991111" "Queremos comecar este mes, por causa da Black Friday."
Write-Host ""

Write-Host "[3/6] Lead B (+5511999992222) - expected tier B: nurture" -ForegroundColor Yellow
Send-Turn "+5511999992222" "Sou diretora de uma clinica odontologica, procuro alguem para as redes sociais."
Send-Turn "+5511999992222" "Hoje investimos R$ 30.000 por mes em midia."
Send-Turn "+5511999992222" "Estamos so pesquisando por enquanto."
Write-Host ""

Write-Host "[4/6] Lead C (+5511999993333) - expected tier C: smaller package" -ForegroundColor Yellow
Send-Turn "+5511999993333" "Sou gerente, preciso de trafego pago. Fui indicado por um cliente de voces."
Send-Turn "+5511999993333" "A gente investe uns 2 mil por mes em anuncios."
Send-Turn "+5511999993333" "Queremos comecar agora."
Send-Turn "+5511999993333" "Temos uma pizzaria."
Write-Host ""

Write-Host "[5/6] Lead X (+5511999994444) - expected knockout" -ForegroundColor Yellow
Send-Turn "+5511999994444" "Queria uma arte para o aniversario da minha filha."
Write-Host ""

Write-Host "[6/6] Scored leads from GET /v1/leads..." -ForegroundColor Yellow
$leadsRes = Invoke-RestMethod -Uri "$ApiBaseUrl/v1/leads" -Method Get -Headers $headers
foreach ($lead in $leadsRes.leads) {
    $tier = if ($lead.tier) { $lead.tier } else { "-" }
    Write-Host "   $($lead.phone_number)  tier $tier  fit $($lead.fit_score)  intent $($lead.intent_score)  confidence $($lead.confidence)" -ForegroundColor White
    foreach ($r in $lead.reasons) {
        if ($r.rule_type -eq "knockout") {
            Write-Host "      [KNOCKOUT] $($r.field) = $($r.value)" -ForegroundColor Red
        } else {
            Write-Host "      [+$($r.points) $($r.dimension)] $($r.field) = $($r.value)" -ForegroundColor Gray
        }
    }
}

Write-Host ""
Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host " Demonstration complete. View in dashboard: $ApiBaseUrl/dashboard" -ForegroundColor Cyan
Write-Host "================================================================================" -ForegroundColor Cyan
