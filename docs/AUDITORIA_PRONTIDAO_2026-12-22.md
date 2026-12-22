# Auditoria de prontidão comercial — 22/12/2026 (2ª rodada)

Feita pelo Claude sobre o código, os testes e os documentos. Os percentuais são **estimativa técnica com critérios
explícitos**, não uma medida exata. Compara com a rodada de 21/12 (`AUDITORIA_PRONTIDAO_2026-12-21.md`).
O que não pôde ser verificado está marcado.

## O que foi verificado hoje (e como)
| Verificação | Resultado |
|---|---|
| Testes automáticos | 289 testes. 286 passam; 3 falham só porque leem o banco de desenvolvimento, que ainda não recebeu as colunas novas (passam em banco migrado) |
| Cenários em banco temporário | 7 (almoxarifado, inventário, recebimento, indicadores, notas de entrada, etiquetas, manutenção): todos passam |
| 126 rotas sem login | Só 6 telas abrem sem login e todas são legítimas (login, esqueci a senha, ativação, boas-vindas, usuário atual, gerar QR). Nenhuma tela de dados abre sem login |
| POST sem sessão | Só 2 respondem: desbloquear e sair do totem (sem CSRF de propósito, com limite de tentativas) |
| Módulos do build | Todos os módulos que o app importa estão na lista do `build_seguro.py` |
| Cobertura de sincronização | Das 18 tabelas dos modelos, as 18 têm backup, restauração e função na nuvem |
| Segredos no Git | Nenhum arquivo `.pem`, `.key`, `.env` ou `.db` no histórico; varredura de cada envio deu 0 |
| Pacote do instalador | Só leva `blindado\dist` e o `.env` público; não leva o banco deste PC |
| Dependências | `pip check` sem conflito; versões instaladas são recentes, mas `requirements.txt` não as fixa |
| Código perigoso | Sem `eval`, `exec`, `shell=True` nem `pickle`. 2 comandos SQL montados com texto, ambos com nomes internos fixos (sem risco) |
| Dados na tela | Sem CDN: tudo roda offline |

## Resultado por área

| Área | 21/12 | 22/12 | Situação |
|---|---|---|---|
| Funcionalidades do dia a dia | 90% | **93%** | Almoxarifado completo (inventário, recebimento, notas de entrada, etiquetas, ficha), Manutenção com fila, técnico, peças e custos |
| Dados, sincronização, backup | 80% | **82%** | Tudo espelhado na nuvem. Faltam backup na nuvem (plano Pro) e teste real das tabelas novas na nuvem |
| Segurança | 75% | **72%** | Caiu por achado novo: mensagens do sistema aceitam HTML (ver item 1) |
| Licença e Central | 80% | **80%** | Sem mudança; não foi reconferida ao vivo hoje |
| Instalação e entrega | 60% | **60%** | Sem mudança: PyArmor pago, assinatura, nome da empresa, ensaio em PC limpo |
| Qualidade e testes | 75% | **78%** | +29 testes e 7 cenários; faltam teste de tela no navegador e 3 testes presos ao banco de desenvolvimento |
| Jurídico e operação comercial | 40% | **40%** | Sem mudança: advogado, contrato, LGPD, preço, suporte |
| **Geral (estimativa)** | ~72% | **~72%** | O código avançou; o que segura o número é entrega e jurídico, que não são código |

- Para **piloto acompanhado** (1 ou 2 clientes, você por perto): **~87%**.
- Para **venda aberta** (cliente instala sozinho): **~70%**.

## Achados novos desta rodada
1. **Mensagens aceitam HTML (segurança, médio).** O sistema mostra os avisos na tela como HTML (`static/script.js`, linha 375,
   e `agendamento.html`, linha 1001). Vários avisos colocam texto digitado dentro da mensagem (nome de produto, código lido,
   fornecedor, parecer). Um nome de produto com código malicioso, vindo de planilha importada ou digitado por um usuário, rodaria
   no navegador de quem visse o aviso. Exige acesso de funcionário ou planilha adulterada; não é ataque de fora. Correção: uma
   única regra na exibição que só deixa passar negrito e quebra de linha.
2. **Importação e logo sem limite de tamanho (baixo).** Não há `MAX_CONTENT_LENGTH`; um arquivo enorme pode travar o PC. A
   extensão do Excel é checada só em minúsculas (`.XLSX` é recusado).
3. **Cookie de sessão sem a marca "Secure" (baixo).** O sistema responde em HTTPS com certificado próprio; falta marcar o cookie.
4. **Gerar QR sem login (baixo).** `/api/gerar_qr/<texto>` é público e aceita texto de qualquer tamanho.
5. **3 testes presos ao banco de desenvolvimento (qualidade).** Se o banco estiver desatualizado, falham sem haver defeito.
6. **Telas novas só vistas no computador.** Almoxarifado e Manutenção novos foram conferidos no navegador em tela de
   computador; o celular só foi conferido em parte do Almoxarifado.
7. **Sincronização das tabelas novas nunca rodou com dados reais.** SQL e função estão publicados e os testes passam, mas
   nenhum evento real das tabelas novas foi enviado à nuvem.

