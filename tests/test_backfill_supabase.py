import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import backfill_supabase
from sync_queue import SyncQueue, enqueue_asset_removed

SCHEMA = """
CREATE TABLE notebooks (id TEXT PRIMARY KEY, numero_carrinho INTEGER, modelo TEXT, numero_serie TEXT,
    data_compra TEXT, status TEXT, localizacao TEXT, observacoes TEXT, data_cadastro TEXT, tipo TEXT);
CREATE TABLE historico (id INTEGER PRIMARY KEY, id_etiqueta TEXT, acao TEXT, usuario_movimentacao TEXT,
    data TEXT, obs TEXT, responsavel TEXT);
CREATE TABLE sessoes_uso (id INTEGER PRIMARY KEY, turma TEXT, professor TEXT, programa TEXT, data_inicio TEXT,
    quantidade_notebooks INTEGER, observacoes TEXT, previsao_devolucao TEXT, usuario_movimentacao TEXT);
CREATE TABLE agendamentos (id INTEGER PRIMARY KEY, solicitante TEXT, data_uso TEXT, periodo TEXT, quantidade INTEGER,
    finalidade TEXT, itens_reservados TEXT, horario_retirada TEXT, horario_devolucao TEXT, status TEXT,
    data_criacao TEXT, registrado_por TEXT, codigo_reserva TEXT);
CREATE TABLE problemas (id INTEGER PRIMARY KEY, notebook_id TEXT, tipo_problema TEXT, descricao TEXT,
    data_registro TEXT, responsavel TEXT, status TEXT, prioridade TEXT, categoria TEXT, parecer_tecnico TEXT,
    local_incidente TEXT, data_resolucao TEXT, tecnico TEXT, data_inicio TEXT);
CREATE TABLE problema_andamentos (id INTEGER PRIMARY KEY, problema_id INTEGER, tipo TEXT, texto TEXT, usuario TEXT, data TEXT);
CREATE TABLE problema_pecas (id INTEGER PRIMARY KEY, problema_id INTEGER, produto_id INTEGER, descricao TEXT, quantidade INTEGER,
    custo_unitario REAL, usuario TEXT, data TEXT);
CREATE TABLE usuarios (id INTEGER PRIMARY KEY, username TEXT, password TEXT, perm_movimentacao INTEGER,
    perm_cadastro INTEGER, perm_config INTEGER, perm_kiosk INTEGER, perm_chamados INTEGER, perm_ajuda INTEGER,
    perm_almoxarifado INTEGER, last_login TEXT);
CREATE TABLE almox_enderecos (id INTEGER PRIMARY KEY, codigo TEXT, deposito TEXT, corredor TEXT, prateleira TEXT,
    nivel TEXT, posicao TEXT, descricao TEXT, ativo INTEGER);
CREATE TABLE almox_produtos (id INTEGER PRIMARY KEY, sku TEXT, nome TEXT, categoria TEXT, quantidade_atual INTEGER,
    estoque_minimo INTEGER, custo_unitario REAL, unidade TEXT, codigo_barras TEXT, marca TEXT, fornecedor TEXT,
    descricao TEXT, estoque_maximo INTEGER, ativo INTEGER, endereco_id INTEGER);
CREATE TABLE almox_fornecedores (id INTEGER PRIMARY KEY, nome TEXT, documento TEXT, contato TEXT, telefone TEXT, email TEXT,
    observacao TEXT, ativo INTEGER);
CREATE TABLE almox_recebimentos (id INTEGER PRIMARY KEY, codigo TEXT, fornecedor_id INTEGER, documento TEXT, status TEXT,
    criado_por TEXT, criado_em TEXT, concluido_por TEXT, concluido_em TEXT, observacao TEXT);
CREATE TABLE almox_recebimento_itens (id INTEGER PRIMARY KEY, recebimento_id INTEGER, produto_id INTEGER, quantidade_nota INTEGER,
    quantidade_conferida INTEGER, endereco_id INTEGER);
CREATE TABLE almox_produto_codigos (id INTEGER PRIMARY KEY, produto_id INTEGER, codigo TEXT, origem TEXT, fornecedor TEXT,
    criado_por TEXT, criado_em TEXT);
CREATE TABLE almox_inventarios (id INTEGER PRIMARY KEY, codigo TEXT, descricao TEXT, escopo_tipo TEXT, escopo_valor TEXT,
    cega INTEGER, status TEXT, criado_por TEXT, criado_em TEXT, concluido_por TEXT, concluido_em TEXT, observacao TEXT);
CREATE TABLE almox_inventario_itens (id INTEGER PRIMARY KEY, inventario_id INTEGER, produto_id INTEGER,
    quantidade_sistema INTEGER, quantidade_contada INTEGER, contado_por TEXT, contado_em TEXT, ajuste INTEGER, observacao TEXT);
CREATE TABLE almox_movimentacoes (id INTEGER PRIMARY KEY, produto_id INTEGER, tipo TEXT, quantidade INTEGER,
    usuario TEXT, destino_id TEXT, data_movimentacao TEXT, observacao TEXT, motivo TEXT, documento TEXT, setor TEXT);
CREATE TABLE configuracoes_sistema (chave TEXT PRIMARY KEY, valor TEXT);
"""


