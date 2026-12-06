-- Fase 1 / Etapa 1: idempotencia do webhook de pagamento.
-- Execute no SQL Editor do Supabase ANTES de publicar a nova versao da funcao webhook-pagamento.
-- Pre-requisito: nao pode haver pagamentos duplicados (gateway, referencia). Confira antes:
--   select gateway, referencia, count(*) from public.pagamentos group by 1,2 having count(*) > 1;

create unique index if not exists pagamentos_gateway_referencia_uk
  on public.pagamentos (gateway, referencia);
