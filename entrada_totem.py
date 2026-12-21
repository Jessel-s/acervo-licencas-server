"""Entrada sem senha ao trocar o modo Totem.

Ao fixar/soltar o Totem o Chrome do totem e reaberto num perfil proprio (sem o login do navegador de
quem pediu). Para o administrador nao precisar digitar a senha de novo, o sistema entrega a ele um
"bilhete de entrada": de uso unico, valido por poucos segundos, so existe na memoria deste programa e so
funciona vindo da propria maquina (127.0.0.1). Nao e gravado em disco nem enviado para a nuvem.
"""
import secrets
import threading
import time

VALIDADE_SEGUNDOS = 60
CAMPOS_QUE_NAO_VAO = {'csrf_token', '_flashes', 'next_url'}

_bilhetes = {}
_trava = threading.Lock()


def _limpar_vencidos(agora):
    for chave in [c for c, (_, vence) in _bilhetes.items() if vence <= agora]:
        del _bilhetes[chave]


def emitir(sessao):
    """Guarda uma copia da sessao de quem esta logado e devolve o bilhete (texto aleatorio)."""
    dados = {k: v for k, v in dict(sessao).items() if k not in CAMPOS_QUE_NAO_VAO}
    bilhete = secrets.token_urlsafe(32)
    agora = time.monotonic()
    with _trava:
        _limpar_vencidos(agora)
        _bilhetes[bilhete] = (dados, agora + VALIDADE_SEGUNDOS)
    return bilhete


def consumir(bilhete):
    """Devolve a sessao guardada e apaga o bilhete (so funciona uma vez). None se invalido ou vencido."""
    agora = time.monotonic()
    with _trava:
        _limpar_vencidos(agora)
        item = _bilhetes.pop(bilhete or '', None)
    return item[0] if item else None
