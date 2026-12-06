# Limpeza do histórico git (Fase 1 / Etapa 3)

**Nada aqui foi executado.** Reescrever o histórico exige `git push --force` e só você deve rodar.

## O que está no histórico público
- `backups/patrimonio_ti_*.db` (30 arquivos, 2026-08-28 a 08-31): bancos SQLite de produção com hash de senha dos usuários.
- `license_serve/instance/licenses.db` e `license_serve/__pycache__/*.pyc`.
- Não foram encontrados `service_role` nem JWT. `.gitignore` já ignora `*.db` e `backups/`.

## Antes de tudo
1. Troque as senhas dos usuários do sistema local que existiam nesses backups (3 usuários) e qualquer senha reutilizada.
2. Faça um backup espelho fora da pasta do projeto:
   `git clone --mirror https://github.com/Jessel-s/acervo-licencas-server.git C:\backup\acervo-mirror.git`
3. Instale a ferramenta (precisa de Python): `pip install git-filter-repo`

## Limpeza (em um clone novo, nunca na pasta de trabalho)
```powershell
git clone https://github.com/Jessel-s/acervo-licencas-server.git C:\temp\acervo-limpo
cd C:\temp\acervo-limpo
git filter-repo --invert-paths --path-glob "backups/*.db" --path license_serve/instance/licenses.db --path-glob "license_serve/__pycache__/*"
git remote add origin https://github.com/Jessel-s/acervo-licencas-server.git
git push --force --all
git push --force --tags
```
Depois: todos os clones antigos (inclusive esta pasta) devem ser descartados e clonados de novo; pull requests abertos podem quebrar.

## Limitações
- Forks e clones feitos por terceiros enquanto o repositório foi público podem manter cópias. Por isso a troca das senhas é obrigatória.
- Commits antigos podem continuar acessíveis por SHA no GitHub por um tempo; peça ao Suporte do GitHub a remoção de views em cache se necessário.

## Repositório privado
GitHub Pages a partir de repositório privado só existe em planos pagos (Pro/Team). No plano Free, tornar privado **tira o site da Central do ar**. Alternativa sem custo: criar um repositório público separado contendo apenas `central_acervo.html` (como `index.html`) e o workflow de publicação, e deixar este repositório privado. Decisão pendente.
