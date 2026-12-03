#!/usr/bin/env bash
# B2B Lead Qualifier - End-to-End Demonstration Script (Bash)
# Simulates four leads of a marketing agency against the demo rule set version 3 (ADR 0009):
#   A. E-commerce owner, R$ 15k/month in ads, starting this month (Black Friday) -> tier A
#   B. Dental clinic director, R$ 30k/month, only researching                    -> tier B
#   C. Referred manager, R$ 2k/month, wants to start now; the assistant asks the
#      segment because it could still move the lead to tier A                     -> tier C
#   X. Personal request (birthday artwork)                                        -> knockout

set -euo pipefail

API_BASE_URL="${1:-http://127.0.0.1:8000}"
API_KEY="${2:-${API_KEY:-b2b_live_demo_acme_111111111111111111111111}}"

echo "================================================================================"
echo " B2B Lead Qualifier - End-to-End Demonstration (marketing agency, 4 leads)"
echo " Target API: $API_BASE_URL"
echo "================================================================================"
echo ""

# Helper to format JSON payload if python or jq is available
format_json() {
    if command -v python3 >/dev/null 2>&1; then
        python3 -m json.tool 2>/dev/null || cat
    elif command -v jq >/dev/null 2>&1; then
        jq . 2>/dev/null || cat
    else
        cat
    fi
}

# Sends one lead message and prints the assistant reply and the new state
send_turn() {
    local phone="$1"
    local text="$2"
    local message_id="demo_$(date +%s%N)_$RANDOM"
    local payload
    payload=$(python3 -c 'import json, sys; print(json.dumps({"message_id": sys.argv[1], "phone_number": sys.argv[2], "user_message": sys.argv[3]}))' "$message_id" "$phone" "$text")
    local response
    response=$(curl -s -X POST "$API_BASE_URL/v1/conversations/turns" \
        -H "Authorization: Bearer $API_KEY" \
        -H "Content-Type: application/json" \
        -d "$payload")
    echo "   Lead:       $text"
    echo "$response" | python3 -c 'import json, sys; r = json.load(sys.stdin); print("   Assistant:  " + r["reply_message"]); print("   State:      " + r["current_state"])'
}

echo "[1/6] Checking API Health..."
if ! curl -s -f "$API_BASE_URL/health" > /dev/null; then
    echo "   ERROR: API is unreachable at $API_BASE_URL. Make sure the server is running."
    exit 1
fi
curl -s "$API_BASE_URL/health" | format_json
echo ""

echo "[2/6] Lead A (+5511999991111) - expected tier A: call today"
send_turn "+5511999991111" "Oi! Sou dona de um e-commerce de cosméticos e quero gestão de anúncios."
send_turn "+5511999991111" "Investimos uns 15 mil por mês em anúncios."
send_turn "+5511999991111" "Queremos começar este mês, por causa da Black Friday."
echo ""

echo "[3/6] Lead B (+5511999992222) - expected tier B: nurture"
send_turn "+5511999992222" "Sou diretora de uma clínica odontológica, procuro alguém para as redes sociais."
send_turn "+5511999992222" "Hoje investimos R\$ 30.000 por mês em mídia."
send_turn "+5511999992222" "Estamos só pesquisando por enquanto."
echo ""

echo "[4/6] Lead C (+5511999993333) - expected tier C: smaller package"
send_turn "+5511999993333" "Sou gerente, preciso de tráfego pago. Fui indicado por um cliente de vocês."
send_turn "+5511999993333" "A gente investe uns 2 mil por mês em anúncios."
send_turn "+5511999993333" "Queremos começar agora."
send_turn "+5511999993333" "Temos uma pizzaria."
echo ""

echo "[5/6] Lead X (+5511999994444) - expected knockout"
send_turn "+5511999994444" "Queria uma arte para o aniversário da minha filha."
echo ""

echo "[6/6] Scored leads from GET /v1/leads..."
curl -s "$API_BASE_URL/v1/leads" -H "Authorization: Bearer $API_KEY" | python3 -c '
import json, sys
for lead in json.load(sys.stdin)["leads"]:
    tier = lead.get("tier") or "-"
    print("   {}  tier {}  fit {}  intent {}  confidence {}".format(
        lead["phone_number"], tier, lead.get("fit_score"), lead.get("intent_score"), lead.get("confidence")))
    for reason in lead["reasons"]:
        label = "KNOCKOUT" if reason["rule_type"] == "knockout" else "+{} {}".format(reason["points"], reason.get("dimension") or "")
        print("      [{}] {} = {}".format(label, reason["field"], reason["value"]))
'
echo ""

echo "================================================================================"
echo " Demonstration complete. View in dashboard: $API_BASE_URL/dashboard"
echo "================================================================================"
