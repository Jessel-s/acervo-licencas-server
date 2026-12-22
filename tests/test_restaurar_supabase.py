import sqlite3
import tempfile
import unittest
from pathlib import Path

from unittest import mock

import restaurar_supabase
from restaurar_supabase import (
    RESTORE_TABLES,
    _count_from_content_range,
    get_cloud_rows,
    local_database_has_operational_data,
    restore_to_sqlite,
)


class RestoreSupabaseTests(unittest.TestCase):
    def test_parses_exact_count_from_supabase_header(self):
        self.assertEqual(_count_from_content_range("0-0/101"), 101)

    def test_rejects_missing_count_header(self):
        with self.assertRaises(RuntimeError):
            _count_from_content_range(None)

    def test_detects_operational_data_in_local_database(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "local.db"
            connection = sqlite3.connect(database_path)
            try:
                connection.execute("CREATE TABLE notebooks (id TEXT PRIMARY KEY)")
                connection.execute("INSERT INTO notebooks (id) VALUES ('AT-001')")
                connection.commit()
            finally:
                connection.close()

            self.assertTrue(local_database_has_operational_data(database_path))

    def test_recreates_missing_sqlite_schema_during_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "restored.db"
            rows = {"ativos": [], "configuracoes_sistema": [], "sessoes_uso": [], "historico": [], "problemas": [], "problema_andamentos": [], "problema_pecas": [], "agendamentos": [], "almox_enderecos": [], "almox_inventarios": [], "almox_inventario_itens": [], "almox_produto_codigos": [], "almox_fornecedores": [], "almox_recebimentos": [], "almox_recebimento_itens": [], "almox_produtos": [], "almox_movimentacoes": []}

            restore_to_sqlite(rows, database_path)

            connection = sqlite3.connect(database_path)
            try:
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            finally:
                connection.close()
            self.assertIn("notebooks", tables)
            self.assertIn("almox_movimentacoes", tables)

    def test_download_orders_each_table_by_a_column_that_exists(self):
        """Regressao: configuracoes_sistema nao tem coluna id; ordenar por id gerava HTTP 400
        e impedia a restauracao inteira."""
        colunas_com_id = set(RESTORE_TABLES) - {"configuracoes_sistema"}
        pedidos = []

        class Resposta:
            status_code = 200

            def __init__(self, linhas):
                self._linhas = linhas

            def json(self):
                return self._linhas

        def get_falso(url, params=None, headers=None, timeout=None):
            tabela = url.rsplit("/", 1)[-1]
            ordem = params["order"].split(".")[0]
            pedidos.append((tabela, params["order"]))
            existe = ordem == "id" if tabela in colunas_com_id else ordem == "chave"
            if not existe:
                resposta = Resposta([])
                resposta.status_code = 400
                return resposta
            return Resposta([])

        with mock.patch.object(restaurar_supabase, "get_sync_configuration",
                               return_value={"url": "https://x.supabase.co", "anon_key": "k"}), \
                mock.patch.object(restaurar_supabase, "get_access_token", return_value="t"):
            rows = get_cloud_rows(request_get=get_falso)

        self.assertEqual(set(rows), set(RESTORE_TABLES))
        self.assertIn(("configuracoes_sistema", "chave.asc"), pedidos)
        self.assertIn(("ativos", "id.asc"), pedidos)
