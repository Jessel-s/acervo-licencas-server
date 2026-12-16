# Pesquisa de preço e plano de precificação (Acervo TI)

Pesquisa feita em 16/12/2026. Preços de concorrentes vêm de páginas públicas e comparadores; muitos são
de blogs terceiros, divergem entre si e podem estar desatualizados. Use como ORDEM DE GRANDEZA, não como
tabela oficial. Valores em R$ marcados "(estimativa)" são meus, para você corrigir.

## 1. O que o mercado cobra (referências)

### Brasil
| Produto | Preço encontrado | Observação |
|---|---|---|
| Meu Ativo (.BAT Tecnologia) | Start R$ 99/mês (até 100 ativos, 1 filial), Basic R$ 199 (até 500, 2 filiais), Pro R$ 620 (até 5.000, 10 filiais) | Página com ~3 anos; não consegui reconfirmar. Cobra por quantidade de ativos e filiais. |
| Pat Pro (Adassoft) | R$ 15/mês (a página tem valores inconsistentes) | Controle patrimonial simples, "licença vitalícia". É o piso do mercado. |
| Gestão terceirizada de TI | R$ 800 a R$ 2.500/mês (mais de 50 equipamentos) | É serviço de pessoas, não software. Mostra quanto a dor vale. |

### Exterior (em dólar; referência de "preço de prateleira")
| Produto | Preço | Observação |
|---|---|---|
| Snipe-IT hospedado | US$ 39,99/mês (usuários e ativos ilimitados) | Também existe grátis para instalar por conta própria. |
| EZOfficeInventory | ~US$ 40 a 65/mês (por faixa de itens) | Fontes divergem. |
| Reftab | grátis até 50 ativos; ~US$ 31 a 125/mês | Fontes divergem. |
| Sortly | US$ 49/mês | Citado em lista para escolas. |
| Hector Asset Manager | US$ 39/mês | Voltado a dispositivos escolares. |
| K12 Asset Pro | a partir de ~US$ 25/usuário/mês | Foco em escolas. |
| Asset Panda | sob orçamento (US$ 3.000 a 7.500/ano citados) | Por usuário. |
| ITAM comercial (1.000 ativos) | ~US$ 3.490/ano a ~US$ 5.240/ano | Plataforma completa. |
| Helpdesk (Zammad, só chamados) | € 5 a 24 por agente/mês | Seu sistema inclui chamados. |

### O que isso diz
- Software de controle de ativos simples: de ~R$ 15 a ~R$ 200/mês. Completo: R$ 200 a R$ 600+/mês.
- Seu produto junta quatro coisas que normalmente são vendidas separadas: **ativos + totem de
  autoatendimento + chamados + almoxarifado**, funcionando **offline** e com dados no computador do
  cliente. Na pesquisa, não encontrei concorrente brasileiro que una o totem de retirada/devolução com
  o resto (não é garantia de que não exista).
- A concorrência grátis (Snipe-IT, GLPI) custa horas de implantação; é o seu argumento: "pronto, em português,
  com suporte, sem montar servidor".

## 2. Seus custos (estimativas para você corrigir)
| Item | Custo | Fonte |
|---|---|---|
| Supabase Pro (1 projeto atende todos os clientes) | ~R$ 250/mês (valor informado por você; tabela do provedor: US$ 25 + impostos/câmbio) | Seu cálculo; página do Supabase |
| Certificado de assinatura do `.exe` | ~US$ 129 a ~400/ano (≈ R$ 55 a 180/mês) | SSL.com e relato de usuário; exige token/hardware |
| Domínio, e-mail, Cloudflare | ~R$ 20/mês (estimativa; confirmar) | |
| Contador (empresa no Simples) | ~R$ 150 a 400/mês (estimativa) | Não pesquisado |
| Gateway (Asaas, taxa padrão) | ~R$ 1,99 por Pix/boleto; cartão ~2,99% + R$ 0,49 | Páginas do Asaas; taxas variam por contrato |
| Impostos | MEI não vende software (só CNAE permitido); segue Simples como ME. Software costuma cair no Anexo V (~15,5%), podendo cair para o Anexo III (~6%) se a folha/pró-labore for ≥ 28% do faturamento (Fator R) | Resumo de guias contábeis; o contador calcula |
| Seu tempo de suporte | o maior custo | veja abaixo |

