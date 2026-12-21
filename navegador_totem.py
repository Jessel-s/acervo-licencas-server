"""Abertura e fechamento do Chrome do totem (perfil proprio em C:\\ChromeTotem).

Um unico lugar para os dois caminhos que abrem o navegador: a inicializacao do sistema (app.py) e o
botao "Fixar Totem" (settings.py). Antes, cada um tinha o seu codigo e o do botao esquecia de
confiar no certificado local (a tela abria como "Nao seguro", sem estilo) e fechava TODOS os
Chromes do computador, inclusive o pessoal do usuario.
"""

import base64
import hashlib
import json
import os
import socket
import subprocess
import time

PASTA_PERFIL_TOTEM = r"C:\ChromeTotem"
# Rede (celular, tablet, outros computadores): HTTPS com certificado proprio, porta 8080.
URL_BASE = "https://127.0.0.1:8080"
# Neste computador: HTTP so em 127.0.0.1 (nao aparece na rede). O Chrome trata esse endereco como
# seguro (camera e leitor de QR funcionam) e nao precisa confiar em certificado nenhum.
PORTA_LOCAL = 8081
URL_LOCAL = f"http://127.0.0.1:{PORTA_LOCAL}"
CAMINHOS_CHROME = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
ESCALA_PADRAO = "0.75"


def fechar_chrome_do_totem(user_dir=PASTA_PERFIL_TOTEM, log=None):
    """Encerra apenas os processos do Chrome abertos com a pasta de perfil do totem.
    Nao usa taskkill por nome (isso derrubaria o Chrome pessoal do usuario)."""
    pasta = os.path.basename(user_dir.rstrip("\\/")) or user_dir
    comando = (
        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        f"Where-Object {{ $_.CommandLine -like '*{pasta}*' }} | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", comando],
            capture_output=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as erro:
        if log:
            log(f"Nao foi possivel fechar o Chrome antigo do totem; seguindo sem fechar: {erro}")


def desativar_gerenciador_de_senhas(user_dir=PASTA_PERFIL_TOTEM, log=None):
    """Desliga, no perfil EXCLUSIVO do sistema, o salvamento de senhas e o preenchimento automatico
    do Chrome. Sem isso o Chrome grava a senha de quem entrou e o proximo a usar o totem consegue
    entrar (ou ver a senha) sem digitar nada. Deve rodar com o Chrome do totem FECHADO. Nao altera
    o Chrome pessoal do usuario. Se o arquivo estiver ilegivel, nao o sobrescreve."""
    caminho = os.path.join(user_dir, "Default", "Preferences")
    try:
        dados = {}
        if os.path.exists(caminho):
            with open(caminho, encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
        dados["credentials_enable_service"] = False
        dados["credentials_enable_autosignin"] = False
        dados.setdefault("profile", {})["password_manager_enabled"] = False
        dados.setdefault("autofill", {}).update({"profile_enabled": False, "credit_card_enabled": False})
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        temporario = caminho + ".acervo.tmp"
        with open(temporario, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, separators=(",", ":"))
        os.replace(temporario, caminho)
        return True
    except Exception as erro:
        if log:
            log(f"Nao foi possivel desativar o gerenciador de senhas do Chrome do totem: {erro}")
        return False


def impressao_digital_do_certificado(caminho_pem):
    """Hash (SPKI, base64) do certificado local, no formato que o Chrome aceita em
    --ignore-certificate-errors-spki-list. None se nao for possivel calcular."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        with open(caminho_pem, "rb") as arquivo:
            certificado = x509.load_pem_x509_certificate(arquivo.read())
        der = certificado.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return base64.b64encode(hashlib.sha256(der).digest()).decode()
    except Exception:
        return None


def servidor_local_ativo(porta=PORTA_LOCAL, espera=0.5):
    """True se a porta local (HTTP, so deste computador) esta aceitando conexoes."""
    try:
        with socket.create_connection(("127.0.0.1", porta), timeout=espera):
            return True
    except OSError:
        return False


def endereco_do_sistema(kiosk, local):
    """Endereco da tela: o local (sem certificado) quando o servidor local esta ativo; senao o HTTPS."""
    base = URL_LOCAL if local else URL_BASE
    return f"{base}/kiosk" if kiosk else f"{base}/"


def montar_argumentos(kiosk, certificado_pem=None, escala=None, user_dir=PASTA_PERFIL_TOTEM, local=False, bilhete=None):
    """Argumentos do Chrome. Com o servidor local (`local`), nao precisa de certificado. Sem ele
    (porta ocupada por outro programa), o perfil do totem confia SOMENTE no certificado do sistema
    (sem aviso de "conexao nao segura"); o Chrome pessoal e o Windows nao sao alterados."""
    url = endereco_do_sistema(kiosk, local)
    if bilhete:  # entrada sem senha: o sistema abre a sessao do administrador e segue para a tela
        url = f"{URL_LOCAL if local else URL_BASE}/entrar_totem/{bilhete}?destino={'kiosk' if kiosk else 'painel'}"
    impressao = impressao_digital_do_certificado(certificado_pem) if certificado_pem and not local else None
    arg_certificado = [f"--ignore-certificate-errors-spki-list={impressao}"] if impressao else []
    if kiosk:
        argumentos = [
            "--kiosk",                              # tela cheia sem barra do navegador
            "--kiosk-printing",                     # impressao invisivel (sem dialogo)
            "--noerrdialogs",                       # silencia erros do Chrome
            "--disable-pinch",                      # evita zoom acidental por toque
            "--overscroll-history-navigation=0",    # sem voltar/avancar por gesto
            f"--user-data-dir={user_dir}",
            *arg_certificado,
        ]
        escala = (escala if escala is not None else os.environ.get("KIOSK_SCALE") or ESCALA_PADRAO).strip()
        if escala:
            argumentos.insert(1, f"--force-device-scale-factor={escala}")
    else:
        argumentos = ["--kiosk-printing", f"--user-data-dir={user_dir}", *arg_certificado]
    return argumentos + [url], url


def localizar_chrome():
    for caminho in CAMINHOS_CHROME:
        if os.path.exists(caminho):
            return caminho
    return None


def abrir_chrome(kiosk, certificado_pem=None, log=None, bilhete=None):
    """Fecha so o Chrome do totem e o reabre (tela travada se `kiosk`, normal se nao).
    Devolve True se abriu o Chrome; False se ele nao esta instalado."""
    chrome = localizar_chrome()
    if not chrome:
        return False
    fechar_chrome_do_totem(PASTA_PERFIL_TOTEM, log)
    time.sleep(1)  # o Chrome antigo precisa terminar antes de o novo usar o mesmo perfil
    desativar_gerenciador_de_senhas(PASTA_PERFIL_TOTEM, log)
    argumentos, _ = montar_argumentos(kiosk, certificado_pem, local=servidor_local_ativo(), bilhete=bilhete)
    subprocess.Popen([chrome] + argumentos)
    return True
