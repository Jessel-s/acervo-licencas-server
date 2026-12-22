# Auditoria de prontidão comercial — 21/12/2026

Feita pelo Claude sobre o código, os testes e os documentos do projeto. Os percentuais são **estimativa técnica
com critérios explícitos** (abaixo), não uma medida exata. O que não pôde ser verificado está marcado.

## Resultado

| Área | Nota | Situação |
|---|---|---|
| Funcionalidades do dia a dia | 90% | Agendamento, saída/devolução, chamados, almoxarifado, auditoria, totem, relatórios funcionam |
| Dados, sincronização, backup | 75% | Offline-first, fila com quarentena, restauração, backup local. Falta backup na nuvem (plano Pro) |
| Segurança | 75% | Login com limite de tentativas, CSRF, RLS no Supabase, segredos fora do Git. Faltam CSP completa, certificado, assinatura do .exe |
| Licença e Central | 80% | Licença offline com carência, Central de clientes pronta. Cobrança ainda manual |
| Instalação e entrega | 60% | Instalador existe, mas build oficial (PyArmor pago), assinatura, publisher e ensaio em PC limpo estão pendentes |
| Qualidade e testes | 75% | 260 testes automáticos. Sem teste automatizado de tela no navegador nem de hardware |
| Jurídico e operação comercial | 40% | Rascunhos prontos. Falta advogado, contrato, LGPD, preço definido, suporte |
| **Geral (estimativa)** | **~72%** | |

- Para **piloto acompanhado** (1 ou 2 clientes, você por perto): ~85%.
- Para **venda aberta** (cliente instala sozinho, sem você): ~70%.

## O que está sólido
- 9 tabelas locais espelhadas na nuvem; 260 testes passam; migração do banco local com backup automático.
- Rotas sensíveis exigem login/permissão; senhas com hash; API IoT exige login e CSRF.
- Segredos (`service_role`, chaves, bancos, certificados) estão no `.gitignore`; varredura de cada envio não achou nada.
- Nenhuma biblioteca de visual depende de internet (sem CDN).
- Licença: falta de internet nunca bloqueia; fim de contrato respeitado com 7 dias de aviso e 7 de carência.

## Problemas encontrados hoje (já corrigidos)
Três telas liam campos que a rota não entregava, e a data ficava vazia: Auditoria, histórico do almoxarifado e painel
do almoxarifado. O histórico de chamados dava erro 500. O filtro por período perdia registros do último dia.
Lição: faltava teste que abra as telas com dados reais. Agora existe um (`tests/test_telas_de_historico.py`).

## Bloqueadores antes do primeiro cliente com dados reais
1. **Backup na nuvem**: o plano gratuito do Supabase não tem. Assinar o Pro antes do primeiro cliente real.
2. **Ensaio de atualização e instalação em PC limpo** (`docs/ROTEIRO_ENSAIO_ATUALIZACAO.md`): nunca feito por completo.
3. **Build oficial**: hoje se usa `--sem-blindagem` (PyArmor de avaliação). Para vender, licença paga do PyArmor ou decidir outra proteção.
4. **Instalador**: `AppPublisher` ainda é "Seu Nome ou Sua Empresa"; sem assinatura de código o Windows mostra alerta de segurança.
5. **Contrato e LGPD** com advogado (`docs/LISTA_ADVOGADO_E_VENDA.md`).
6. **Testes físicos no PDV**: impressão 80 mm, tela vertical, leitor, fechadura (se o módulo IoT for vendido).
7. **Limpar dados de teste**: reservas e clientes de teste na nuvem; conferir que o instalador não leva o banco deste PC.

## Importante, mas não bloqueia o piloto
- `requirements.txt` sem versões fixas: um build futuro pode usar bibliotecas diferentes. Fixar as versões.
- Servidor é o do próprio Flask, com certificado autoassinado (aviso de segurança em acesso por celular/rede).
- Sem mecanismo de atualização automática: cada atualização é um instalador novo.
- Sem política de segurança de conteúdo (CSP) completa.
- Cobrança manual (decisão em fases já registrada).
- Preço: faixa pesquisada em `docs/PRECIFICACAO.md`, falta sua decisão e validação com clientes.
- Restaurar dados da nuvem só funciona com banco local vazio (não mescla).
- Auditoria: ações como edição de usuário, mudança de configuração e login não entram na auditoria de ativos.

## Supabase e Central publicados (conferido em 21/12/2026, só leitura)
- Plano Free: **sem backup** (confirmado no painel). 17 tabelas; contagens batem com o banco local.
- Segurança: 0 erros, 8 avisos (2 funções auxiliares sem `search_path` fixo e executáveis por anônimos; proteção contra
  senha vazada desligada), 4 informativos (tabelas administrativas sem política: proposital).
- Cadastro aberto e login anônimo desligados; confirmação de e-mail ligada.
- Desempenho (avisos do Supabase): 7 índices duplicados, 1 política a otimizar. Nenhum erro.
- 6 funções publicadas, todas atualizadas nos últimos 14 dias.
- Central no ar e com login. 2 clientes ativos (interno e JLEMBALAGEM). Apagar clientes de teste antes de vender.

## Desempenho com muitos dados (cópia com 5 mil equipamentos, 200 mil registros de auditoria, 30 mil agendamentos e sessões)
| Tela | Sem índices | Com índices |
|---|---|---|
| Sessões | não terminou em vários minutos | 2,8 s |
| Auditoria (período completo) | 16 s, página de 171 MB | 18 s, 171 MB |
| Inventário | 3,4 s, 10 MB | 6 s, 10 MB |
| Devoluções | 4,1 s, 31 MB | 4 s |
| Agendamentos (histórico) | 3,3 s, 20 MB | 2,9 s |
| Chamados, almoxarifado, totem, agendamento | menos de 1 s | menos de 1 s |
| Consulta de disponibilidade (totem) | não terminou | não terminou |

Causas: (1) falta de índices no banco local (a tela Sessões faz uma busca na auditoria inteira para cada linha);
(2) as telas devolvem **todas** as linhas de uma vez, sem limite no servidor; (3) a consulta de disponibilidade cruza
todas as saídas dos equipamentos "Em uso" com todas as sessões (laço dentro de laço).
Observação: os dados são sintéticos e exageram (um terço dos equipamentos "Em uso"). Um cliente típico leva anos para
chegar perto disso, mas a lentidão aparece bem antes de 200 mil registros.
Correção proposta: índices (criados na atualização do banco, com backup), limite de linhas por tela com aviso
"refine o período", e reescrever a consulta de disponibilidade. **Aguarda autorização** (altera banco local e rotas).

## Não verificado nesta auditoria
- Uso real no navegador de todas as telas (só testes automáticos e varredura das tabelas com os dados do seu banco).
- Hardware (impressora, leitor, fechadura) e o totem em tela cheia.