**Custo fixo mensal aproximado: R$ 520 a R$ 850** (com Supabase a R$ 250) (sem contar o seu tempo). O custo por cliente adicional
é muito baixo (a infraestrutura é compartilhada); o que cresce com cada cliente é **suporte**.

## 3. A pergunta do "valor mínimo"
Três pisos diferentes:
1. **Piso de custo:** preço que cobre infraestrutura, imposto e taxa do gateway de um cliente (muito baixo,
   na casa de R$ 30 a 50/mês). Não serve de preço.
2. **Piso de suporte (o que importa):** se você gasta 1 a 2 horas por cliente por mês entre dúvidas,
   chamados e renovação, um cliente de R$ 99/mês rende ~R$ 50 a 100 por hora depois de imposto. Abaixo
   de **R$ 99/mês por cliente**, não compensa o suporte. Esse é o valor mínimo que eu defenderia.
3. **Piso de percepção:** abaixo de ~R$ 100/mês o cliente empresa/escola desconfia ("é amador").

Conclusão: **piso R$ 99/mês (R$ 990/ano)**. O preço de venda deve ficar bem acima.

## 4. Proposta de preços (ponto de partida, para validar)
Cobrar **anual** (mais caixa, menos cancelamento, menos taxa de gateway), com opção mensal 15% mais cara.

| Plano | Para quem | Inclui | Preço |
|---|---|---|---|
| **Essencial** | pequeno (até ~100 equipamentos) | 1 computador/totem, ativos, movimentação, chamados | R$ 149/mês (R$ 1.490/ano) |
| **Profissional** | médio (até ~500 equipamentos) | até 3 computadores, + almoxarifado, + agendamento/reservas | R$ 299/mês (R$ 2.990/ano) |
| **Empresarial** | multi-unidade ou integrações | sob consulta (a partir de ~R$ 599/mês) | proposta |

Mais, cobrados à parte:
- **Implantação e treinamento:** R$ 500 a R$ 1.500 (por setup; protege seu tempo e filtra cliente sem interesse).
- **Hardware do totem** (tela, Arduino, fechadura): venda ao custo + margem, nunca embutido na mensalidade.
- **Computador extra / unidade extra:** R$ 49 a R$ 79/mês.

Por que esses números: ficam no meio da faixa brasileira (R$ 99 a R$ 620), abaixo de comerciais
estrangeiros equivalentes e acima do piso de R$ 99.

### Primeiros clientes ("preço de fundador")
- 30% a 40% de desconto no primeiro ano para os 3 a 5 primeiros, **em troca de depoimento, uso do nome como
  referência e feedback**. Dizer claramente que é preço de lançamento, e que no segundo ano muda.
- Piloto de 30 a 60 dias: gratuito ou simbólico, mas com contrato e data para decidir.

## 5. Simulação (conta de padaria)
Premissas: mix médio de R$ 200/mês por cliente, imposto 10% a 15%, custo fixo R$ 600/mês.
| Clientes | Receita/mês | Após imposto (~12%) | Após custo fixo |
|---|---|---|---|
| 3 | R$ 600 | R$ 528 | ~ -R$ 70 (empata) |
| 10 | R$ 2.000 | R$ 1.760 | ~R$ 1.160 |
| 25 | R$ 5.000 | R$ 4.400 | ~R$ 3.800 |
| 50 | R$ 10.000 | R$ 8.800 | ~R$ 8.200 (suporte passa a exigir ajuda) |
Leitura: com ~3 clientes o sistema se paga; renda relevante começa por volta de 15 a 25 clientes. O
limite não é a tecnologia, é o seu tempo de suporte e de venda.

## 6. Plano para chegar ao preço final (não fixe no escuro)
1. **Ajuste os custos** da seção 2 (você sabe quanto paga hoje) e **defina a renda mensal que quer** do
   sistema. Isso me permite refazer a simulação com seus números.
2. **Fale com 5 potenciais clientes** (escolas e empresas) e pergunte: "quanto vocês gastam/perdem por ano
   com equipamento extraviado, atrasado ou parado?" e "que valor mensal pareceria justo?". Anote.
