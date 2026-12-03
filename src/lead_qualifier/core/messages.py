"""Conversational reply message catalog separating copy from business logic."""

DISQUALIFIED_REPLY = (
    "Agradecemos o seu contato com a nossa equipe! No momento, nosso atendimento é focado "
    "em clientes corporativos."
)

QUALIFIED_REPLY = (
    "Excelente! Seu perfil se encaixa perfeitamente nas soluções da nossa plataforma. "
    "Um executivo de contas entrará em contato!"
)

NOT_QUALIFIED_REPLY = "Muito obrigado pelas informações! Seu cadastro foi recebido com sucesso pela nossa equipe comercial."

ASK_ROLE_REPLY = "Olá! Para direcionarmos a melhor solução da plataforma, qual o seu cargo ou atuação na empresa?"

ASK_REVENUE_REPLY = (
    "Entendido! E qual a média de faturamento anual ou mensal da sua empresa atualmente?"
)

ASK_COMPANY_SIZE_REPLY = (
    "Entendido! E quantas pessoas trabalham na sua empresa hoje? "
    "Pode ser uma faixa: até 10, de 11 a 50, de 51 a 200 ou mais de 200."
)

ASK_SERVICE_INTEREST_REPLY = (
    "Que bom ter você aqui! Para começar: o que você procura hoje? "
    "Gestão de anúncios, redes sociais, SEO, site ou identidade visual?"
)

ASK_MONTHLY_AD_SPEND_REPLY = (
    "Entendi! E quanto vocês investem por mês em anúncios hoje? "
    "Pode ser aproximado, e tudo bem se ainda não investem."
)

ASK_START_TIMEFRAME_REPLY = (
    "Perfeito. E para quando vocês pensam em começar: ainda este mês, "
    "nos próximos três meses ou ainda estão pesquisando?"
)

ASK_SEGMENT_REPLY = "Para eu entender melhor o seu mercado: qual é o ramo da empresa?"

# Tier replies (ADR 0009): each quadrant leads to a different next step
TIER_A_REPLY = (
    "Excelente! Seu perfil tem tudo a ver com o nosso trabalho. "
    "Um especialista vai falar com você ainda hoje."
)

TIER_B_REPLY = (
    "Obrigado pelas informações! Vou te enviar alguns cases do seu segmento. "
    "Quando fizer sentido começar, é só chamar por aqui."
)

TIER_C_REPLY = (
    "Obrigado! Temos um plano mais enxuto, pensado para começar rápido. "
    "Um especialista vai te apresentar as opções."
)

TIER_D_REPLY = (
    "Muito obrigado pelo contato! No momento nosso trabalho não é o mais indicado para o "
    "seu caso, mas deixamos as portas abertas."
)

CONVERSATION_FINISHED_REPLY = (
    "Seu atendimento já foi finalizado anteriormente por nossa equipe. "
    "Caso precise de novas informações ou deseje reiniciar o contato, "
    "por favor utilize nossos canais oficiais de suporte."
)
