"""Versao do sistema, automatica.

Formato:  BASE.N   (BASE = VERSAO_BASE abaixo; N = numero de commits do projeto na hora do build).
Quem gera o instalador nao digita numero nenhum: o build_seguro.py grava `versao_gerada.py` ao lado do codigo, e o
Inno Setup le `blindado\\versao.iss`. Em modo desenvolvimento (sem build) a versao vem do Git, marcada como desenvolvimento.
Troque VERSAO_BASE somente quando decidir que e uma versao maior (ex.: de 1.0 para 1.1 ou 2.0).
"""
import os
import subprocess
from datetime import datetime

VERSAO_BASE = '1.0'


def _git(*argumentos):
    pasta = os.path.dirname(os.path.abspath(__file__))
    try:
        saida = subprocess.run(['git', *argumentos], cwd=pasta, capture_output=True, text=True, timeout=5,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return saida.stdout.strip() if saida.returncode == 0 else ''
    except Exception:
        return ''


def calcular_do_git():
    """(numero, commit, data) a partir do Git; usado pelo build e em modo desenvolvimento. Sem Git, usa a data."""
    total = _git('rev-list', '--count', 'HEAD')
    commit = _git('rev-parse', '--short', 'HEAD')
    hoje = datetime.now()
    if total.isdigit():
        return f'{VERSAO_BASE}.{int(total)}', commit, hoje.strftime('%d/%m/%Y')
    return f'{VERSAO_BASE}.{hoje.strftime("%y%m%d")}', commit or '', hoje.strftime('%d/%m/%Y')


def informacoes():
    """{'numero', 'commit', 'data', 'desenvolvimento', 'texto'} da versao em execucao."""
    try:
        import versao_gerada  # criado so pelo build_seguro.py
        numero, commit, data, dev = versao_gerada.NUMERO, versao_gerada.COMMIT, versao_gerada.DATA, False
    except ImportError:
        numero, commit, data = calcular_do_git()
        dev = True
    partes = [f'Versão {numero}']
    if dev:
        partes.append('desenvolvimento')
    if data:
        partes.append(data)
    if commit:
        partes.append(commit)
    return {'numero': numero, 'commit': commit, 'data': data, 'desenvolvimento': dev, 'texto': ' · '.join(partes)}
