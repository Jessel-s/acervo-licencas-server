import base64
import json
import os
import tempfile
import unittest

import config_instalador as ci


def _jwt(papel):
    def b64(dados):
        return base64.urlsafe_b64encode(json.dumps(dados).encode()).decode().rstrip("=")
    return f"{b64({'alg': 'HS256'})}.{b64({'role': papel})}.assinatura"


URL = "https://abcdefgh.supabase.co"


class ConfigInstaladorTests(unittest.TestCase):
    def test_aceita_chave_anon(self):
        texto = ci.montar_configuracao("nao-existe.env", {"SUPABASE_URL": URL, "SUPABASE_ANON_KEY": _jwt("anon")})
        self.assertIn(f"SUPABASE_URL={URL}", texto)
        self.assertIn("SUPABASE_ANON_KEY=", texto)

    def test_aceita_chave_publishable(self):
        ci.validar_chave_publica("sb_publishable_abc123")

    def test_recusa_service_role(self):
        with self.assertRaises(ci.ErroConfiguracaoInstalador):
            ci.montar_configuracao("nao-existe.env", {"SUPABASE_URL": URL, "SUPABASE_ANON_KEY": _jwt("service_role")})

    def test_recusa_chave_secreta_nova(self):
        with self.assertRaises(ci.ErroConfiguracaoInstalador):
            ci.validar_chave_publica("sb_secret_abc123")

    def test_recusa_ausentes_e_url_invalida(self):
        with self.assertRaises(ci.ErroConfiguracaoInstalador):
            ci.montar_configuracao("nao-existe.env", {})
        with self.assertRaises(ci.ErroConfiguracaoInstalador):
            ci.validar_url("http://exemplo.com")

    def test_le_do_arquivo_env_e_nao_vaza_outras_chaves(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, ".env")
            with open(caminho, "w", encoding="utf-8") as arquivo:
                arquivo.write(f"SUPABASE_URL={URL}\nSUPABASE_ANON_KEY={_jwt('anon')}\nSEGREDO_QUALQUER=nao-pode-sair\n")
            texto = ci.montar_configuracao(caminho, {})
        self.assertNotIn("SEGREDO_QUALQUER", texto)
        self.assertNotIn("nao-pode-sair", texto)


if __name__ == "__main__":
    unittest.main()