3. **Teste a faixa** com 3 propostas reais (R$ 149 / R$ 299 e um valor acima). Veja onde há objeção.
4. **Feche 1 piloto** com preço de fundador; revise depois de 3 clientes pagantes.
5. **Reajuste anual** por índice (ex.: IPCA) previsto em contrato (pergunte ao advogado).
6. Só então publique tabela.

## 7. Cuidados
- Não dê desconto sem contrapartida; desconto sem motivo vira preço.
- Não prometa suporte ilimitado no plano de entrada; defina horário e prazo de resposta.
- Abrir empresa e escolher o regime (ME/Simples) antes de cobrar; MEI não é adequado para software.
- Preços de concorrentes mudam: confira as páginas oficiais antes de usar em proposta.

## Fontes
- Meu Ativo / fornecedores BR: https://battecnologia.com/site/softwares/ · https://adassoft.com/produto/controle-patrimonial-pat-pro · https://www.simplessolucao.com.br/ativos-de-ti
- Comparativos: https://resources.rework.com/tools/asset-management/best-snipe-it-alternatives · https://itemtally.com/alternatives/asset-panda/ · https://tech.co/asset-tracking/best-asset-tracking-education-schools · https://www.capterra.com/p/10002620/K12-Asset-Pro/
- Helpdesk: https://chatarmin.com/en/blog/zammad-pricing
- Supabase: https://supabase.com/pricing
- Asaas: https://www.asaas.com/precos-e-taxas · https://blog.asaas.com/taxas-asaas/
- Certificado de assinatura de código: https://www.ssl.com/pt/products/software-integrity/code-signing/ov/
- MEI/software e Simples: https://agilize.com.br/artigos/cnae-para-edicao-de-programas · https://www.contabeis.com.br/tudo-sobre/faturamento-mei
- Precificação SaaS: https://sebraepr.com.br/comunidade/artigo/precificacao-saas-como-precificar-segmentando-nichos-de-clientes

## 8. Hardware do totem (PDV físico): de quem é e como cobrar
Atenção ao vocabulário, que deve ficar claro no contrato:
- **Licença do sistema (um "PDV" no sistema):** direito de usar o software em UM computador. É sempre do
  cliente por licença, mas o software continua sendo seu.
- **Equipamento do totem (computador, tela, fechadura, Arduino):** é físico, tem custo (no seu caso ~R$ 7.000
  por estação) e pode ser: (A) vendido, (B) cedido em comodato/locação, ou (C) híbrido.
- O software roda em qualquer Windows; o totem completo é um produto opcional de valor mais alto.

| Modelo | Como funciona | Prós | Contras |
|---|---|---|---|
| **A. Venda** | Cliente compra o equipamento (custo + 20% a 35%, ex.: R$ 8.500 a R$ 9.500) e paga a licença à parte | Recupera o capital na hora; sem risco de perda/dano; mais simples | Preço de entrada alto para o cliente; garantia e assistência por sua conta |
| **B. Comodato/locação** | Equipamento fica seu; cliente paga mensalidade extra (R$ 7.000 / 36 meses ≈ R$ 195, mais risco e manutenção: ~R$ 250 a 300/mês) | Entrada baixa para o cliente; receita recorrente; cliente "preso" ao sistema | Capital parado (R$ 7 mil por cliente); risco de inadimplência, dano, perda; recolher o equipamento no fim |
| **C. Híbrido** | Entrada de 30% a 40% + parcelas, ou venda parcelada com reserva de domínio | Reduz seu risco de capital | Exige contrato mais cuidadoso e cobrança de parcelas |

Recomendação para o começo: **modelo A** (venda) nos primeiros clientes: você não prende capital nem
assume risco de equipamento enquanto valida o produto. Use **B ou C** só com entrada paga, contrato próprio
(cláusulas de guarda, dano, perda, multa e devolução; pergunte ao advogado) e depois de ter caixa.

Contas rápidas (custo R$ 7.000 por estação):
- Venda a R$ 9.000: margem R$ 2.000 (22%), antes de imposto sobre mercadoria e garantia.
- Comodato a R$ 280/mês: R$ 7.000 recuperados em ~25 meses; contrato de 36 meses rende ~R$ 3.000 de sobra,
  menos manutenção e risco.
