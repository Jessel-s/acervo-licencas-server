"""Configuracoes do sistema entram no backup automatico (menos as que sao so deste PC)."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import backfill_supabase
import sync_supabase
from sync_queue import CONFIGURACOES_LOCAIS, SyncQueue, enqueue_config


class ConfigBackupTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.fila = str(Path(self.pasta.name) / "fila.db")
        patcher = mock.patch.dict("os.environ", {"COLEGIO_ID": "cliente-1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def eventos(self):
        q = SyncQueue(self.fila)
        try:
            return q.pending()
        finally:
            q.close()

    def test_configuracao_vira_upsert_por_cliente_e_chave(self):
        enqueue_config("totem_fixado", "1", self.fila)
        (e,) = self.eventos()
        self.assertEqual((e["entity_type"], e["entity_id"], e["operation"]), ("configuracao", "totem_fixado", "upsert"))
        self.assertEqual(e["payload"], {"colegio_id": "cliente-1", "chave": "totem_fixado", "valor": "1"})

    def test_mudar_o_valor_substitui_o_evento_pendente(self):
        enqueue_config("totem_fixado", "1", self.fila)
        enqueue_config("totem_fixado", "0", self.fila)
        (e,) = self.eventos()
        self.assertEqual(e["payload"]["valor"], "0")

    def test_porta_da_fechadura_nunca_vai_para_o_backup(self):
        self.assertIn("porta_serial_iot", CONFIGURACOES_LOCAIS)
        enqueue_config("porta_serial_iot", "COM5", self.fila)
        self.assertEqual(self.eventos(), [])

    def test_configuracao_e_enviada_depois_dos_demais_dados(self):
        ordem = sync_supabase._ordered_events([
            {"entity_type": "configuracao", "operation": "upsert"},
            {"entity_type": "ativo", "operation": "upsert"},
        ])
        self.assertEqual([e["entity_type"] for e in ordem], ["ativo", "configuracao"])

    def test_backfill_le_configuracoes_sem_coluna_id(self):
        banco = Path(self.pasta.name) / "local.db"
        c = sqlite3.connect(banco)
        c.execute("CREATE TABLE configuracoes_sistema (chave TEXT PRIMARY KEY, valor TEXT)")
        c.executemany("INSERT INTO configuracoes_sistema VALUES (?, ?)",
                      [("totem_fixado", "0"), ("email_cupom_ativo", "1"), ("porta_serial_iot", "COM3")])
        c.commit()
        c.close()
        conn = backfill_supabase.abrir_somente_leitura(banco)
        try:
            linhas = backfill_supabase.ler_linhas(conn, "configuracoes_sistema")
        finally:
            conn.close()
        self.assertEqual([l.chave for l in linhas], ["email_cupom_ativo", "porta_serial_iot", "totem_fixado"])

        (rotulo, tabela, enfileirar) = [e for e in backfill_supabase.ENTIDADES if e[0] == "configuracao"][0]
        for linha in linhas:
            enfileirar(linha, queue_path=self.fila)
        self.assertEqual(sorted(e["entity_id"] for e in self.eventos()), ["email_cupom_ativo", "totem_fixado"])


if __name__ == "__main__":
    unittest.main()