def criar_banco(path, numero_b=2, problema_ativo="A1"):
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO notebooks VALUES ('A1', 1, 'M', 'S', '', 'Disponivel', 'L', '', '', 'NOTEBOOK')")
    conn.execute("INSERT INTO notebooks VALUES ('A2', ?, 'M', 'S', '', 'Disponivel', 'L', '', '', 'NOTEBOOK')", (numero_b,))
    conn.execute("INSERT INTO historico VALUES (1, 'A1', 'Cadastro', 'u', '2026-01-01', 'o', '-')")
    conn.execute("INSERT INTO configuracoes_sistema VALUES ('totem_fixado', '0')")
    conn.execute("INSERT INTO usuarios VALUES (1, 'admin', 'hash', 1, 1, 1, 1, 1, 1, 1, NULL)")
    conn.execute("INSERT INTO problemas VALUES (1, ?, 't', 'd', '2026-01-01', 'r', 'Aberto', 'Alta', 'c', '', '', NULL, NULL, NULL)",
                 (problema_ativo,))
    conn.commit()
    conn.close()


class EnqueueAssetRemovedTests(unittest.TestCase):
    def test_marks_removed_and_frees_unique_number_without_delete(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, {"COLEGIO_ID": "colegio-1"}):
            queue_path = str(Path(directory) / "sync_queue.db")
            asset = SimpleNamespace(id="00005", numero_carrinho=5, tipo="NOTEBOOK", modelo="M", numero_serie="S",
                                    data_compra="", status="Disponivel", localizacao="L", observacoes="",
                                    data_cadastro="2026-01-01")
            enqueue_asset_removed(asset, queue_path=queue_path)
            queue = SyncQueue(queue_path)
            try:
                (event,) = queue.pending()
            finally:
                queue.close()
        self.assertEqual(event["operation"], "upsert")
        self.assertEqual(event["payload"]["status"], "Removido")
        self.assertIsNone(event["payload"]["numero_carrinho"])
        self.assertEqual(event["payload"]["colegio_id"], "colegio-1")


class BackfillTests(unittest.TestCase):
    def run_backfill(self, directory, *args, **db_kwargs):
        db_path = str(Path(directory) / "patrimonio_ti.db")
        queue_path = str(Path(directory) / "sync_queue.db")
        criar_banco(db_path, **db_kwargs)
        argv = ["--db", db_path, "--queue", queue_path, *args]
        with mock.patch.dict(os.environ, {"COLEGIO_ID": "colegio-1"}), \
                mock.patch.object(backfill_supabase, "BASE_DIR", Path(directory)), \
                mock.patch.object(backfill_supabase, "carregar_env", lambda: None):
            codigo = backfill_supabase.main(argv)
        return codigo, queue_path

    def pending(self, queue_path):
        if not Path(queue_path).exists():
            return []
        queue = SyncQueue(queue_path)
        try:
            return queue.pending()
        finally:
            queue.close()

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            codigo, queue_path = self.run_backfill(directory)
            self.assertEqual(codigo, 0)
            self.assertEqual(self.pending(queue_path), [])
            self.assertFalse((Path(directory) / "backups").exists())

    def test_apply_enqueues_everything_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            codigo, queue_path = self.run_backfill(directory, "--apply")
            self.assertEqual(codigo, 0)
            tipos = sorted(e["entity_type"] for e in self.pending(queue_path))
            self.assertEqual(tipos, ["ativo", "ativo", "configuracao", "historico", "problema", "usuario"])
            self.assertTrue(list((Path(directory) / "backups").glob("pre_backfill_*patrimonio_ti.db")))

    def test_apply_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            _, queue_path = self.run_backfill(directory, "--apply")
            with mock.patch.dict(os.environ, {"COLEGIO_ID": "colegio-1"}), \
                    mock.patch.object(backfill_supabase, "BASE_DIR", Path(directory)), \
                    mock.patch.object(backfill_supabase, "carregar_env", lambda: None):
                backfill_supabase.main(["--db", str(Path(directory) / "patrimonio_ti.db"), "--queue", queue_path, "--apply"])
            self.assertEqual(len(self.pending(queue_path)), 6)

    def test_sem_usuarios_skips_users(self):
        with tempfile.TemporaryDirectory() as directory:
            _, queue_path = self.run_backfill(directory, "--apply", "--sem-usuarios")
            self.assertNotIn("usuario", {e["entity_type"] for e in self.pending(queue_path)})

    def test_blocks_when_cloud_would_reject(self):
        with tempfile.TemporaryDirectory() as directory:
            codigo, queue_path = self.run_backfill(directory, "--apply", numero_b=1)
            self.assertEqual(codigo, 1)
            self.assertEqual(self.pending(queue_path), [])

    def test_orphan_issues_are_skipped_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            codigo, queue_path = self.run_backfill(directory, "--apply", problema_ativo="NAO-EXISTE")
            self.assertEqual(codigo, 0)
            self.assertNotIn("problema", {e["entity_type"] for e in self.pending(queue_path)})

    def test_orphan_issues_can_be_sent_with_empty_asset(self):
        with tempfile.TemporaryDirectory() as directory:
            codigo, queue_path = self.run_backfill(directory, "--apply", "--orfaos-como-nulo", problema_ativo="NAO-EXISTE")
            self.assertEqual(codigo, 0)
            (issue,) = [e for e in self.pending(queue_path) if e["entity_type"] == "problema"]
            self.assertIsNone(issue["payload"]["ativo_id"])

    def test_requires_colegio_id(self):
        with tempfile.TemporaryDirectory() as directory:
            criar_banco(str(Path(directory) / "patrimonio_ti.db"))
            env = {k: v for k, v in os.environ.items() if k != "COLEGIO_ID"}
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(backfill_supabase, "carregar_env", lambda: None):
                codigo = backfill_supabase.main(["--db", str(Path(directory) / "patrimonio_ti.db"),
                                                 "--queue", str(Path(directory) / "q.db")])
            self.assertEqual(codigo, 2)


if __name__ == "__main__":
    unittest.main()
