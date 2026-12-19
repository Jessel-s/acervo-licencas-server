"""Gera a configuracao publica que vai dentro do instalador (somente SUPABASE_URL e SUPABASE_ANON_KEY).

Usado apenas na hora de gerar o instalador (build_seguro.py). Nao entra no .exe.
Regra de seguranca: so a chave PUBLICA (anon / publishable) pode ir para o cliente.
Qualquer outra chave (service_role, secret) faz o build parar.
"""

import base64
import json
import os
import re

CHAVES_LIDAS = ("SUPABASE_URL", "SUPABASE_ANON_KEY")


class ErroConfiguracaoInstalador(ValueError):
    pass


def _ler_env(caminho):
    valores = {}
    if os.path.isfile(caminho):
        with open(caminho, "r", encoding="utf-8") as arquivo:
            for linha in arquivo:
                linha = linha.strip()
                if linha and not linha.startswith("#") and "=" in linha:
                    chave, valor = linha.split("=", 1)
                    valores[chave.strip()] = valor.strip().strip('"').strip("'")
    return valores


def validar_url(url):
    url = (url or "").strip().rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co", url):
        raise ErroConfiguracaoInstalador("SUPABASE_URL ausente ou fora do formato https://seu-projeto.supabase.co.")
    return url


def validar_chave_publica(chave):
    """Aceita apenas chave publica: JWT com role 'anon' ou chave 'sb_publishable_...'."""
    chave = (chave or "").strip()
    if not chave:
        raise ErroConfiguracaoInstalador("SUPABASE_ANON_KEY ausente.")
    if chave.startswith("sb_publishable_"):
        return chave
    if chave.startswith("sb_secret_"):
        raise ErroConfiguracaoInstalador("A chave informada e SECRETA. Somente a chave publica (anon) pode ir no instalador.")
    partes = chave.split(".")
    if len(partes) != 3:
        raise ErroConfiguracaoInstalador("SUPABASE_ANON_KEY em formato nao reconhecido.")
    try:
        corpo = partes[1] + "=" * (-len(partes[1]) % 4)
        papel = json.loads(base64.urlsafe_b64decode(corpo)).get("role")
    except Exception as erro:
        raise ErroConfiguracaoInstalador("SUPABASE_ANON_KEY nao pode ser lida.") from erro
    if papel != "anon":
        raise ErroConfiguracaoInstalador(
            f"A chave informada tem papel '{papel}', nao 'anon'. Somente a chave publica (anon) pode ir no instalador."
        )
    return chave


def montar_configuracao(env_path, ambiente=None):
    """Le URL e chave publica (do ambiente ou do .env), valida e devolve o texto do arquivo .env do instalador."""
    ambiente = os.environ if ambiente is None else ambiente
    do_arquivo = _ler_env(env_path)
    valores = {nome: (ambiente.get(nome) or do_arquivo.get(nome) or "") for nome in CHAVES_LIDAS}
    url = validar_url(valores["SUPABASE_URL"])
    chave = validar_chave_publica(valores["SUPABASE_ANON_KEY"])
    return "\n".join([
        "# Configuracao do Acervo TI (gerada pelo instalador). Nao compartilhe este arquivo.",
        f"SUPABASE_URL={url}",
        f"SUPABASE_ANON_KEY={chave}",
        "",
    ])
