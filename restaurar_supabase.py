"""Restaura os dados do tenant do Supabase para um SQLite local vazio."""

import argparse
import re
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import requests

from sync_supabase import get_access_token, get_sync_configuration


BASE_DIR = Path(__file__).resolve().parent
SQLITE_PATH = BASE_DIR / "patrimonio_ti.db"
RESTORE_TABLES = (
    "ativos",
    "configuracoes_sistema",
    "usuarios",
    "sessoes_uso",
    "historico",
    "problemas",
    "problema_andamentos",
    "problema_pecas",
    "agendamentos",
    "almox_enderecos",
    "almox_fornecedores",
    "almox_produtos",
    "almox_produto_codigos",
    "almox_movimentacoes",
    "almox_recebimentos",
    "almox_recebimento_itens",
    "almox_inventarios",
    "almox_inventario_itens",
)

TABLE_COLUMNS = {
    "ativos": "id, numero_carrinho, tipo, modelo, numero_serie, data_compra, status, localizacao, observacoes, data_cadastro",
    "configuracoes_sistema": "chave, valor",
    "usuarios": "source_id, username, password, perm_movimentacao, perm_cadastro, perm_config, perm_kiosk, perm_chamados, perm_ajuda, perm_almoxarifado, last_login",
    "sessoes_uso": "source_id, turma, professor, programa, data_inicio, quantidade_notebooks, observacoes, previsao_devolucao, usuario_movimentacao",
    "historico": "source_id, id_etiqueta, acao, usuario_movimentacao, responsavel, data, obs",
    "problemas": "source_id, ativo_id, tipo_problema, descricao, data_registro, responsavel, status, prioridade, categoria, parecer_tecnico, local_incidente, data_resolucao, tecnico, data_inicio",
    "problema_andamentos": "source_id, problema_source_id, tipo, texto, usuario, data",
    "problema_pecas": "source_id, problema_source_id, produto_source_id, descricao, quantidade, custo_unitario, usuario, data",
    "agendamentos": "source_id, solicitante, data_uso, periodo, quantidade, finalidade, itens_reservados, horario_retirada, horario_devolucao, data_devolucao, status, data_criacao, registrado_por, codigo_reserva",
    "almox_enderecos": "source_id, codigo, deposito, corredor, prateleira, nivel, posicao, descricao, ativo",
    "almox_fornecedores": "source_id, nome, documento, contato, telefone, email, observacao, ativo",
    "almox_recebimentos": "source_id, codigo, fornecedor_source_id, documento, status, criado_por, criado_em, concluido_por, concluido_em, observacao",
    "almox_recebimento_itens": "source_id, recebimento_source_id, produto_source_id, quantidade_nota, quantidade_conferida, endereco_source_id",
    "almox_produtos": "source_id, sku, nome, categoria, quantidade_atual, estoque_minimo, custo_unitario, unidade, codigo_barras, marca, fornecedor, descricao, estoque_maximo, ativo, endereco_source_id",
    "almox_produto_codigos": "source_id, produto_source_id, codigo, origem, fornecedor, criado_por, criado_em",
    "almox_movimentacoes": "source_id, produto_source_id, tipo, quantidade, usuario, destino_id, data_movimentacao, observacao, motivo, documento, setor",
    "almox_inventarios": "source_id, codigo, descricao, escopo_tipo, escopo_valor, cega, status, criado_por, criado_em, concluido_por, concluido_em, observacao",
    "almox_inventario_itens": "source_id, inventario_source_id, produto_source_id, quantidade_sistema, quantidade_contada, contado_por, contado_em, ajuste, observacao",
}

# Coluna de ordenacao de cada tabela na nuvem. A de configuracoes nao tem "id"
# (a chave primaria e colegio_id + chave): pedir order=id faria o Supabase responder
# HTTP 400 e a restauracao inteira falharia.
RESTORE_ORDER = {"configuracoes_sistema": "chave.asc"}
DEFAULT_ORDER = "id.asc"

LOCAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS notebooks (
    id TEXT PRIMARY KEY, numero_carrinho INTEGER UNIQUE, tipo TEXT NOT NULL DEFAULT 'Notebook',
    modelo TEXT, numero_serie TEXT, data_compra TEXT, status TEXT NOT NULL DEFAULT 'Disponível',
    localizacao TEXT, observacoes TEXT, data_cadastro TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS configuracoes_sistema (chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS sessoes_uso (
    id INTEGER PRIMARY KEY AUTOINCREMENT, turma TEXT, professor TEXT, programa TEXT,
    data_inicio TEXT NOT NULL, quantidade_notebooks INTEGER, observacoes TEXT,
    previsao_devolucao TEXT, usuario_movimentacao TEXT
);
CREATE TABLE IF NOT EXISTS problemas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, notebook_id TEXT REFERENCES notebooks(id) ON DELETE CASCADE,
    tipo_problema TEXT, descricao TEXT, data_registro TEXT NOT NULL, responsavel TEXT, status TEXT,
    prioridade TEXT NOT NULL DEFAULT 'Normal', categoria TEXT NOT NULL DEFAULT 'Hardware',
    parecer_tecnico TEXT, local_incidente TEXT NOT NULL DEFAULT 'NÃO INFORMADO', data_resolucao TEXT,
    tecnico TEXT, data_inicio TEXT
);
CREATE TABLE IF NOT EXISTS problema_andamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, problema_id INTEGER NOT NULL REFERENCES problemas(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL DEFAULT 'Nota', texto TEXT, usuario TEXT, data TEXT
);
CREATE TABLE IF NOT EXISTS problema_pecas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, problema_id INTEGER NOT NULL REFERENCES problemas(id) ON DELETE CASCADE,
    produto_id INTEGER, descricao TEXT NOT NULL, quantidade INTEGER NOT NULL DEFAULT 1, custo_unitario REAL, usuario TEXT, data TEXT
);
CREATE TABLE IF NOT EXISTS historico (
    id INTEGER PRIMARY KEY AUTOINCREMENT, id_etiqueta TEXT, acao TEXT, usuario_movimentacao TEXT,
    responsavel TEXT NOT NULL DEFAULT '-', data TEXT NOT NULL, obs TEXT
);
CREATE TABLE IF NOT EXISTS agendamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, solicitante TEXT, data_uso TEXT, periodo TEXT, quantidade INTEGER,
    finalidade TEXT, itens_reservados TEXT, horario_retirada TEXT, horario_devolucao TEXT, data_devolucao TEXT,
    status TEXT NOT NULL DEFAULT 'Agendado', data_criacao TEXT NOT NULL, registrado_por TEXT, codigo_reserva TEXT
);
CREATE TABLE IF NOT EXISTS almox_enderecos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT NOT NULL UNIQUE, deposito TEXT, corredor TEXT,
    prateleira TEXT, nivel TEXT, posicao TEXT, descricao TEXT, ativo INTEGER
);
CREATE TABLE IF NOT EXISTS almox_fornecedores (
    id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL UNIQUE, documento TEXT, contato TEXT, telefone TEXT,
    email TEXT, observacao TEXT, ativo INTEGER
);
CREATE TABLE IF NOT EXISTS almox_produtos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL UNIQUE, nome TEXT NOT NULL, categoria TEXT,
    quantidade_atual INTEGER NOT NULL DEFAULT 0, estoque_minimo INTEGER NOT NULL DEFAULT 5,
    custo_unitario REAL NOT NULL DEFAULT 0, unidade TEXT, codigo_barras TEXT, marca TEXT, fornecedor TEXT,
    descricao TEXT, estoque_maximo INTEGER, ativo INTEGER, endereco_id INTEGER REFERENCES almox_enderecos(id)
);
CREATE TABLE IF NOT EXISTS almox_produto_codigos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, produto_id INTEGER NOT NULL REFERENCES almox_produtos(id),
    codigo TEXT NOT NULL UNIQUE, origem TEXT NOT NULL DEFAULT 'FABRICANTE', fornecedor TEXT, criado_por TEXT, criado_em TEXT
);
CREATE TABLE IF NOT EXISTS almox_movimentacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, produto_id INTEGER NOT NULL REFERENCES almox_produtos(id),
    tipo TEXT NOT NULL, quantidade INTEGER NOT NULL, usuario TEXT, destino_id TEXT,
    data_movimentacao TEXT NOT NULL, observacao TEXT, motivo TEXT, documento TEXT, setor TEXT
);
CREATE TABLE IF NOT EXISTS almox_recebimentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT NOT NULL UNIQUE, fornecedor_id INTEGER REFERENCES almox_fornecedores(id),
    documento TEXT, status TEXT NOT NULL DEFAULT 'Aberto', criado_por TEXT, criado_em TEXT, concluido_por TEXT, concluido_em TEXT, observacao TEXT
);
CREATE TABLE IF NOT EXISTS almox_recebimento_itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT, recebimento_id INTEGER NOT NULL REFERENCES almox_recebimentos(id),
    produto_id INTEGER NOT NULL REFERENCES almox_produtos(id), quantidade_nota INTEGER, quantidade_conferida INTEGER DEFAULT 0,
    endereco_id INTEGER REFERENCES almox_enderecos(id), UNIQUE (recebimento_id, produto_id)
);
CREATE TABLE IF NOT EXISTS almox_inventarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT NOT NULL UNIQUE, descricao TEXT, escopo_tipo TEXT, escopo_valor TEXT,
    cega INTEGER, status TEXT, criado_por TEXT, criado_em TEXT, concluido_por TEXT, concluido_em TEXT, observacao TEXT
);
CREATE TABLE IF NOT EXISTS almox_inventario_itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT, inventario_id INTEGER NOT NULL REFERENCES almox_inventarios(id),
    produto_id INTEGER NOT NULL REFERENCES almox_produtos(id), quantidade_sistema INTEGER, quantidade_contada INTEGER,
    contado_por TEXT, contado_em TEXT, ajuste INTEGER, observacao TEXT, UNIQUE (inventario_id, produto_id)
);
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
    perm_movimentacao INTEGER NOT NULL DEFAULT 0, perm_cadastro INTEGER NOT NULL DEFAULT 0,
    perm_config INTEGER NOT NULL DEFAULT 0, perm_kiosk INTEGER NOT NULL DEFAULT 0,
    perm_chamados INTEGER NOT NULL DEFAULT 0, perm_ajuda INTEGER NOT NULL DEFAULT 0,
    perm_almoxarifado INTEGER NOT NULL DEFAULT 0, last_login TEXT
);
"""


def _count_from_content_range(content_range):
    match = re.search(r"/(\d+)$", content_range or "")
    if not match:
        raise RuntimeError("O Supabase não informou a contagem da tabela.")
    return int(match.group(1))


def get_cloud_counts(request_head=requests.head):
    configuration = get_sync_configuration()
    token = get_access_token()
    headers = {
        "apikey": configuration["anon_key"],
        "Authorization": f"Bearer {token}",
        "Prefer": "count=exact",
    }
    counts = {}
    for table in RESTORE_TABLES:
        response = request_head(
            f"{configuration['url']}/rest/v1/{table}",
            params={"select": "*"},
            headers=headers,
            timeout=20,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Não foi possível consultar {table}: HTTP {response.status_code}")
        counts[table] = _count_from_content_range(response.headers.get("content-range"))
    return counts


def get_cloud_rows(request_get=requests.get):
    configuration = get_sync_configuration()
    token = get_access_token()
    headers = {
        "apikey": configuration["anon_key"],
        "Authorization": f"Bearer {token}",
    }
    rows = {}
    for table in RESTORE_TABLES:
        response = request_get(
            f"{configuration['url']}/rest/v1/{table}",
            params={"select": TABLE_COLUMNS[table], "order": RESTORE_ORDER.get(table, DEFAULT_ORDER)},
            headers=headers,
            timeout=30,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Não foi possível baixar {table}: HTTP {response.status_code}")
        rows[table] = response.json()
    return rows


def local_database_has_operational_data(database_path=SQLITE_PATH):
    if not database_path.exists():
        return False
    connection = sqlite3.connect(database_path)
    try:
        for table in ("notebooks", "sessoes_uso", "historico", "problemas", "problema_andamentos", "problema_pecas", "agendamentos", "almox_enderecos", "almox_produtos", "almox_produto_codigos", "almox_movimentacoes", "almox_inventarios", "almox_recebimentos", "almox_fornecedores", "usuarios"):
            try:
                if connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    return True
            except sqlite3.OperationalError:
                continue
    finally:
        connection.close()
    return False


def create_restore_backup(database_path=SQLITE_PATH):
    backup_dir = BASE_DIR / "backups"
    backup_dir.mkdir(exist_ok=True)
    backup_path = backup_dir / f"antes_restauracao_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    shutil.copy2(database_path, backup_path)
    return backup_path


def restore_to_sqlite(rows, database_path=SQLITE_PATH):
    if local_database_has_operational_data(database_path):
        raise RuntimeError("O SQLite local possui dados. A restauração só é permitida em um banco vazio.")

    connection = sqlite3.connect(database_path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(LOCAL_SCHEMA)
        connection.executemany(
            "INSERT INTO notebooks (id, numero_carrinho, tipo, modelo, numero_serie, data_compra, status, localizacao, observacoes, data_cadastro) VALUES (:id, :numero_carrinho, :tipo, :modelo, :numero_serie, :data_compra, :status, :localizacao, :observacoes, :data_cadastro)",
            rows["ativos"],
        )
        connection.executemany(
            "INSERT OR REPLACE INTO configuracoes_sistema (chave, valor) VALUES (:chave, :valor)",
            rows["configuracoes_sistema"],
        )
        if "usuarios" in rows:
            connection.executemany(
                "INSERT INTO usuarios (id, username, password, perm_movimentacao, perm_cadastro, perm_config, perm_kiosk, perm_chamados, perm_ajuda, perm_almoxarifado, last_login) VALUES (CAST(:source_id AS INTEGER), :username, :password, CAST(:perm_movimentacao AS INTEGER), CAST(:perm_cadastro AS INTEGER), CAST(:perm_config AS INTEGER), CAST(:perm_kiosk AS INTEGER), CAST(:perm_chamados AS INTEGER), CAST(:perm_ajuda AS INTEGER), CAST(:perm_almoxarifado AS INTEGER), :last_login)",
                rows["usuarios"],
            )
        connection.executemany(
            "INSERT INTO sessoes_uso (id, turma, professor, programa, data_inicio, quantidade_notebooks, observacoes, previsao_devolucao, usuario_movimentacao) VALUES (CAST(:source_id AS INTEGER), :turma, :professor, :programa, :data_inicio, :quantidade_notebooks, :observacoes, :previsao_devolucao, :usuario_movimentacao)",
            rows["sessoes_uso"],
        )
        connection.executemany(
            "INSERT INTO historico (id, id_etiqueta, acao, usuario_movimentacao, responsavel, data, obs) VALUES (CAST(:source_id AS INTEGER), :id_etiqueta, :acao, :usuario_movimentacao, :responsavel, :data, :obs)",
            rows["historico"],
        )
        for linha in rows["problemas"]:   # nuvem antiga sem as colunas novas: chamado sem tecnico
            linha.setdefault("tecnico", None)
            linha.setdefault("data_inicio", None)
        connection.executemany(
            "INSERT INTO problemas (id, notebook_id, tipo_problema, descricao, data_registro, responsavel, status, prioridade, categoria, parecer_tecnico, local_incidente, data_resolucao, tecnico, data_inicio) VALUES (CAST(:source_id AS INTEGER), :ativo_id, :tipo_problema, :descricao, :data_registro, :responsavel, :status, :prioridade, :categoria, :parecer_tecnico, :local_incidente, :data_resolucao, :tecnico, :data_inicio)",
            rows["problemas"],
        )
        connection.executemany(
            "INSERT INTO problema_andamentos (id, problema_id, tipo, texto, usuario, data) VALUES (CAST(:source_id AS INTEGER), CAST(:problema_source_id AS INTEGER), :tipo, :texto, :usuario, :data)",
            rows["problema_andamentos"],
        )
        connection.executemany(
            "INSERT INTO problema_pecas (id, problema_id, produto_id, descricao, quantidade, custo_unitario, usuario, data) VALUES (CAST(:source_id AS INTEGER), CAST(:problema_source_id AS INTEGER), CAST(:produto_source_id AS INTEGER), :descricao, :quantidade, :custo_unitario, :usuario, :data)",
            rows["problema_pecas"],
        )
        for linha in rows["agendamentos"]:   # nuvem antiga sem a coluna nova: reserva vale no mesmo dia
            linha.setdefault("data_devolucao", None)
        connection.executemany(
            "INSERT INTO agendamentos (id, solicitante, data_uso, periodo, quantidade, finalidade, itens_reservados, horario_retirada, horario_devolucao, data_devolucao, status, data_criacao, registrado_por, codigo_reserva) VALUES (CAST(:source_id AS INTEGER), :solicitante, :data_uso, :periodo, :quantidade, :finalidade, :itens_reservados, :horario_retirada, :horario_devolucao, :data_devolucao, :status, :data_criacao, :registrado_por, :codigo_reserva)",
            rows["agendamentos"],
        )
        connection.executemany(
            "INSERT INTO almox_enderecos (id, codigo, deposito, corredor, prateleira, nivel, posicao, descricao, ativo) VALUES (CAST(:source_id AS INTEGER), :codigo, :deposito, :corredor, :prateleira, :nivel, :posicao, :descricao, :ativo)",
            rows["almox_enderecos"],
        )
        connection.executemany(
            "INSERT INTO almox_fornecedores (id, nome, documento, contato, telefone, email, observacao, ativo) VALUES (CAST(:source_id AS INTEGER), :nome, :documento, :contato, :telefone, :email, :observacao, :ativo)",
            rows["almox_fornecedores"],
        )
        connection.executemany(
            "INSERT INTO almox_produtos (id, sku, nome, categoria, quantidade_atual, estoque_minimo, custo_unitario, unidade, codigo_barras, marca, fornecedor, descricao, estoque_maximo, ativo, endereco_id) VALUES (CAST(:source_id AS INTEGER), :sku, :nome, :categoria, :quantidade_atual, :estoque_minimo, :custo_unitario, :unidade, :codigo_barras, :marca, :fornecedor, :descricao, :estoque_maximo, :ativo, CAST(:endereco_source_id AS INTEGER))",
            rows["almox_produtos"],
        )
        connection.executemany(
            "INSERT INTO almox_produto_codigos (id, produto_id, codigo, origem, fornecedor, criado_por, criado_em) VALUES (CAST(:source_id AS INTEGER), CAST(:produto_source_id AS INTEGER), :codigo, :origem, :fornecedor, :criado_por, :criado_em)",
            rows["almox_produto_codigos"],
        )
        connection.executemany(
            "INSERT INTO almox_movimentacoes (id, produto_id, tipo, quantidade, usuario, destino_id, data_movimentacao, observacao, motivo, documento, setor) VALUES (CAST(:source_id AS INTEGER), CAST(:produto_source_id AS INTEGER), :tipo, :quantidade, :usuario, :destino_id, :data_movimentacao, :observacao, :motivo, :documento, :setor)",
            rows["almox_movimentacoes"],
        )
        connection.executemany(
            "INSERT INTO almox_recebimentos (id, codigo, fornecedor_id, documento, status, criado_por, criado_em, concluido_por, concluido_em, observacao) VALUES (CAST(:source_id AS INTEGER), :codigo, CAST(:fornecedor_source_id AS INTEGER), :documento, :status, :criado_por, :criado_em, :concluido_por, :concluido_em, :observacao)",
            rows["almox_recebimentos"],
        )
        connection.executemany(
            "INSERT INTO almox_recebimento_itens (id, recebimento_id, produto_id, quantidade_nota, quantidade_conferida, endereco_id) VALUES (CAST(:source_id AS INTEGER), CAST(:recebimento_source_id AS INTEGER), CAST(:produto_source_id AS INTEGER), :quantidade_nota, :quantidade_conferida, CAST(:endereco_source_id AS INTEGER))",
            rows["almox_recebimento_itens"],
        )
        connection.executemany(
            "INSERT INTO almox_inventarios (id, codigo, descricao, escopo_tipo, escopo_valor, cega, status, criado_por, criado_em, concluido_por, concluido_em, observacao) VALUES (CAST(:source_id AS INTEGER), :codigo, :descricao, :escopo_tipo, :escopo_valor, :cega, :status, :criado_por, :criado_em, :concluido_por, :concluido_em, :observacao)",
            rows["almox_inventarios"],
        )
        connection.executemany(
            "INSERT INTO almox_inventario_itens (id, inventario_id, produto_id, quantidade_sistema, quantidade_contada, contado_por, contado_em, ajuste, observacao) VALUES (CAST(:source_id AS INTEGER), CAST(:inventario_source_id AS INTEGER), CAST(:produto_source_id AS INTEGER), :quantidade_sistema, :quantidade_contada, :contado_por, :contado_em, :ajuste, :observacao)",
            rows["almox_inventario_itens"],
        )
        connection.commit()
    finally:
        connection.close()


def apply_restore():
    if local_database_has_operational_data():
        backup_path = create_restore_backup()
        raise RuntimeError(f"Restauração cancelada: o banco local não está vazio. Backup criado em {backup_path.name}.")
    rows = get_cloud_rows()
    restore_to_sqlite(rows)
    return {table: len(records) for table, records in rows.items()}


def simulate_restore():
    counts = get_cloud_counts()
    print("Simulacao de restauracao concluida. Nenhum arquivo local foi alterado.")
    for table in RESTORE_TABLES:
        print(f"{table}: {counts[table]}")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Restaura em um SQLite local vazio.")
    arguments = parser.parse_args()
    try:
        if arguments.apply:
            counts = apply_restore()
            print("Restauração concluída.")
            for table in RESTORE_TABLES:
                print(f"{table}: {counts[table]}")
        else:
            simulate_restore()
    except Exception as error:
        print(f"Falha na simulacao de restauracao: {error}", file=sys.stderr)
        sys.exit(1)