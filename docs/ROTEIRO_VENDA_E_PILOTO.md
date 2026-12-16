# Roteiro de venda e de piloto (Acervo TI)

Guardado em 16/12/2026. Sugestão de condução, a ajustar com a prática. Preços e prazos são decisão sua.

## 1. Quem procurar primeiro
O sistema serve a qualquer organização que empresta equipamentos compartilhados. Dois públicos:
- **Escolas e colégios** (notebooks, tablets, projetores): quem decide é diretor, coordenador ou TI;
  quem usa é TI, biblioteca/laboratório, almoxarifado e professores no totem.
- **Empresas** (coletores de dados, leitores de código de barras, tablets e celulares de campo, rádios,
  notebooks, ferramentas, EPIs): quem decide é gerente de operações, logística, TI ou patrimônio; quem usa
  é a TI, o almoxarifado e os supervisores/operadores que retiram e devolvem.
Comece por quem você já conhece (o primeiro cliente é por relacionamento) e por UM público, para
aprender a linguagem dele antes de abrir o segundo.
- Dor típica na escola: "não sei onde estão os notebooks/tablets", "reserva em papel ou planilha".
- Dor típica na empresa: "coletor some entre turnos", "ninguém sabe quem estava com o equipamento",
  "falta de coletor no começo do turno", "equipamento quebrado sem registro", "controle de estoque".
- Dor comum: "sumiu equipamento", "chamado de defeito se perde no WhatsApp".

## 2. Conversa inicial (10 min): descobrir antes de mostrar
Perguntas:
1. Quantos equipamentos (notebooks, tablets, coletores, projetores...) a organização controla hoje? Como (papel, Excel)?
2. Quem pega e devolve? Já perderam ou quebraram algo sem saber quem estava com ele?
3. Como as pessoas reservam (professores, operadores, supervisores)? E como avisam defeito?
4. Controlam estoque de material (cabos, toners, peças)?
5. A internet do local é estável? Os computadores onde ficariam são Windows? Há mais de um turno ou unidade?
6. Quem decide a compra e qual o orçamento? Em que época do ano compram?
Anote as respostas: elas definem o que mostrar na demonstração.

## 3. Demonstração (20 min) na ordem da dor do cliente
1. **Inventário:** equipamentos com etiqueta QR, status (disponível, em uso, manutenção), importação por Excel.
2. **Totem (Saída Rápida / Devolução / Reserva):** o usuário (professor, operador ou supervisor) pega e devolve sozinho; fica registrado
   quem, quando e qual equipamento. Mostrar a devolução em lote.
3. **Chamados:** professor registra o defeito no totem; a TI vê, prioriza e acompanha.
4. **Almoxarifado:** entrada e saída de material, busca de produto.
5. **Painel:** quantos disponíveis, em uso, em atraso, em manutenção.
6. **Segurança e continuidade:** funciona sem internet; cópia de segurança; exporta os dados em planilha.
Dica: demonstre com dados de exemplo, nunca com dados reais de outro cliente. Para empresa, monte o exemplo com
coletores/tablets e "Setor / Destino" (turno, linha, loja) em vez de turma.

## 4. Respostas para as dúvidas mais comuns (só o que é verdade)
- "E se a internet cair?" → O sistema continua funcionando; os dados ficam no computador.
- "Onde ficam os dados?" → No computador da escola, com cópia de segurança na nuvem separada por escola.
- "E se eu parar de pagar?" → Há aviso antes do vencimento e carência de 7 dias; depois o uso é bloqueado,
  mas você leva seus dados em planilha.
- "É seguro?" → Acesso por login, limite de tentativas, dados isolados por escola. Não prometer "100%".
- "Quem dá suporte?" → Definir antes: canal, horário e prazo (vão no contrato).
- "Preciso comprar hardware?" → O totem funciona num computador com tela (de preferência touch); o
  acionamento de fechadura/leitor é opcional e tratado à parte. [definir pacote]

## 5. Piloto (30 a 60 dias) com uma escola amiga
Objetivo: provar valor, achar problemas reais, conseguir depoimento e um preço validado.

Antes de começar:
- [ ] Termo simples do piloto (duração, o que é testado, dados tratados, o que acontece no fim, se é
      gratuito ou com desconto). Peça ao advogado um modelo curto.
- [ ] Assinar o plano Pro do Supabase se o piloto usar dados reais (sem ele não há backup na nuvem).
- [ ] Ensaio de atualização feito (docs/ROTEIRO_ENSAIO_ATUALIZACAO.md) e instalador testado em PC limpo.
- [ ] Combinar quem é o responsável da escola e um canal direto de suporte.

Durante:
- Semana 1: instalar, cadastrar equipamentos (importação por Excel), criar usuários, treinar a TI (1 h).
- Semana 2: ligar o totem; treinar os professores (15 min, com cartaz de uso).
- Semanas 3 a 4: acompanhar semanalmente (15 min): o que travou, o que falta, o que elogiaram.
- Registrar tudo que a escola pedir; separar "bug" de "ideia".

Como medir o sucesso (combinar no início):
- % de saídas/devoluções registradas pelo sistema.
- Quantos chamados foram abertos pelo totem.
- Tempo para achar um equipamento.
- Nota de satisfação da TI e de 3 professores.
- Houve perda/atraso que o sistema evitou?

Fim do piloto: reunião de 30 min, apresentar números, pedir (1) fechar contrato, (2) depoimento,
(3) indicação de outra escola.

## 6. Fechamento
- Proposta de 1 página: o que inclui, preço, vigência (365 dias), renovação, suporte, forma de pagamento.
- Contrato do advogado + cláusulas de LGPD assinados antes de usar dados reais.
- Cobrança: no início, boleto/Pix/link do gateway enviado por você; depois, renovação automática.
- Pós-venda: ligação ou mensagem 30 dias depois; lembrete de renovação 60 dias antes do fim.

## 7. Como pensar o preço (decisão sua; eu ajudo com contas)
Modelos comuns:
- Por escola (valor fixo anual): simples de vender; bom para começar.
- Por quantidade de equipamentos (faixas): justo, escala com o cliente.
- Por módulo (Ativos, Totem, Chamados, Almoxarifado): permite entrada barata e upgrade.
Para decidir, levantar: seu custo fixo mensal (Supabase Pro, domínio, e-mail, certificado), tempo de
suporte por cliente, quanto a escola gasta/perde hoje com equipamentos, e quanto concorrentes cobram.
Regra prática: o preço anual deve ser claramente menor que o custo de um equipamento perdido por ano.

## 8. Erros a evitar
- Prometer recursos que ainda não existem (venda só o que está pronto).
- Instalar em cliente sem contrato, sem backup ou sem ensaio de atualização.
- Deixar o cliente sem canal de suporte definido.
- Vender para muitos antes de validar com 1 ou 2 pilotos.
