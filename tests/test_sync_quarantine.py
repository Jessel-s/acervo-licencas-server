"""Fila que nao trava: um evento recusado pela nuvem nao pode parar o backup inteiro."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sync_supabase
from sync_queue import MAX_FALHAS_ANTES_DA_QUARENTENA, SyncQueue


class Resposta:
    def __init__(self, status, corpo):
        self.status_code = status
        self._corpo = corpo

    def json(self):
        return self._corpo


def nuvem_falsa(regra):
    """regra(lote) -> (status, corpo). Registra cada chamada em .chamadas."""
    chamadas = []

    def post(url, json=None, headers=None, timeout=None):
        lote = json["events"]
        chamadas.append([e["entity_id"] for e in lote])
        status, corpo = regra(lote)
        return Resposta(status, corpo)

    post.chamadas = chamadas
    return post


def aceita_tudo(lote):
    return 200, {"ok": True, "processed": len(lote)}


class FilaSemTravarTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = str(Path(self.pasta.name) / "fila.db")
        self.fila = SyncQueue(self.caminho)
        patches = [
            mock.patch.object(sync_supabase, "get_sync_configuration",
                              return_value={"url": "https://x.test", "anon_key": "k"}),
            mock.patch.object(sync_supabase, "get_access_token", return_value="t"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.pasta.cleanup)
        self.addCleanup(self.fila.close)

    def enfileirar(self, *ids):
        for i in ids:
            self.fila.enqueue("ativo", i, "upsert", {"id": i, "colegio_id": "c"})

    def rodar(self, regra):
        post = nuvem_falsa(regra)
        with mock.patch.object(sync_supabase.requests, "post", post):
            try:
                return sync_supabase.sync_with_edge_function(self.fila), post
            except RuntimeError as erro:
                return erro, post

    def restantes(self):
        return [e["entity_id"] for e in self.fila.pending()]

    def test_evento_ruim_nao_trava_os_bons(self):
        self.enfileirar("A", "RUIM", "B")

        def regra(lote):
            if any(e["entity_id"] == "RUIM" for e in lote):
                return 400, {"ok": False, "mensagem": "dado invalido"}
            return aceita_tudo(lote)

        resultado, _ = self.rodar(regra)
        self.assertEqual(resultado, (3, 2))
        self.assertEqual(self.restantes(), ["RUIM"])  # os bons sairam; o ruim espera
        self.assertEqual(self.fila.quarantine_count(), 0)

    def test_evento_ruim_vai_para_a_quarentena_apos_o_limite_sem_apagar(self):
        self.enfileirar("A", "RUIM")
        regra = lambda lote: (400, {"mensagem": "duplicado"}) if any(e["entity_id"] == "RUIM" for e in lote) else aceita_tudo(lote)

        for _ in range(MAX_FALHAS_ANTES_DA_QUARENTENA):
            self.rodar(regra)

        self.assertEqual(self.restantes(), [])
        self.assertEqual(self.fila.quarantine_count(), 1)
        item = self.fila.quarantine_items()[0]
        self.assertEqual((item["entity_id"], item["motivo"]), ("RUIM", "duplicado"))

    def test_quarentena_pode_voltar_para_a_fila(self):
        self.enfileirar("RUIM")
        regra = lambda lote: (400, {"mensagem": "x"})
        for _ in range(MAX_FALHAS_ANTES_DA_QUARENTENA):
            self.rodar(regra)
        self.assertEqual(self.fila.quarantine_count(), 1)

        self.assertEqual(self.fila.requeue_quarantine(), 1)
        self.assertEqual(self.fila.quarantine_count(), 0)
        self.assertEqual(self.restantes(), ["RUIM"])
        resultado, _ = self.rodar(aceita_tudo)
        self.assertEqual(resultado, (1, 1))

    def test_versao_nova_do_mesmo_registro_substitui_a_da_quarentena(self):
        self.enfileirar("RUIM")
        for _ in range(MAX_FALHAS_ANTES_DA_QUARENTENA):
            self.rodar(lambda lote: (400, {"mensagem": "x"}))
        self.assertEqual(self.fila.quarantine_count(), 1)

        self.enfileirar("RUIM")  # o sistema gravou o registro de novo
        self.assertEqual(self.fila.quarantine_count(), 0)
        self.assertEqual(self.restantes(), ["RUIM"])

    def test_sem_internet_nao_conta_falha_nem_gera_quarentena(self):
        self.enfileirar("A", "B")

        def post(*args, **kwargs):
            raise sync_supabase.requests.ConnectionError("sem rede")

        with mock.patch.object(sync_supabase.requests, "post", post):
            for _ in range(MAX_FALHAS_ANTES_DA_QUARENTENA + 2):
                with self.assertRaises(sync_supabase.requests.ConnectionError):
                    sync_supabase.sync_with_edge_function(self.fila)

        self.assertEqual(self.restantes(), ["A", "B"])
        self.assertEqual(self.fila.quarantine_count(), 0)

    def test_licenca_ou_sessao_invalida_para_tudo_sem_quarentena(self):
        self.enfileirar("A", "B")
        for status in (401, 403):
            for _ in range(MAX_FALHAS_ANTES_DA_QUARENTENA + 1):
                resultado, _ = self.rodar(lambda lote, s=status: (s, {"mensagem": "Licenca deste dispositivo invalida"}))
                self.assertIsInstance(resultado, RuntimeError)
        self.assertEqual(self.restantes(), ["A", "B"])
        self.assertEqual(self.fila.quarantine_count(), 0)

    def test_nuvem_instavel_com_500_em_tudo_nao_pune_ninguem(self):
        self.enfileirar("A", "B", "C")
        for _ in range(MAX_FALHAS_ANTES_DA_QUARENTENA + 2):
            resultado, _ = self.rodar(lambda lote: (500, {"mensagem": "Falha ao processar sincronizacao"}))
            self.assertIsInstance(resultado, RuntimeError)
        self.assertEqual(self.restantes(), ["A", "B", "C"])
        self.assertEqual(self.fila.quarantine_count(), 0)

    def test_500_so_conta_quando_outros_eventos_foram_aceitos_na_mesma_passada(self):
        # No uso normal chegam eventos novos a cada ciclo; eles provam que a nuvem esta de pe.
        self.enfileirar("RUIM")
        regra = lambda lote: (500, {"mensagem": "erro"}) if any(e["entity_id"] == "RUIM" for e in lote) else aceita_tudo(lote)
        for ciclo in range(MAX_FALHAS_ANTES_DA_QUARENTENA):
            self.enfileirar(f"BOM{ciclo}")
            self.rodar(regra)
        self.assertEqual(self.restantes(), [])
        self.assertEqual(self.fila.quarantine_count(), 1)
        self.assertEqual(self.fila.quarantine_items()[0]["entity_id"], "RUIM")

    def test_lote_bom_continua_sendo_enviado_de_uma_vez(self):
        self.enfileirar("A", "B", "C")
        resultado, post = self.rodar(aceita_tudo)
        self.assertEqual(resultado, (3, 3))
        self.assertEqual(len(post.chamadas), 1)  # um unico POST, sem reenvio individual
        self.assertEqual(self.restantes(), [])

    def test_banco_antigo_da_fila_e_atualizado_sem_perder_eventos(self):
        import sqlite3
        antigo = str(Path(self.pasta.name) / "antigo.db")
        c = sqlite3.connect(antigo)
        c.execute("""CREATE TABLE sync_queue (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL, operation TEXT NOT NULL, payload TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE (entity_type, entity_id))""")
        c.execute("INSERT INTO sync_queue (entity_type, entity_id, operation, payload) VALUES ('ativo','X','upsert','{\"id\": \"X\"}')")
        c.commit()
        c.close()

        fila = SyncQueue(antigo)
        try:
            self.assertEqual([e["entity_id"] for e in fila.pending()], ["X"])
            self.assertEqual(fila.quarantine_count(), 0)
        finally:
            fila.close()


if __name__ == "__main__":
    unittest.main()
