import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests

import email_cupom


class RespostaFalsa:
    def __init__(self, status=200, corpo=None):
        self.status_code = status
        self._corpo = corpo if corpo is not None else {}

    def json(self):
        return self._corpo


def agendamento(**extra):
    base = dict(
        codigo_reserva="ag000123",
        solicitante="Maria",
        finalidade="Sala 12",
        data_uso="2026-12-20",
        horario_retirada="09:00",
        horario_devolucao="10:30",
    )
    base.update(extra)
    return SimpleNamespace(**base)


ENV = {
    "SUPABASE_URL": "https://exemplo.supabase.co",
    "SUPABASE_ANON_KEY": "anon-teste",
    "COLEGIO_ID": "colegio-1",
    "PDV_SERIAL": "PDV-1",
    "PDV_CHAVE": "chave-1",
}


class EmailCupomTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.db = str(Path(self._dir.name) / "sync_queue.db")
        self._patch = mock.patch.dict(os.environ, ENV)
        self._patch.start()
        # evita que o .env real do projeto sobrescreva as variaveis de teste
        self._load = mock.patch("sync_supabase.load_dotenv", lambda *a, **k: None)
        self._load.start()

    def tearDown(self):
        self._load.stop()
        self._patch.stop()
        self._dir.cleanup()

    def test_validacao_de_email_e_nome(self):
        self.assertTrue(email_cupom.email_valido("maria@escola.com.br"))
        for ruim in ("", None, "maria", "a@b", "a b@c.com", "a@b.com, c@d.com", 'a"@b.com', "a@b.com>"):
            self.assertFalse(email_cupom.email_valido(ruim), ruim)
        self.assertEqual(email_cupom.limpar_nome('Colegio "X"\r\nBcc: a@b.com <x>'), "Colegio X Bcc: a@b.com x")
        self.assertEqual(len(email_cupom.limpar_nome("a" * 200)), 60)

    def test_payload_limita_ids_e_nao_leva_segredos(self):
        itens = [f"{i:05d}" for i in range(1, 31)]
        payload = email_cupom.montar_payload(agendamento(), itens, "Colegio Teste", "suporte@escola.com")
        self.assertEqual(payload["codigo"], "AG000123")
        self.assertEqual(payload["quantidade"], 30)
        self.assertEqual(payload["ids"], itens[:6])
        self.assertEqual(payload["outros"], 24)
        self.assertEqual(payload["data"], "20/12/2026")
        self.assertTrue(payload["qr_png_base64"])
        texto = json.dumps(payload)
        for segredo in ("chave-1", "anon-teste", "PDV-1"):
            self.assertNotIn(segredo, texto)

    def test_responder_para_invalido_e_descartado(self):
        payload = email_cupom.montar_payload(agendamento(), ["1"], "", "isso-nao-e-email")
        self.assertEqual(payload["responder_para"], "")
        self.assertEqual(payload["nome_remetente"], "Acervo TI")

    def test_envio_com_sucesso_marca_enviado_e_nao_repete(self):
        payload = {"codigo": "AG000123"}
        self.assertEqual(email_cupom.enfileirar(self.db, "AG000123", "a@b.com", payload), "enfileirado")
        chamadas = []

        def post(url, json=None, headers=None, timeout=None):
            chamadas.append((url, json, headers))
            return RespostaFalsa(200, {"ok": True})

        self.assertEqual(email_cupom.processar_pendentes(self.db, post=post), (1, 0))
        self.assertEqual(email_cupom.estado(self.db, "AG000123", "a@b.com"), "enviado")
        url, corpo, headers = chamadas[0]
        self.assertTrue(url.endswith("/functions/v1/enviar-cupom"))
        self.assertEqual(corpo["destinatario"], "a@b.com")
        self.assertEqual(corpo["device_license"]["serial_pdv"], "PDV-1")
        self.assertEqual(headers, {"apikey": "anon-teste"})

        # imprimir de novo nao dispara outro e-mail
        self.assertEqual(email_cupom.enfileirar(self.db, "AG000123", "a@b.com", payload), "ja_enviado")
        self.assertEqual(email_cupom.processar_pendentes(self.db, post=post), (0, 0))
        self.assertEqual(len(chamadas), 1)

    def test_sem_internet_fica_pendente_e_reenvia_depois(self):
        email_cupom.enfileirar(self.db, "AG000123", "a@b.com", {"codigo": "AG000123"})

        def sem_rede(*a, **k):
            raise requests.ConnectionError("sem internet")

        self.assertEqual(email_cupom.processar_pendentes(self.db, post=sem_rede), (0, 1))
        self.assertEqual(email_cupom.estado(self.db, "AG000123", "a@b.com"), "pendente")

        # logo em seguida ainda esta em espera (backoff): nao tenta de novo
        chamou = []
        post_ok = lambda *a, **k: chamou.append(1) or RespostaFalsa(200, {"ok": True})
        self.assertEqual(email_cupom.processar_pendentes(self.db, post=post_ok), (0, 0))
        self.assertEqual(chamou, [])

        # depois do tempo de espera, envia
        futuro = datetime.now(timezone.utc) + timedelta(minutes=2)
        self.assertEqual(email_cupom.processar_pendentes(self.db, post=post_ok, agora=futuro), (1, 0))
        self.assertEqual(email_cupom.estado(self.db, "AG000123", "a@b.com"), "enviado")

    def test_recusa_definitiva_nao_tenta_de_novo(self):
        email_cupom.enfileirar(self.db, "AG000123", "a@b.com", {"codigo": "AG000123"})
        recusa = lambda *a, **k: RespostaFalsa(403, {"ok": False, "mensagem": "Licenca invalida"})
        self.assertEqual(email_cupom.processar_pendentes(self.db, post=recusa), (0, 1))
        self.assertEqual(email_cupom.estado(self.db, "AG000123", "a@b.com"), "falhou")
        # uma nova solicitacao do usuario recoloca na fila
        self.assertEqual(email_cupom.enfileirar(self.db, "AG000123", "a@b.com", {"codigo": "AG000123"}), "enfileirado")
        self.assertEqual(email_cupom.estado(self.db, "AG000123", "a@b.com"), "pendente")

    def test_servidor_sem_email_configurado_continua_pendente(self):
        email_cupom.enfileirar(self.db, "AG000123", "a@b.com", {"codigo": "AG000123"})
        indisponivel = lambda *a, **k: RespostaFalsa(503, {"ok": False, "mensagem": "E-mail nao configurado"})
        self.assertEqual(email_cupom.processar_pendentes(self.db, post=indisponivel), (0, 1))
        self.assertEqual(email_cupom.estado(self.db, "AG000123", "a@b.com"), "pendente")

    def test_desiste_depois_do_maximo_de_tentativas(self):
        email_cupom.enfileirar(self.db, "AG000123", "a@b.com", {"codigo": "AG000123"})
        erro = lambda *a, **k: RespostaFalsa(500, {})
        momento = datetime.now(timezone.utc)
        for _ in range(email_cupom.MAX_TENTATIVAS):
            momento += timedelta(days=2)
            email_cupom.processar_pendentes(self.db, post=erro, agora=momento)
        self.assertEqual(email_cupom.estado(self.db, "AG000123", "a@b.com"), "falhou")

    def test_nao_mexe_na_fila_de_sincronizacao_das_reservas(self):
        from sync_queue import SyncQueue

        fila = SyncQueue(self.db)
        try:
            fila.enqueue("agendamento", "7", "upsert", {"x": 1})
        finally:
            fila.close()
        email_cupom.enfileirar(self.db, "AG000123", "a@b.com", {"codigo": "AG000123"})
        email_cupom.processar_pendentes(self.db, post=lambda *a, **k: RespostaFalsa(200, {"ok": True}))
        fila = SyncQueue(self.db)
        try:
            self.assertEqual(fila.pending_count(), 1)
        finally:
            fila.close()


if __name__ == "__main__":
    unittest.main()
