# Contas e serviços do Acervo TI: para que serve cada um

Atualizado em 22/12/2026. Escrito para quem não é da área técnica. **Nenhuma senha ou chave fica neste arquivo**:
elas ficam no seu gerenciador de senhas. Detalhes de rotina e de problemas: `central_acervo/docs/MANUAL_DE_OPERACAO.md`.

## Resumo em uma frase por serviço
| Serviço | Em uma frase | Custo hoje |
|---|---|---|
| **Supabase** | O "cérebro" na nuvem: licenças, clientes, login da Central e a cópia de segurança dos dados de cada cliente | Grátis (Pro pendente) |
| **GitHub** | O cofre do código e do histórico de versões do sistema e da Central | Grátis |
| **Registro.br** | O cartório do endereço `jltech.net.br`: é de lá que o domínio é seu | Taxa anual do domínio |
| **Cloudflare** | A "central de endereços" do domínio e a hospedagem das páginas da Central e de criar senha | Grátis |
| **Resend** | O carteiro: envia o e-mail "crie sua senha" e, se ligado, a cópia do cupom de reserva | Grátis até o limite |

## Detalhe de cada um

### Supabase
- **Faz:** guarda quem são os clientes e as licenças; faz o login do site da Central; recebe a cópia dos dados que cada
  sistema instalado envia sozinho a cada ~1 minuto; roda as funções (criar cliente, validar licença, enviar cupom).
- **Se cair ou ficar sem acesso:** o sistema instalado **continua funcionando** (dados ficam no computador do cliente). Param:
  ativação de cliente novo, renovação de licença, login da Central e a cópia de segurança.
- **Atenção:** plano grátis **não tem backup**. Assinar o Pro antes do primeiro cliente com dados reais. Nunca apagar o projeto.
- **Quem recupera:** e-mail da conta + verificação em duas etapas.

### GitHub
- **Faz:** guarda o código do sistema (`acervo-licencas-server`) e da Central (`central-acervo`, privado), com todo o histórico.
- **Se cair ou perder acesso:** nada para de funcionar nos clientes. Você perde a cópia do código e o histórico de versões (a pasta
  do seu computador continua, mas é o único exemplar).
- **Regra:** nunca enviar senhas ou a chave `service_role`; cada envio passa por varredura de segredos.

### Registro.br
- **Faz:** é onde o domínio `jltech.net.br` está registrado em seu nome. Ele aponta para os servidores do Cloudflare.
- **Se o pagamento vencer:** o domínio sai do ar, e com ele a Central, a página de criar senha e os e-mails de acesso.
  **Renove com antecedência e ligue a verificação em duas etapas.**
- **Quem recupera:** e-mail e CPF/CNPJ do titular.

### Cloudflare
- **Faz:** (1) DNS: diz ao mundo onde estão o site e o e-mail do domínio; (2) hospeda a página da Central
  (`central.jltech.net.br`, Worker `quiet-wildflower-4d29`) e a de criar senha (`acesso.jltech.net.br`, Worker `acesso-acervo`);
  (3) DNSSEC, que impede falsificação do endereço.
- **Estado conferido em 22/12/2026:** DNS nos servidores `kehlani` e `mustafa`; DNSSEC ativo; 6 registros; verificação em duas
  etapas ligada (chave de segurança, aplicativo e e-mail); os dois sites no ar com cabeçalhos de segurança fortes.
- **Registros que nunca devem ser apagados:** os de e-mail do Resend (`send.mail`, `rsend.mail`, `resend._domainkey.mail`),
  o `_dmarc` e os dois Workers. Eles ficam em "Somente DNS" (nuvem cinza).
- **Se cair:** a Central e a página de criar senha ficam fora do ar; os sistemas instalados continuam funcionando.
- **Em aberto:** `jltech.net.br` e `www` não abrem nada (falta decidir um redirecionamento ou página da empresa).

### Resend
- **Faz:** envia o e-mail "crie sua senha" (via Supabase) e, se o cliente ligar a opção, a cópia do cupom de reserva.
- **Opcional:** a caixinha do cupom vem **desligada**; sem o Resend, o resto do sistema funciona. Só o e-mail de criar senha
  depende dele (alternativa: gerar o link na Central e enviar por WhatsApp).
- **Limite:** 30 e-mails por hora no envio de acesso.

## O que depende de quê (se um cair)
| Cai | O que para | O que continua |
|---|---|---|
| Internet do cliente | Cópia na nuvem e confirmação de licença (aguardam) | Todo o uso diário |
| Supabase | Novos clientes, renovação, login da Central, cópia de segurança | Uso diário nos clientes |
| Cloudflare | Site da Central e página de criar senha | Uso diário nos clientes |
| Registro.br (domínio vencido) | Central, criar senha e e-mails | Uso diário nos clientes |
| Resend | E-mail de criar senha e cupom por e-mail | Todo o resto |
| GitHub | Nada em produção; perde-se a cópia do código | Tudo |

## Lista de verificação (a cada 3 meses)
- [ ] Verificação em duas etapas ligada nas 5 contas; códigos de recuperação guardados fora do computador de trabalho.
- [ ] Domínio com renovação em dia no Registro.br.
- [ ] Supabase: backup recente (plano Pro) e e-mail da conta correto.
- [ ] Cloudflare: DNSSEC "Active"; sites abrindo.
- [ ] GitHub: último envio feito (nada importante só no computador).