- Venda de equipamento é mercadoria, com tributação diferente de serviço/licença: falar com o contador.

## 9. Preço do sistema com o seu custo atual (Supabase R$ 250)
- Custo fixo de R$ 520 a R$ 850/mês. Com Essencial (R$ 149/mês, ~R$ 131 após imposto de 12%), o ponto de
  equilíbrio fica em 4 a 7 clientes; com Profissional (R$ 299, ~R$ 263 líquido), em 2 a 4 clientes.
- Esse custo é compartilhado por TODOS os clientes: dobrar de 5 para 10 clientes não dobra o Supabase.

## 10. Norte: o que vender e em que ordem (decisão de 16/12/2026)
Princípio: **só vender o que está pronto, testado e que você consegue entregar e dar suporte.** Quem vende
o que ainda não entrega herda o problema de "não entregue". Tudo que ainda estiver em teste é vendido como
**piloto/beta, por escrito**, com preço de fundador e sem data prometida.

Escada de ofertas:
| Nível | O que é | Estado | Como vender |
|---|---|---|---|
| **1. Acervo TI (software)** | Ativos, agendamento, movimentação, chamados, almoxarifado. O responsável do setor faz agendamento, entrega e coleta. | Pronto | **Vender já** (Essencial/Profissional). |
| **2. + Totem de autoatendimento** | Tela touch para retirar/devolver com código da reserva, ticket impresso. Sem fechadura. | Pronto em software; falta teste físico (tela vertical, impressão 80 mm) | Complemento, após teste físico no cliente piloto. |
| **3. + Fechadura inteligente (IoT)** | Abre a porta/armário ao validar a reserva (Arduino + fechadura). | Falta teste físico (Saída Rápida com Arduino fechado) e roteiro de instalação | **Somente piloto** em 1 cliente amigo, com preço de fundador, até ficar provado. |

Ordem sugerida:
1. **Fase 1 (agora):** vender o nível 1. Sem hardware, sem visita, sem capital parado.
2. **Fase 2:** escolher 1 cliente amigo para o piloto do totem + IoT (30 a 60 dias). Cobrar só o custo do
   equipamento + implantação, e dizer claramente que é piloto.
3. **Fase 3:** depois de 1 a 2 instalações bem-sucedidas, vender o nível 2 e 3 como módulos opcionais, com
   preço de equipamento + instalação + mensalidade de suporte.

Antes de vender IoT (checklist):
- [ ] Teste físico completo: Saída Rápida com o Arduino fechado, falha de energia, queda de internet.
- [ ] A fechadura abre em emergência/falta de energia? Há abertura manual (chave)? (segurança das pessoas)
- [ ] Roteiro de instalação passo a passo e tempo de instalação medido.
- [ ] Peças de reposição e prazo de troca; garantia (quem cobre e por quanto tempo).
- [ ] Contrato do hardware (venda ou comodato) revisado pelo advogado.
- [ ] Quem instala: você, parceiro técnico ou o cliente?

No contrato/proposta: listar exatamente o que está incluído; o que for beta aparece escrito como beta;
nunca prometer data para recurso futuro.

### Como ligar/desligar a fechadura (implementado em 16/12/2026)
- O totem (reserva, retirada, devolução, chamado) é produto base e **sempre funciona**.
- Tudo que fala de porta/fechadura/IoT (avisos "Porta Liberada", configuração da placa USB, tópico da
  ajuda, texto do cupom) **só aparece** quando a instalação tem `MODULO_IOT=1` no arquivo `.env`.
- O padrão é **desligado** (`MODULO_IOT=0` no `.env.example`). Para o cliente que contratar a fechadura:
  instalar o equipamento e colocar `MODULO_IOT=1` no `.env` dele.
- Sem a fechadura, o fluxo é: o usuário reserva no totem; na hora, o responsável passa o papel (QR) no leitor e a
  saída é registrada ("Retirada Registrada!").
- Limite atual: o módulo é local (arquivo `.env`), não vem da Central. Se um dia quiser ligar/desligar por
  cliente pela Central, é preciso criar o campo na licença (mudança no Supabase, a combinar).
