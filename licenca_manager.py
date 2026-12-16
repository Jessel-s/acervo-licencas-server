import hashlib
import os
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import requests

from database_local import LocalDatabase

# Quantos dias o sistema continua liberado quando NAO consegue confirmar a licenca
# (internet do cliente caiu, ou o servidor de licencas esta com problema).
# So conta quando nao foi possivel perguntar; licenca vencida/revogada bloqueia na hora.
DIAS_TOLERANCIA_OFFLINE = 7


def obter_identificacao_computador() -> Dict[str, str]:
    """Identifica este computador para a trava de licença.

    O código é um hash (SHA-256) do MachineGuid do Windows; o valor original não sai da
    máquina. Em sistemas sem registro do Windows usa o endereço MAC como alternativa.
    O nome do computador serve só para exibição na Central.
    """
    base = ""
    try:
        import winreg  # somente Windows

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
        ) as chave:
            base = str(winreg.QueryValueEx(chave, "MachineGuid")[0]).strip()
    except Exception:
        base = ""
    if not base:
        base = f"mac-{uuid.getnode():012x}"
    codigo = hashlib.sha256(f"acervo-ti|{base.lower()}".encode("utf-8")).hexdigest()
    return {"hardware_id": codigo, "nome_computador": (socket.gethostname() or "")[:80]}


class LicencaManager:
    """Valida a licença do PDV com tolerância local de DIAS_TOLERANCIA_OFFLINE dias."""

    def __init__(
        self,
        db: LocalDatabase,
        serial_pdv: str,
        chave_ativacao: str,
        colegio_id: Optional[str] = None,
        supabase_url: Optional[str] = None,
        supabase_key: Optional[str] = None,
    ):
        self.db = db
        self.serial_pdv = serial_pdv
        self.chave_ativacao = chave_ativacao
        self.colegio_id = colegio_id
        self.supabase_url = supabase_url or os.getenv("SUPABASE_URL")
        self.supabase_key = supabase_key or os.getenv("SUPABASE_ANON_KEY")

    def _online_status(self) -> bool:
        if not self.supabase_url:
            return False
        try:
            response = requests.get(
                f"{self.supabase_url}/rest/v1/",
                headers={"apikey": self.supabase_key or ""},
                timeout=5,
            )
            return response.status_code < 500
        except Exception:
            return False

    def validar_licenca_online(self) -> Dict[str, Any]:
        if not self.supabase_url:
            return {"ok": False, "valid": False, "mensagem": "SUPABASE_URL não configurada."}

        url = f"{self.supabase_url}/functions/v1/validar-licenca"
        payload = {
            "serial_pdv": self.serial_pdv,
            "chave_ativacao": self.chave_ativacao,
            "colegio_id": self.colegio_id,
            **obter_identificacao_computador(),
        }

        headers = {
            "Content-Type": "application/json",
            "apikey": self.supabase_key or "",
            "Authorization": f"Bearer {self.supabase_key or ''}",
        }

        try:
            response = requests.post(url, json=payload, headers=headers, timeout=15)
        except Exception as exc:
            # Sem resposta (internet, DNS, tempo esgotado): nao e decisao sobre a licenca.
            return {"ok": False, "valid": False, "indisponivel": True, "mensagem": str(exc)}

        try:
            data = response.json()
        except Exception:
            data = None
        if not isinstance(data, dict):
            data = {}

        # Erro do servidor (5xx) ou resposta que nao traz "valid" (funcao ausente, projeto
        # pausado, erro de configuracao) NAO significa licenca invalida: o cliente segue pela
        # tolerancia. So bloqueia na hora quando o servidor diz claramente "valid: false".
        if response.status_code >= 500 or "valid" not in data:
            return {
                "ok": False,
                "valid": False,
                "indisponivel": True,
                "mensagem": (response.text or "")[:300],
            }

        valido = bool(data.get("valid")) and response.status_code == 200
        data["valid"] = valido
        agora = datetime.now(timezone.utc)
        data_expiracao = data.get("data_expiracao")

        try:
            campos = dict(
                status="ativa" if valido else "expirada",
                ultima_checagem=agora,
                ultima_validacao_sucesso=agora if valido else None,
                data_expiracao=data_expiracao,
                bloqueado=0 if valido else 1,
            )
            if self.db.get_estado(self.serial_pdv, self.chave_ativacao):
                self.db.atualizar_estado(self.serial_pdv, self.chave_ativacao, **campos)
            else:
                self.db.salvar_estado(self.serial_pdv, self.chave_ativacao, self.colegio_id, **campos)
        except Exception:
            pass  # a resposta do servidor vale mesmo se o estado local nao puder ser gravado

        return data

    def validar_licenca_local(self) -> bool:
        estado = self.db.get_estado(self.serial_pdv, self.chave_ativacao)
        if not estado:
            return False

        ultima_validacao = estado.get("ultima_validacao_sucesso")
        if not ultima_validacao:
            return False

        try:
            data_ultima = datetime.fromisoformat(ultima_validacao.replace("Z", "+00:00"))
            agora = datetime.now(timezone.utc)
            limite = data_ultima + timedelta(days=DIAS_TOLERANCIA_OFFLINE)

            if agora <= limite:
                return True

            self.db.atualizar_estado(
                self.serial_pdv,
                self.chave_ativacao,
                status="bloqueado",
                ultima_checagem=agora,
                bloqueado=1,
            )
            return False
        except Exception:
            return False

    def obter_dias_restantes(self) -> int:
        estado = self.db.get_estado(self.serial_pdv, self.chave_ativacao)
        if not estado:
            return 0
        data_exp_str = estado.get("data_expiracao")
        if not data_exp_str:
            return 0
        try:
            dt_exp = datetime.fromisoformat(data_exp_str.replace("Z", "+00:00"))
            agora = datetime.now(timezone.utc)
            diff = (dt_exp - agora).total_seconds()
            return max(0, int(diff // 86400))
        except Exception:
            return 0

    def verificar(self) -> bool:
        if self._online_status():
            resultado = self.validar_licenca_online()
            if resultado.get("indisponivel"):
                return self.validar_licenca_local()
            return bool(resultado.get("valid"))
        return self.validar_licenca_local()

    def dias_sem_confirmar(self) -> int:
        """Dias inteiros desde a ultima confirmacao da licenca (0 se confirmou hoje ou nunca)."""
        estado = self.db.get_estado(self.serial_pdv, self.chave_ativacao)
        ultima = (estado or {}).get("ultima_validacao_sucesso")
        if not ultima:
            return 0
        try:
            data = datetime.fromisoformat(ultima.replace("Z", "+00:00"))
            return max(0, (datetime.now(timezone.utc) - data).days)
        except Exception:
            return 0
