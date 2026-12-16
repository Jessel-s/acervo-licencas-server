import hashlib
import os
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import requests

from database_local import LocalDatabase

# A falta de internet (ou um problema no servidor de licenças) NUNCA bloqueia o sistema:
# quem já ativou continua trabalhando offline pelo tempo que for preciso e, quando a
# conexão volta, tudo sincroniza. O sistema só bloqueia quando o servidor responde
# claramente que a licença é inválida (vencida, revogada, de outro computador).
# Depois deste número de dias sem confirmar, a lateral passa a mostrar um aviso (não bloqueia).
DIAS_AVISO_SEM_CONFIRMAR = 7

# O fim do contrato é respeitado mesmo offline (a data de vencimento fica guardada no
# computador): lembrete nos últimos dias e uma carência depois do vencimento, para dar tempo
# da renovação. Passada a carência, o sistema bloqueia até a licença ser renovada e confirmada.
DIAS_AVISO_ANTES_VENCIMENTO = 7
DIAS_CARENCIA_APOS_VENCIMENTO = 7


def _interpretar_data(texto):
    """Lê uma data ISO (com ou sem fuso) e devolve datetime em UTC; None se não houver/invalida."""
    if not texto:
        return None
    try:
        data = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except Exception:
        return None
    return data if data.tzinfo else data.replace(tzinfo=timezone.utc)


def _data_do_servidor(resposta):
    """Hora oficial informada pelo servidor no cabeçalho 'Date' da resposta (None se não vier)."""
    try:
        bruto = resposta.headers.get("Date")
        if not isinstance(bruto, str):
            return None
        from email.utils import parsedate_to_datetime
        data = parsedate_to_datetime(bruto)
        return data if data.tzinfo else data.replace(tzinfo=timezone.utc)
    except Exception:
        return None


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
    """Valida a licença do PDV. Sem conseguir confirmar online, mantém o último resultado válido."""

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
        # Com o servidor respondendo, a hora dele manda (relógio do computador pode estar errado).
        agora = _data_do_servidor(response) or datetime.now(timezone.utc)
        data_expiracao = data.get("data_expiracao")

        # Contrato vencido há poucos dias: carência para renovar. Só vale para "vencida"
        # de fato (data já passou); revogada, bloqueada, outro computador etc. bloqueiam na hora.
        em_carencia = False
        if not valido and response.status_code == 200 and data.get("status_licenca") == "expirada":
            vencimento = _interpretar_data(data_expiracao)
            if vencimento and vencimento < agora <= vencimento + timedelta(days=DIAS_CARENCIA_APOS_VENCIMENTO):
                valido = em_carencia = True
                data["carencia"] = True
        data["valid"] = valido

        try:
            campos = dict(
                status=("carencia" if em_carencia else "ativa") if valido else "expirada",
                ultima_checagem=agora,
                ultima_validacao_sucesso=agora if valido else None,
                data_expiracao=data_expiracao,
                bloqueado=0 if valido else 1,
                ultima_data_vista=agora.isoformat(),
            )
            if self.db.get_estado(self.serial_pdv, self.chave_ativacao):
                self.db.atualizar_estado(self.serial_pdv, self.chave_ativacao, **campos)
            else:
                self.db.salvar_estado(self.serial_pdv, self.chave_ativacao, self.colegio_id, **campos)
        except Exception:
            pass  # a resposta do servidor vale mesmo se o estado local nao puder ser gravado

        return data

    def _agora(self) -> datetime:
        """Hora de referência das regras de vencimento: nunca anda para trás.
        Se o relógio do computador for voltado (ou estiver errado para trás), vale a maior data
        já vista, então não dá para ganhar dias mexendo na data. A cada confirmação do servidor
        a referência é refeita com a hora oficial dele."""
        real = datetime.now(timezone.utc)
        try:
            estado = self.db.get_estado(self.serial_pdv, self.chave_ativacao)
            vista = _interpretar_data((estado or {}).get("ultima_data_vista"))
            if vista and vista > real:
                return vista
            if estado and (vista is None or real - vista > timedelta(minutes=30)):
                self.db.atualizar_estado(self.serial_pdv, self.chave_ativacao, ultima_data_vista=real.isoformat())
        except Exception:
            pass
        return real

    def validar_licenca_local(self) -> bool:
        """Sem confirmação online: vale o último resultado. Quem já teve a licença confirmada
        continua liberado; quem nunca ativou, ou foi recusado pelo servidor, não entra."""
        estado = self.db.get_estado(self.serial_pdv, self.chave_ativacao)
        if not estado or estado.get("bloqueado"):
            return False
        if not estado.get("ultima_validacao_sucesso"):
            return False
        # O fim do contrato vale mesmo sem internet (depois da carência).
        vencimento = _interpretar_data(estado.get("data_expiracao"))
        if vencimento and self._agora() > vencimento + timedelta(days=DIAS_CARENCIA_APOS_VENCIMENTO):
            return False
        return True

    def carencia_dias_restantes(self):
        """Se o contrato já venceu e está na carência: quantos dias faltam para bloquear (0 = último dia).
        None se o contrato não está vencido (ou não há data de vencimento)."""
        estado = self.db.get_estado(self.serial_pdv, self.chave_ativacao)
        vencimento = _interpretar_data((estado or {}).get("data_expiracao"))
        agora = self._agora()
        if not vencimento or agora <= vencimento:
            return None
        limite = vencimento + timedelta(days=DIAS_CARENCIA_APOS_VENCIMENTO)
        return max(0, int((limite - agora).total_seconds() // 86400))

    def obter_dias_restantes(self) -> int:
        estado = self.db.get_estado(self.serial_pdv, self.chave_ativacao)
        if not estado:
            return 0
        data_exp_str = estado.get("data_expiracao")
        if not data_exp_str:
            return 0
        try:
            dt_exp = datetime.fromisoformat(data_exp_str.replace("Z", "+00:00"))
            agora = self._agora()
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
            return max(0, (self._agora() - data).days)
        except Exception:
            return 0
