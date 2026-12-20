"""Copia do cupom da reserva por e-mail, com fila local e reenvio automatico.

Regras:
- A impressao do cupom NUNCA espera o e-mail. A rota so coloca o pedido na fila e retorna.
- A chave do servico de e-mail (Resend) fica somente na Edge Function `enviar-cupom`,
  nunca neste codigo, no .exe ou no repositorio.
- A fila e uma tabela propria (`email_cupom_queue`) dentro de `sync_queue.db`. Ela nao
  usa a tabela `sync_queue` das reservas, para nao interferir na sincronizacao.
"""

from __future__ import annotations

import base64
import io
import json
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

# Espera (em minutos) antes de cada nova tentativa depois de uma falha temporaria.
BACKOFF_MINUTOS = (1, 5, 15, 60, 180, 720)
MAX_TENTATIVAS = 8
RETENCAO_ENVIADOS_DIAS = 30
MAX_IDS_NO_EMAIL = 6

CHAVE_ATIVO = "email_cupom_ativo"
CHAVE_NOME = "email_nome_remetente"
CHAVE_RESPONDER = "email_responder_para"

_EMAIL_RE = re.compile(r"^[^@\s<>\",;]{1,64}@[^@\s<>\",;]{1,190}\.[^@\s<>\",;]{2,}$")
_lock = threading.Lock()
_acordar = threading.Event()


def email_valido(valor: Optional[str]) -> bool:
    return bool(valor) and len(valor) <= 254 and bool(_EMAIL_RE.match(valor))


def limpar_nome(valor: Optional[str], limite: int = 60) -> str:
    """Nome de exibicao do remetente: sem quebras de linha nem caracteres que quebram cabecalho."""
    texto = re.sub(r"[\r\n\t<>\"]+", " ", valor or "")
    return re.sub(r"\s+", " ", texto).strip()[:limite]


def _conectar(caminho: str) -> sqlite3.Connection:
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(caminho, timeout=15)
    conexao.row_factory = sqlite3.Row
    conexao.execute(
        """
        CREATE TABLE IF NOT EXISTS email_cupom_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT NOT NULL,
            destinatario TEXT NOT NULL,
            payload TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pendente'
                CHECK (status IN ('pendente', 'enviado', 'falhou')),
            tentativas INTEGER NOT NULL DEFAULT 0,
            proxima_tentativa TEXT NOT NULL,
            ultimo_erro TEXT,
            criado_em TEXT NOT NULL,
            UNIQUE (codigo, destinatario)
        )
        """
    )
    return conexao


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _iso(momento: datetime) -> str:
    return momento.strftime("%Y-%m-%dT%H:%M:%SZ")


def gerar_qr_base64(texto: str) -> str:
    """QR do codigo (mesmos parametros da rota /api/gerar_qr) em PNG base64."""
    import qrcode

    qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_H, box_size=8, border=2)
    qr.add_data(texto.upper())
    qr.make(fit=True)
    imagem = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _devolucao_para_o_cupom(agendamento: Any) -> str:
    """Hora da devolução; se for em outro dia, vem com a data (ex.: '22/12/2026 10:00')."""
    hora = agendamento.horario_devolucao or "--:--"
    dia = (getattr(agendamento, "data_devolucao", None) or "").strip()
    if dia and dia != agendamento.data_uso:
        try:
            return f"{datetime.strptime(dia, '%Y-%m-%d').strftime('%d/%m/%Y')} {hora}"
        except ValueError:
            return hora
    return hora


def montar_payload(
    agendamento: Any,
    itens: List[str],
    nome_remetente: str,
    responder_para: str,
) -> Dict[str, Any]:
    """Dados do cupom que seguem para a Edge Function (o e-mail e montado la)."""
    codigo = (agendamento.codigo_reserva or "").upper()
    try:
        data_fmt = (
            datetime.strptime(agendamento.data_uso, "%Y-%m-%d").strftime("%d/%m/%Y")
            if agendamento.data_uso
            else "Imediato"
        )
    except ValueError:
        data_fmt = str(agendamento.data_uso or "")
    return {
        "codigo": codigo,
        "solicitante": (agendamento.solicitante or "")[:80],
        "destino": (agendamento.finalidade or "")[:120],
        "data": data_fmt,
        "retirada": agendamento.horario_retirada or "--:--",
        "devolucao": _devolucao_para_o_cupom(agendamento),
        "quantidade": len(itens),
        "ids": itens[:MAX_IDS_NO_EMAIL],
        "outros": max(0, len(itens) - MAX_IDS_NO_EMAIL),
        "nome_remetente": limpar_nome(nome_remetente) or "Acervo TI",
        "responder_para": responder_para if email_valido(responder_para) else "",
        "qr_png_base64": gerar_qr_base64(codigo),
    }


def enfileirar(caminho: str, codigo: str, destinatario: str, payload: Dict[str, Any]) -> str:
    """Coloca o pedido na fila. Retorna 'enfileirado', 'ja_enviado' ou 'ja_pendente'.

    O mesmo cupom nao e enviado duas vezes para o mesmo e-mail (imprimir de novo nao repete).
    """
    codigo = codigo.upper()
    with _lock:
        conexao = _conectar(caminho)
        try:
            atual = conexao.execute(
                "SELECT id, status FROM email_cupom_queue WHERE codigo = ? AND destinatario = ?",
                (codigo, destinatario),
            ).fetchone()
            if atual and atual["status"] == "enviado":
                return "ja_enviado"
            if atual and atual["status"] == "pendente":
                _acordar.set()
                return "ja_pendente"
            agora = _iso(_agora())
            if atual:  # falhou antes: uma nova solicitacao do usuario tenta de novo
                conexao.execute(
                    "UPDATE email_cupom_queue SET status='pendente', tentativas=0, proxima_tentativa=?, "
                    "ultimo_erro=NULL, payload=? WHERE id=?",
                    (agora, json.dumps(payload, ensure_ascii=True), atual["id"]),
                )
            else:
                conexao.execute(
                    "INSERT INTO email_cupom_queue (codigo, destinatario, payload, proxima_tentativa, criado_em) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (codigo, destinatario, json.dumps(payload, ensure_ascii=True), agora, agora),
                )
            conexao.commit()
        finally:
            conexao.close()
    _acordar.set()
    return "enfileirado"


