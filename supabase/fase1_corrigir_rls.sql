-- Fase 1 / Etapa 2: endurecimento de RLS (revisar antes de executar).
-- Achados confirmados no banco real em 2026-12-06:
--   * auditoria_admin_select: USING (true) -> qualquer usuario autenticado le o log do admin.
--   * perfis self_insert / self_update -> usuario autenticado pode criar/alterar o proprio perfil
--     (inclusive papel e colegio_id no insert).
--   * licencas tenant_select -> usuario do cliente le chave_ativacao.
-- Nenhum codigo do repositorio (.exe, central, functions) acessa essas tabelas via PostgREST com
-- usuario autenticado: tudo passa por Edge Functions com service_role (que ignora RLS).
-- Efeito: as tabelas abaixo passam a ser acessiveis apenas via service_role.
-- A sincronizacao (sincronizar-operacoes) e a validacao de licenca NAO sao afetadas.

begin;

-- 1) Log de auditoria: somente service_role (sem policy para authenticated/anon).
drop policy if exists "auditoria_admin_select" on public.auditoria_admin;

-- 2) Perfis: usuario so le o proprio tenant; criar/alterar perfil e feito no servidor.
drop policy if exists "self_insert" on public.perfis;
drop policy if exists "self_update" on public.perfis;

-- 3) Licencas: chave de ativacao nao deve ser legivel por usuarios do cliente.
drop policy if exists "tenant_select" on public.licencas;

-- 4) Defesa em profundidade: o papel anon nunca escreve nem le tabelas administrativas,
--    e authenticated nao escreve nelas (RLS ja bloqueia, isto remove a permissao na raiz).
revoke all on public.administradores_plataforma, public.auditoria_admin, public.licencas
  from anon, authenticated;
revoke insert, update, delete, truncate on public.colegios, public.pagamentos, public.pdv_devices, public.perfis
  from anon, authenticated;
revoke all on public.colegios, public.pagamentos, public.pdv_devices, public.perfis from anon;

commit;

-- Teste apos aplicar (como service_role no SQL Editor tudo continua funcionando).
-- Teste negativo: logar na Central/app com um usuario de cliente e confirmar que:
--   - o login e a sincronizacao continuam normais;
--   - GET /rest/v1/auditoria_admin e /rest/v1/licencas retornam vazio/403.
--
-- Rollback (se algo quebrar):
--   create policy "tenant_select" on public.licencas for select to authenticated
--     using (colegio_id = public.current_user_colegio_id());
--   grant select on public.licencas to authenticated;
