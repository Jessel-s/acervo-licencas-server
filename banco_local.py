"""Criação e atualização segura do banco local (SQLite) ao iniciar o sistema.

Regras:
- Instalação nova (banco inexistente ou sem tabelas): cria todas as tabelas a partir dos modelos.
- Banco existente: se for preciso alterar algo (colunas novas, passos de migração), tira ANTES uma
  cópia de segurança. Se qualquer passo falhar, a cópia é devolvida ao lugar e nada se perde.
- Só acrescenta (tabelas e colunas novas). Nunca apaga tabela, coluna nem dado.
- Mudanças que não sejam só acrescentar (trocar tipo, renomear...) entram na lista MIGRACOES, em
  ordem, cada uma uma única vez (controle pelo `user_version` do próprio SQLite).
"""
import logging
import os
import shutil
import sqlite3
from datetime import datetime

from sqlalchemy import create_engine, inspect, text

# Índices que deixam as telas rápidas com muitos registros: (nome, tabela, colunas).
# Só aceleram consultas; não mudam nenhum dado. Instalação nova recebe junto com as tabelas (models.py);
# banco existente recebe no passo de migração abaixo.
INDICES_DE_DESEMPENHO = [
    ('ix_historico_data', 'historico', ['data']),
    ('ix_historico_etiqueta_data', 'historico', ['id_etiqueta', 'data']),
    ('ix_historico_acao_data', 'historico', ['acao', 'data']),
    ('ix_agendamentos_data_status', 'agendamentos', ['data_uso', 'status']),
    ('ix_sessoes_uso_data', 'sessoes_uso', ['data_inicio']),
    ('ix_problemas_data', 'problemas', ['data_registro']),
    ('ix_problemas_notebook', 'problemas', ['notebook_id']),
    ('ix_almox_mov_data', 'almox_movimentacoes', ['data_movimentacao']),
    ('ix_notebooks_status', 'notebooks', ['status']),
    ('ix_almox_prod_endereco', 'almox_produtos', ['endereco_id']),
    ('ix_almox_prod_barras', 'almox_produtos', ['codigo_barras']),
    ('ix_almox_inv_itens_inv', 'almox_inventario_itens', ['inventario_id']),
    ('ix_almox_inv_itens_prod', 'almox_inventario_itens', ['produto_id']),
    ('ix_almox_codigos_produto', 'almox_produto_codigos', ['produto_id']),
    ('ix_problema_andamentos_problema', 'problema_andamentos', ['problema_id']),
    ('ix_problema_pecas_problema', 'problema_pecas', ['problema_id']),
    ('ix_problemas_status', 'problemas', ['status']),
    ('ix_almox_rec_itens_rec', 'almox_recebimento_itens', ['recebimento_id']),
    ('ix_almox_rec_itens_prod', 'almox_recebimento_itens', ['produto_id']),
]


def _criar_indices_de_desempenho(con):
    for nome, tabela, colunas in INDICES_DE_DESEMPENHO:
        existentes = {r[1] for r in con.execute(text(f'PRAGMA table_info("{tabela}")'))}
        if not set(colunas) <= existentes:   # tabela ou coluna ausente: nada a acelerar
            continue
        lista = ', '.join(f'"{c}"' for c in colunas)
        con.execute(text(f'CREATE INDEX IF NOT EXISTS "{nome}" ON "{tabela}" ({lista})'))


def _completar_cadastro_do_almoxarifado(con):
    """Produtos antigos passam a valer como ativos e em unidades (as colunas novas nascem vazias)."""
    _criar_indices_de_desempenho(con)   # inclui os indices novos do almoxarifado (banco que ja passou pelo passo 1)
    existentes = {r[1] for r in con.execute(text('PRAGMA table_info("almox_produtos")'))}
    if {'ativo', 'unidade'} <= existentes:
        con.execute(text('UPDATE "almox_produtos" SET "ativo" = 1 WHERE "ativo" IS NULL'))
        con.execute(text("UPDATE \"almox_produtos\" SET \"unidade\" = 'UN' WHERE \"unidade\" IS NULL OR \"unidade\" = ''"))


# Passos numerados de migração, na ordem. Cada item: (descrição, função que recebe a conexão).
# Para criar um novo: acrescente no FIM da lista; nunca altere nem reordene os antigos.
MIGRACOES = [
    ('Índices de desempenho (telas rápidas com muitos registros)', _criar_indices_de_desempenho),
    ('Almoxarifado: cadastro completo (produtos antigos ativos e em unidades)', _completar_cadastro_do_almoxarifado),
    ('Almoxarifado: índices do inventário por contagem', _criar_indices_de_desempenho),
    ('Almoxarifado: índice dos códigos de barras por produto', _criar_indices_de_desempenho),
    ('Almoxarifado: índices do recebimento por nota fiscal', _criar_indices_de_desempenho),
    ('Manutenção: índices dos andamentos, peças e situação dos chamados', _criar_indices_de_desempenho),
]

