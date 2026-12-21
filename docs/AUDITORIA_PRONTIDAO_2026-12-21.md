# Auditoria de prontidão comercial — 21/12/2026

Feita pelo Claude sobre o código, os testes e os documentos do projeto. Os percentuais são **estimativa técnica
com critérios explícitos** (abaixo), não uma medida exata. O que não pôde ser verificado está marcado.

## Resultado

| Área | Nota | Situação |
|---|---|---|
| Funcionalidades do dia a dia | 90% | Agendamento, saída/devolução, chamados, almoxarifado, auditoria, totem, relatórios funcionam |
| Dados, sincronização, backup | 80% | Offline-first, fila com quarentena, restauração, backup local. Falta backup na nuvem (plano Pro) |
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

## Não verificado nesta auditoria
- Uso real no navegador de todas as telas (só testes automáticos e varredura das tabelas com os dados do seu banco).
- Hardware (impressora, leitor, fechadura) e o totem em tela cheia.
- O que está publicado hoje no Supabase e no site da Central (só o código do repositório).
- Desempenho com muitos dados (o banco de teste tem 101 equipamentos).
