# Rascunho técnico para o contrato e a LGPD (Acervo TI)

> Material de apoio descrevendo **o que o sistema faz**. Não é parecer jurídico: o texto final do
> contrato, dos termos de uso e da política de privacidade deve ser feito/revisado por advogado.
> Itens marcados com [CONFIRMAR] dependem de decisão sua ou de conferência.

## 1. Como o sistema funciona (para o contrato)
- O Acervo TI atende escolas e empresas. É instalado no computador do cliente e funciona **localmente**: os dados do dia a dia
  ficam no banco do próprio computador (offline-first).
- Uma **cópia dos dados é enviada para a nuvem** (Supabase) para sincronização e backup, separada por cliente
  (isolamento por escola/empresa).
- A licença é conferida pela internet. Sem internet o sistema continua funcionando.

## 2. Licença: regras que o sistema aplica (devem estar no contrato)
| Situação | Comportamento |
|---|---|
| Vigência padrão | 365 dias a partir da criação (ajustável por cliente na Central). [CONFIRMAR prazo comercial] |
| Aviso de vencimento | Nos 7 dias anteriores ao fim, aviso na tela. |
| Carência | 7 dias após o vencimento, com aviso diário, sem bloqueio. |
| Bloqueio | Após a carência, o sistema bloqueia até a renovação ser confirmada (exige internet). |
| Falta de internet | Nunca bloqueia por si só; vale a data de vencimento. Aviso a partir de 7 dias sem conseguir confirmar. |
| Licença revogada/suspensa/outro computador | Bloqueio imediato, quando o servidor informa. |
| Troca de computador | A licença é vinculada ao computador; troca feita pela Central (liberação). [CONFIRMAR prazo/custo] |
| Renovação | Destrava ao confirmar a renovação (botão "Já renovei: verificar agora"). |

## 3. Dados do cliente
- **Propriedade:** os dados cadastrados são do cliente. O sistema oferece **"Baixar meus dados"**
  (planilhas) na tela de bloqueio, para administradores, mesmo com a licença vencida.
- **Retenção após o fim do contrato:** definir por quanto tempo a cópia na nuvem é mantida e quando
  é excluída. [CONFIRMAR prazo; hoje nada é apagado da nuvem automaticamente]
- **Backup:** cópia local automática a cada inicialização (guardada por 14 dias) e cópia antes de cada
  atualização do sistema. Cópia na nuvem via sincronização. Restauração disponível a partir da nuvem.
  [CONFIRMAR: backup do banco na nuvem depende do plano pago do provedor]

## 4. LGPD: mapa de dados (rascunho)
**Papéis (sugestão):** cliente = controlador; fornecedor do sistema = operador. [validar com advogado]

| Dado | Finalidade | Onde fica |
|---|---|---|
| Nome/usuário e e-mail de operadores do sistema | Acesso e auditoria | Computador local e nuvem |
| Senhas | Autenticação (armazenadas protegidas, não em texto aberto) | Local e nuvem |
| Nome de quem retira/devolve equipamentos e setor/destino (turma, turno, linha, loja) | Controle de empréstimo | Local e nuvem |
| Equipamentos, histórico, chamados, estoque | Operação | Local e nuvem |
| Identificação do computador (código resumido, não reversível) e serial/chave de licença | Vincular e validar a licença | Nuvem |
| E-mail do contato do cliente | Envio de cupom/avisos de licença | Nuvem (serviço de e-mail terceirizado) |

**Subprocessadores/terceiros usados:** Supabase (banco, autenticação e funções), Cloudflare (hospedagem
e DNS da Central), serviço de envio de e-mail (Resend), GitHub (código, sem dados de clientes).

**Direitos do titular:** exportação (já existe), correção e exclusão sob solicitação do cliente.
[CONFIRMAR procedimento de exclusão na nuvem e prazo de resposta]

**Incidentes:** definir canal e prazo de comunicação ao cliente em caso de incidente de segurança.
[CONFIRMAR]

**Diferença escola x empresa:** na escola, atenção a dados de **alunos menores de idade** (exigem mais
cuidado); o sistema não pede dados de alunos, e o contrato deve proibir cadastrá-los. Na empresa, os
titulares são colaboradores: avaliar com o advogado a base legal (execução de contrato de trabalho /
interesse legítimo) e a política interna do cliente sobre registro de quem usa cada equipamento.

## 5. Segurança (para o anexo do contrato)
- Acesso por login; limite de tentativas de senha; sessões protegidas.
- APIs do totem exigem login e proteção contra requisições forjadas (CSRF).
- Isolamento entre clientes na nuvem por regras de acesso no banco (RLS).
- Cadastro público de usuários desativado no provedor de autenticação.
- Bibliotecas servidas localmente em versão fixa (sem depender de sites externos).
- [CONFIRMAR] Certificado do acesso local, assinatura digital do instalador.

## 6. Suporte e responsabilidades (a definir)
- Canais e horário de suporte, prazos de resposta (SLA). [CONFIRMAR]
- Disponibilidade: o sistema funciona offline; a nuvem depende do provedor. Limitar responsabilidade por
  indisponibilidade de terceiros. [advogado]
- Atualizações: como e quando são entregues; compatibilidade com versões antigas. [CONFIRMAR]
- Responsabilidade do cliente: manter o computador, a internet e a data/hora corretos; guardar credenciais.
