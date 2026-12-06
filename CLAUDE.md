# Arquitetura e Regras - gestao_ativos_web

## 1. Visão Geral do Sistema (Arquitetura Híbrida)
- **Sistema Local (`.exe`):** Aplicação desktop que roda localmente no computador do cliente.
  - Utiliza um **banco de dados local** para operação principal (offline-first).
  - Possui rotas e rotinas específicas para **sincronização e backup** com o banco em nuvem (**Supabase**).
- **Painel de Controle de Clientes (GitHub):** Interface web administrativa usada exclusivamente por mim para cadastrar clientes e gerenciar licenças/acessos no Supabase.

## 2. Regras de Proteção de Dados e Rotas
- **Não quebre a sincronização:** Ao alterar rotas locais ou estrutura do banco local, verifique sempre se o espelhamento/backup com o **Supabase** continua compatível.
- **Proteção de Credenciais:** Nunca exponha chaves sensíveis (`service_role` ou senhas) nos arquivos que vão para o repositório do GitHub.
- **Integridade do `.exe`:** Não altere configurações de build/empacotamento do executável (`.exe`) nem caminhos de arquivos locais sem explicar o impacto antes.

## 3. Exclusão de Arquivos e Git
- Arquivos obsoletos **podem** ser excluídos, mas você **deve listar exatamente quais arquivos serão apagados** e aguardar minha confirmação antes.
- **Nunca** execute `git push` ou envie alterações para o GitHub automaticamente sem minha autorização explícita.

## 4. Comunicação
- Responda sempre em **Português do Brasil**, de forma clara e direta.
- Antes de aplicar mudanças que afetem rotas, banco local ou sincronização com o Supabase, apresente um plano curto do que será alterado.