PREFIXO_BACKUP = 'antes_da_atualizacao_'
MANTER_BACKUPS_DE_ATUALIZACAO = 10


class ErroAtualizacaoBanco(Exception):
    """A atualização do banco falhou e a cópia de segurança foi devolvida."""


def _fazer_backup(caminho, pasta_backup):
    os.makedirs(pasta_backup, exist_ok=True)
    destino_caminho = os.path.join(pasta_backup, f"{PREFIXO_BACKUP}{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
    origem = sqlite3.connect(caminho)
    destino = sqlite3.connect(destino_caminho)
    try:
        origem.backup(destino)
    finally:
        destino.close()
        origem.close()
    # Mantém só os mais recentes (não usa o prazo de 14 dias dos backups diários).
    antigos = sorted(f for f in os.listdir(pasta_backup) if f.startswith(PREFIXO_BACKUP) and f.endswith('.db'))
    for nome in antigos[:-MANTER_BACKUPS_DE_ATUALIZACAO]:
        try:
            os.remove(os.path.join(pasta_backup, nome))
        except OSError:
            pass
    return destino_caminho


def _restaurar_backup(caminho, backup):
    for sufixo in ('-wal', '-shm'):
        try:
            os.remove(caminho + sufixo)
        except OSError:
            pass
    shutil.copy2(backup, caminho)


def _colunas_que_faltam(engine, metadata):
    faltando = []
    inspetor = inspect(engine)
    existentes = set(inspetor.get_table_names())
    for tabela in metadata.sorted_tables:
        if tabela.name not in existentes:
            continue
        atuais = {c['name'] for c in inspetor.get_columns(tabela.name)}
        for coluna in tabela.columns:
            if coluna.name not in atuais:
                faltando.append((tabela, coluna))
    return faltando


def _versao(engine):
    with engine.connect() as con:
        return con.execute(text('PRAGMA user_version')).scalar() or 0


def _gravar_versao(engine, versao):
    with engine.begin() as con:
        con.execute(text(f'PRAGMA user_version = {int(versao)}'))


def preparar_banco(caminho, metadata, pasta_backup, logger=None, migracoes=None):
    """Deixa o banco em `caminho` igual ao que esta versão do sistema espera. Devolve um resumo."""
    log = logger or logging.getLogger(__name__)
    migracoes = MIGRACOES if migracoes is None else migracoes
    engine = create_engine(f'sqlite:///{caminho}')
    resumo = {'acao': 'nada', 'backup': None, 'colunas': [], 'passos': []}
    try:
        tabelas = set(inspect(engine).get_table_names()) - {'sqlite_sequence'}

        # Instalação nova: nada a perder, nada a copiar.
        if not tabelas:
            metadata.create_all(engine)
            _gravar_versao(engine, len(migracoes))
            log.info('Banco novo criado com %d tabelas.', len(metadata.sorted_tables))
            resumo['acao'] = 'criado'
            return resumo

        # Tabelas novas não ameaçam dados existentes: criam-se direto.
        metadata.create_all(engine)

        colunas = _colunas_que_faltam(engine, metadata)
        versao = _versao(engine)
        passos = list(enumerate(migracoes))[versao:]
        if not colunas and not passos:
            return resumo

        resumo['backup'] = _fazer_backup(caminho, pasta_backup)
        log.info('Atualização do banco: cópia de segurança em %s', resumo['backup'])
        try:
            for tabela, coluna in colunas:
                tipo = coluna.type.compile(dialect=engine.dialect)
                with engine.begin() as con:
                    con.execute(text(f'ALTER TABLE "{tabela.name}" ADD COLUMN "{coluna.name}" {tipo}'))
                resumo['colunas'].append(f'{tabela.name}.{coluna.name}')
                log.info('Coluna acrescentada: %s.%s', tabela.name, coluna.name)
            for indice, (descricao, funcao) in passos:
                with engine.begin() as con:
                    funcao(con)
                _gravar_versao(engine, indice + 1)
                resumo['passos'].append(descricao)
                log.info('Migração aplicada: %s', descricao)
        except Exception as erro:
            engine.dispose()
            _restaurar_backup(caminho, resumo['backup'])
            log.exception('Falha ao atualizar o banco; cópia de segurança devolvida.')
            raise ErroAtualizacaoBanco(
                'Não foi possível atualizar o banco de dados para esta versão. Seus dados foram mantidos '
                f'como estavam (cópia em {resumo["backup"]}). Detalhe: {erro}'
            ) from erro
        resumo['acao'] = 'atualizado'
        return resumo
    finally:
        engine.dispose()
