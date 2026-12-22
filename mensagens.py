"""Avisos do sistema (flash) seguros para exibir como HTML.

As telas mostram os avisos como HTML para permitir negrito e quebra de linha. Como vários avisos levam texto digitado por
pessoas (nome de produto, solicitante, código lido...), tudo é "escapado" e só voltam as marcas permitidas:
<b>, <strong>, <i>, <em>, <u>, <br> e <span>/<div>/<b> com style simples (só cores, bordas e tamanhos, sem url nem script).
"""
import html
import re

from flask import get_flashed_messages

_SIMPLES = re.compile(r'&lt;(/?)(b|strong|i|em|u)&gt;', re.IGNORECASE)
_QUEBRA = re.compile(r'&lt;br\s*/?&gt;', re.IGNORECASE)
_FECHA = re.compile(r'&lt;/(span|div)&gt;', re.IGNORECASE)
_COM_ESTILO = re.compile(r'&lt;(span|div|b)\s+style=&quot;([A-Za-z0-9#%.,:;()\s&#x27;-]*)&quot;&gt;', re.IGNORECASE)
_PROIBIDO_NO_ESTILO = re.compile(r'url|expression|import|javascript|behavior|@|\\', re.IGNORECASE)


def _estilo(m):
    estilo = m.group(2)
    if _PROIBIDO_NO_ESTILO.search(estilo) or 'position' in estilo.lower():
        return m.group(0)
    return f'<{m.group(1).lower()} style="{estilo.replace("&#x27;", "")}">'


def mensagem_segura(texto):
    """Escapa tudo e devolve só as marcas permitidas."""
    seguro = html.escape(str(texto if texto is not None else ''), quote=True)
    seguro = _SIMPLES.sub(r'<\1\2>', seguro)
    seguro = _QUEBRA.sub('<br>', seguro)
    seguro = _FECHA.sub(r'</\1>', seguro)
    seguro = _COM_ESTILO.sub(_estilo, seguro)
    return seguro


def avisos_seguros(with_categories=False, category_filter=()):
    """Substitui get_flashed_messages nos modelos: mesma assinatura, texto já protegido."""
    mensagens = get_flashed_messages(with_categories=with_categories, category_filter=category_filter)
    if with_categories:
        return [(categoria, mensagem_segura(texto)) for categoria, texto in mensagens]
    return [mensagem_segura(texto) for texto in mensagens]
