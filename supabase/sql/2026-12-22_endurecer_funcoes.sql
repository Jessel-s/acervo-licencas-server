-- Endurece as 3 funcoes auxiliares do Supabase (avisos do "Security Advisor"):
--   1) fixa o search_path (impede que um objeto de outro esquema "sequestre" a funcao);
--   2) tira a permissao de execucao do papel anonimo/publico: so usuarios logados (authenticated) as usam, e e
--      so para isso que as politicas (RLS) as chamam. O service_role e as Edge Functions nao dependem disso.
-- Pode rodar mais de uma vez sem problema. Nao altera dados nem tabelas.

alter function public.current_user_colegio_id() set search_path = public, pg_temp;
alter function public.user_has_role(public.user_role) set search_path = public, pg_temp;
alter function public.set_updated_at() set search_path = public, pg_temp;

revoke execute on function public.current_user_colegio_id() from public, anon;
revoke execute on function public.user_has_role(public.user_role) from public, anon;
revoke execute on function public.set_updated_at() from public, anon;

grant execute on function public.current_user_colegio_id() to authenticated, service_role;
grant execute on function public.user_has_role(public.user_role) to authenticated, service_role;
grant execute on function public.set_updated_at() to authenticated, service_role;
