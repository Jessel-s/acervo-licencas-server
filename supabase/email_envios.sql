-- Registro dos e-mails de cupom enviados pela Edge Function `enviar-cupom`.
-- Serve para (1) nao enviar o mesmo cupom duas vezes e (2) limitar envios por hora por cliente.
-- Execute uma vez no SQL Editor do Supabase. Nenhum dado de cliente e exposto: a tabela tem RLS
-- ligada e NENHUMA policy, entao so a Edge Function (service_role) acessa.

create table if not exists public.email_envios (
  id          bigint generated always as identity primary key,
  colegio_id  uuid not null,
  codigo      text not null,
  destinatario text not null,
  status      text not null default 'tentando' check (status in ('tentando', 'enviado', 'erro')),
  detalhe     text,
  criado_em   timestamptz not null default now()
);

create index if not exists email_envios_colegio_hora_idx on public.email_envios (colegio_id, criado_em desc);
create index if not exists email_envios_cupom_idx on public.email_envios (colegio_id, codigo, destinatario, status);

alter table public.email_envios enable row level security;
revoke all on public.email_envios from anon, authenticated;
