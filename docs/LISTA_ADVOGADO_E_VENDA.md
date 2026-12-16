# Lista para orientar a venda: advogado, LGPD e cobrança

Guardado em 16/12/2026. Orientação geral, não é parecer jurídico.

## 1. O que pedir ao advogado (direito digital / contratos de software e LGPD)
Pedir preço fechado para o pacote. Levar `docs/RASCUNHO_CONTRATO_E_LGPD_TECNICO.md`.
1. Contrato de licença de uso / prestação de serviço (SaaS): preço, vigência de 365 dias, renovação,
   aviso de 7 dias antes, carência de 7 dias, bloqueio após a carência, troca de computador, fim do contrato.
2. Termos de uso do sistema.
3. Política de privacidade (quais dados são tratados e por quê).
4. Cláusulas de proteção de dados (LGPD) como anexo: cliente = controlador, você = operador.
5. Suporte e disponibilidade (SLA) e limite de responsabilidade (inclui queda de provedores de nuvem).

Perguntas para levar (os [CONFIRMAR] do rascunho):
- Quanto tempo a cópia na nuvem fica guardada após o fim do contrato, e quando é excluída?
- Qual o procedimento e o prazo para excluir dados do cliente quando ele pedir?
- Preciso de encarregado (DPO)? Sou agente de pequeno porte (dispensa da ANPD)?
- Como tratar a possibilidade de o cliente (escola) cadastrar dados de alunos menores de idade? E, para clientes empresa,
  qual a base legal para registrar quais colaboradores usam cada equipamento?
- Prazo e canal para comunicar incidente de segurança ao cliente.
- Posso usar uso offline prolongado intencional como descumprimento contratual?
- Troca de computador: prazo e custo.
- Como cobrar e emitir nota (enquadramento e imposto de software).
- Vale registrar o software no INPI?

## 2. O que falar na hora de vender (só o que é verdade hoje)
- Dados ficam no computador do cliente; funciona sem internet.
- Cópia de segurança na nuvem, separada por escola.
- Internet cair não trava; licença por contrato com aviso 7 dias antes e carência de 7 dias depois.
- Se não renovar, leva os dados em planilha.
- Dados são do cliente; seguimos a LGPD e o contrato descreve o tratamento.
NÃO prometer "100% seguro", "nunca cai" ou "backup garantido" antes de assinar o plano Pro do Supabase.

## 3. Antes de vender (negócio)
- CNPJ (MEI ou empresa) e nota fiscal: falar com o contador.
- Trocar `AppPublisher=Seu Nome ou Sua Empresa` no `meu_instalador.iss` pelo nome real.
- Assinar o plano Pro do Supabase ANTES do primeiro cliente colocar dados reais.
- Comprar certificado de assinatura de código do `.exe` (eu configuro o uso depois).
- Fazer o ensaio de atualização (`docs/ROTEIRO_ENSAIO_ATUALIZACAO.md`).
- Testes físicos no PDV: Saída Rápida com Arduino fechado; impressão 80 mm.

## 4. Cobrança (decisão em fases)
Ver conversa de 16/12/2026: 1) venda manual para os primeiros clientes; 2) automatizar renovação por
gateway de pagamento via webhook (já existe a função `webhook-pagamento`); 3) checkout/site só depois.