def estado(caminho: str, codigo: str, destinatario: str) -> Optional[str]:
    """Estado do envio: 'pendente', 'enviado', 'falhou' ou None."""
    conexao = _conectar(caminho)
    try:
        linha = conexao.execute(
            "SELECT status FROM email_cupom_queue WHERE codigo = ? AND destinatario = ?",
            (codigo.upper(), destinatario),
        ).fetchone()
        return linha["status"] if linha else None
    finally:
        conexao.close()


def _configuracao_envio() -> Tuple[str, Dict[str, Optional[str]], str]:
    from sync_supabase import get_sync_configuration

    cfg = get_sync_configuration()
    licenca = {
        "colegio_id": cfg.get("colegio_id"),
        "serial_pdv": cfg.get("serial_pdv"),
        "chave_ativacao": cfg.get("chave_ativacao"),
    }
    return f"{cfg['url']}/functions/v1/enviar-cupom", licenca, cfg["anon_key"]


def _tentar_enviar(item: sqlite3.Row, post: Callable[..., Any]) -> Tuple[str, Optional[str]]:
    """Retorna ('ok'|'temporario'|'permanente', mensagem)."""
    try:
        endpoint, licenca, anon_key = _configuracao_envio()
    except Exception as erro:  # sem configuracao do Supabase neste PDV
        return "temporario", f"Configuracao indisponivel: {erro}"
    if not all(licenca.values()):
        return "temporario", "Licenca do PDV incompleta para enviar e-mail."

    corpo = {
        "device_license": licenca,
        "destinatario": item["destinatario"],
        "cupom": json.loads(item["payload"]),
    }
    try:
        resposta = post(endpoint, json=corpo, headers={"apikey": anon_key}, timeout=20)
    except requests.RequestException as erro:
        return "temporario", f"Sem conexao: {type(erro).__name__}"

    try:
        dados = resposta.json()
    except ValueError:
        dados = {}
    mensagem = dados.get("mensagem") if isinstance(dados, dict) else None

    if resposta.status_code == 200 and isinstance(dados, dict) and dados.get("ok"):
        return "ok", None
    if resposta.status_code in (400, 401, 403):
        return "permanente", mensagem or f"Recusado (HTTP {resposta.status_code})"
    # 429, 5xx e 503 ("e-mail nao configurado no servidor") podem se resolver depois
    return "temporario", mensagem or f"HTTP {resposta.status_code}"


def processar_pendentes(
    caminho: str,
    post: Callable[..., Any] = requests.post,
    agora: Optional[datetime] = None,
) -> Tuple[int, int]:
    """Envia o que estiver vencido na fila. Retorna (enviados, falhas)."""
    momento = agora or _agora()
    enviados = falhas = 0
    with _lock:
        conexao = _conectar(caminho)
        try:
            conexao.execute(
                "DELETE FROM email_cupom_queue WHERE status = 'enviado' AND criado_em < ?",
                (_iso(momento - timedelta(days=RETENCAO_ENVIADOS_DIAS)),),
            )
            conexao.commit()
            itens = conexao.execute(
                "SELECT * FROM email_cupom_queue WHERE status = 'pendente' AND proxima_tentativa <= ? ORDER BY id",
                (_iso(momento),),
            ).fetchall()
            for item in itens:
                resultado, mensagem = _tentar_enviar(item, post)
                if resultado == "ok":
                    conexao.execute("UPDATE email_cupom_queue SET status='enviado', ultimo_erro=NULL WHERE id=?", (item["id"],))
                    enviados += 1
                else:
                    tentativas = item["tentativas"] + 1
                    falhas += 1
                    if resultado == "permanente" or tentativas >= MAX_TENTATIVAS:
                        conexao.execute(
                            "UPDATE email_cupom_queue SET status='falhou', tentativas=?, ultimo_erro=? WHERE id=?",
                            (tentativas, mensagem, item["id"]),
                        )
                    else:
                        espera = BACKOFF_MINUTOS[min(tentativas - 1, len(BACKOFF_MINUTOS) - 1)]
                        conexao.execute(
                            "UPDATE email_cupom_queue SET tentativas=?, ultimo_erro=?, proxima_tentativa=? WHERE id=?",
                            (tentativas, mensagem, _iso(momento + timedelta(minutes=espera)), item["id"]),
                        )
                conexao.commit()
        finally:
            conexao.close()
    return enviados, falhas


def iniciar_worker(caminho: str, intervalo_segundos: int = 60, log: Callable[[str], None] = print) -> threading.Thread:
    """Thread de fundo: envia assim que um pedido entra na fila e reenvia os pendentes a cada intervalo."""

    def executar() -> None:
        while True:
            try:
                enviados, falhas = processar_pendentes(caminho)
                if enviados or falhas:
                    log(f"Cupom por e-mail: {enviados} enviado(s), {falhas} pendente(s)/falha(s).")
            except Exception as erro:  # nunca derruba o sistema por causa de e-mail
                log(f"Cupom por e-mail: erro inesperado: {type(erro).__name__}: {erro}")
            _acordar.wait(intervalo_segundos)
            _acordar.clear()

    worker = threading.Thread(target=executar, name="email-cupom", daemon=True)
    worker.start()
    return worker
