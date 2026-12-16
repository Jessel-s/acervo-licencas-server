# Roteiro: ensaio de atualização por cima de uma instalação com dados

Objetivo: provar que instalar uma versão nova **por cima** de um computador que já tem dados
não perde nada. Fazer antes do primeiro cliente e a cada mudança importante no banco.

Tempo: cerca de 30 minutos. Use um computador de teste, ou uma cópia da pasta do sistema; nunca o
computador de um cliente.

## Antes de começar
1. Gere o instalador da **versão nova** (você faz o build e o Inno Setup, como sempre).
2. Tenha em mãos uma instalação **antiga** com dados: cadastre pelo menos 5 equipamentos, 1 chamado,
   1 reserva no totem e 1 usuário comum.
3. Anote os números para conferir depois (anote em papel):
   - quantidade de equipamentos no Inventário: ______
   - quantidade de usuários: ______
   - 1 patrimônio e o status dele: ______
   - quantidade de chamados: ______

## Passo a passo
1. Feche o sistema (e o totem, se estiver aberto).
2. Copie a pasta de instalação inteira para outro lugar (ex.: `Área de Trabalho\copia_segura`).
   Essa cópia é sua rede de segurança extra.
3. Execute o instalador da versão nova **sem desinstalar a antiga**.
4. Abra o sistema normalmente.
5. Confira:
   - [ ] O sistema abre sem erro e **sem** pedir nova ativação.
   - [ ] O Inventário tem a mesma quantidade de equipamentos anotada.
   - [ ] Os usuários continuam existindo e o login funciona.
   - [ ] O patrimônio anotado está com o mesmo status.
   - [ ] Os chamados e as reservas continuam lá.
   - [ ] Totem: abre, e a Saída Rápida e a Devolução funcionam.
   - [ ] Na pasta do sistema, em `backups`, apareceu um arquivo `antes_da_atualizacao_...db`
         (só aparece quando a versão nova precisou alterar o banco; se não apareceu, tudo bem se
         o sistema não precisou de mudança).
   - [ ] A lateral mostra a licença correta.
6. Feche e abra o sistema mais uma vez: deve abrir igual, sem refazer nada.

## Se algo der errado
- Não tente consertar: feche o sistema.
- Guarde o arquivo `erro_critico.txt` e a pasta `backups`.
- Para voltar ao estado anterior: feche o sistema, apague a pasta de instalação e use a
  `copia_segura` do passo 2.
- Me envie o `erro_critico.txt`.

## Variação: instalação nova (sem dados)
Instale em um computador limpo. Ao abrir, o sistema deve criar o banco sozinho e abrir a tela de
ativação/login normalmente, sem erro.