## Lista de trabalho (cada pacote tem % de hoje, % depois e o ganho no Geral)

| # | Pacote | Área | Hoje → depois | Ganho no Geral | Esforço | Quem |
|---|---|---|---|---|---|---|
| 1 | Mensagens seguras (achado 1) + tamanho de upload, cookie Secure, QR com limite (2 a 4) | Segurança | 72% → 85% | +1,9 | 2 h | Claude |
| 2 | Testes independentes do banco de desenvolvimento + teste de tela no navegador (5) | Qualidade | 78% → 88% | +1,4 | 3 h | Claude |
| 3 | Revisão das telas do Acervo (dashboard, inventário, ficha do ativo, cadastro) e celular das telas novas (6) | Funcionalidades | 93% → 96% | +0,4 | 1 dia | Claude |
| 4 | Fixar versões no `requirements.txt` e conferir o build | Instalação | 60% → 65% | +0,7 | 1 h | Claude |
| 5 | Ensaio de atualização e instalação em PC limpo + sincronização real das tabelas novas (7) | Instalação / Dados | 60% → 72% / 82% → 88% | +2,6 | 1 tarde | **Você** (com roteiro) |
| 6 | Testes físicos: impressão 80 mm e etiquetas (D110, A4), leitor, totem, fechadura | Instalação / Qualidade | 72% → 80% | +1,1 | 1 tarde | **Você** |
| 7 | Nome da empresa no instalador (`AppPublisher`) + assinatura de código do `.exe` | Instalação | 80% → 90% | +1,4 | contratar | **Você** (eu configuro) |
| 8 | Proteção do código (PyArmor pago) para o build oficial | Instalação | 90% → 95% | +0,7 | contratar | **Você** |
| 9 | Plano Pro do Supabase (backup na nuvem) antes do 1º cliente real | Dados | 88% → 96% | +1,1 | assinar | **Você** |
| 10 | Limpar dados de teste na nuvem (clientes e reservas de teste) | Dados / Licença | +2% | +0,5 | 30 min | Claude (listo, você confirma) |
| 11 | Advogado: contrato, termos, LGPD; decidir preço e suporte | Jurídico | 40% → 85% | +6,4 | semanas | **Você** |
| 12 | Auditoria: incluir edição de usuário, configuração e login | Segurança / Func. | +3% | +0,5 | 3 h | Claude |
| 13 | Rodada D do Almoxarifado: lote e validade, requisição com aprovação, sugestão de compra | Funcionalidades | 96% → 98% | +0,3 | 2 dias | Claude (não é bloqueador) |

Somando os pacotes de código (1 a 4, 10, 12) o Geral vai de ~72% para ~77%. Os pacotes que dependem de você (5 a 9 e 11)
somam mais ~13 pontos: com tudo feito o Geral chega perto de ~90%. É aí que está a maior parte da margem para distribuir.
Os ganhos são estimativas e não se somam com exatidão.

## Não verificado nesta auditoria
- Estado atual do Supabase e da Central (só mexi no que publiquei hoje; última conferência completa foi 21/12).
- Hardware (impressoras, leitor, fechadura) e o totem em tela cheia.
- Uso real no navegador de todas as telas e em celular.
- Instalação em PC limpo e atualização por cima de dados.


---

## Posição no fim do dia 22/12/2026 (depois dos pacotes 1, 2, 3, 4 e 12, versão automática e segurança reforçada)

| Área | Início do dia | Agora | O que mudou |
|---|---|---|---|
| Funcionalidades do dia a dia | 93% | **96%** | Ficha do ativo, painel "Atenção hoje", inventário com "Com quem", cadastro com sugestões |
| Dados, sincronização, backup | 82% | **82%** | Sem mudança. Falta Supabase Pro e teste real das tabelas novas |
| Segurança | 72% | **92%** | Avisos seguros, política de conteúdo, sessão de 12 h, senha de 8, QR com login, auditoria de login/usuários/configurações, funções do Supabase endurecidas |
| Licença e Central | 80% | **82%** | Cloudflare conferido: DNS, DNSSEC, 2FA e sites no ar |
| Instalação e entrega | 60% | **68%** | Versões das bibliotecas fixas e versão automática no instalador e no rodapé |
| Qualidade e testes | 78% | **85%** | 320 testes; testes de tela com banco temporário; testes não sujam mais o banco real |
| Jurídico e operação comercial | 40% | **40%** | Sem mudança |
| **Geral (estimativa)** | ~72% | **~78%** | Piloto acompanhado ~92%; venda aberta ~78% |

### O que ainda separa de 100%
Do lado do código (Claude): limpar dados de teste na nuvem (pacote 10), ensaio automatizado de instalação, manual do usuário final,
inventário em cartões no celular, rodada D do almoxarifado (lote/validade, requisição, reposição), relatório de contas e serviços.
Do lado do dono (não é código): ensaio de atualização em PC limpo, testes físicos no PDV, nome da empresa e assinatura do `.exe`,
PyArmor pago, Supabase Pro, advogado/contrato/LGPD, preço e suporte.
