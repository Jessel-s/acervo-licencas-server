# Cópia do cupom por e-mail

Ao clicar em **Imprimir cupom**, o sistema envia uma cópia da reserva (dados + QR) para o e-mail de
quem está logado no totem. A impressão **nunca** espera o e-mail.

## Como funciona

1. O botão chama `POST /api/enviar_cupom_email/<codigo>` e imprime em seguida.
2. A rota só aceita o e-mail do **usuário logado** (o login do totem) e só da reserva dele
   (administrador pode pedir de qualquer reserva, mas sempre para o próprio e-mail).
3. O pedido entra na tabela `email_cupom_queue` (dentro de `sync_queue.db`, separada da fila de
   sincronização das reservas) e uma thread envia para a Edge Function `enviar-cupom`.
4. Sem internet ou com o serviço fora do ar, o envio é refeito com espera crescente
   (1, 5, 15, 60, 180 e 720 min; até 8 tentativas). Recusa definitiva (licença inválida, etc.) não repete.
5. O mesmo cupom não é enviado duas vezes para o mesmo e-mail.

## O que é guardado onde

| Dado | Onde |
|---|---|
| Chave do Resend (`RESEND_API_KEY`) | **Somente** segredo da Edge Function no Supabase |
| Ligar/desligar, nome do remetente, e-mail de respostas | `configuracoes_sistema` (SQLite local): `email_cupom_ativo`, `email_nome_remetente`, `email_responder_para` |
| Registro de envios (limite por hora e não repetir) | tabela `email_envios` no Supabase (RLS ligada, sem policies) |

Nenhuma chave vai para o `.exe`, para o `.env` do PDV ou para o repositório.

## Ativação (uma vez)

1. **Domínio no Resend** verificado (ex.: `mail.jltech.net.br`).
2. **SQL:** executar `supabase/email_envios.sql` no SQL Editor do Supabase.
3. **Segredos da função** (no terminal, com a Supabase CLI logada; cole a chave só no seu terminal):

   ```powershell
   supabase secrets set RESEND_API_KEY=<sua-chave> --project-ref knasgssawkkiwmeyjhhb
   supabase secrets set RESEND_FROM_EMAIL=cupom@mail.jltech.net.br --project-ref knasgssawkkiwmeyjhhb
   ```

   Opcional: `EMAIL_LIMITE_POR_HORA` (padrão 30 por cliente).
4. **Deploy da função:** o workflow `Deploy Edge Functions` já inclui `enviar-cupom` e roda a cada push que
   altera `supabase/functions/**` (ou manualmente em *Actions*).
5. No sistema, em **Configurações > E-mail do cupom de reserva**, marcar *Enviar cópia* e salvar.

Enquanto o segredo `RESEND_API_KEY` não existir, a função responde 503 e o PDV mantém os pedidos na fila
para enviar depois.

## Testes

- Python: `python -m unittest tests.test_email_cupom`
- Função (Deno): `deno test supabase/functions/enviar-cupom/cupom_test.ts`
