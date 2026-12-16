"""Exportação dos dados do cliente em planilhas (CSV) dentro de um arquivo ZIP.

Usada na tela de licença bloqueada: quem não renova leva os dados que são dele.
Só leitura: nunca altera o banco. Senhas, tokens e configurações internas não saem.
"""
import csv
import io
import re
import sqlite3
import zipfile
from datetime import datetime

# Tabelas internas do sistema, sem valor para o cliente (e que podem conter segredos).
TABELAS_IGNORADAS = {'sqlite_sequence', 'alembic_version', 'configuracoes_sistema'}
COLUNAS_SENSIVEIS = re.compile(r'senha|password|hash|token|secret|chave', re.IGNORECASE)

LEIAME = (
    "Exportação de dados - Acervo TI\r\n"
    "Gerada em {data}.\r\n\r\n"
    "Cada arquivo .csv é uma tabela do sistema (equipamentos, histórico, chamados, almoxarifado...).\r\n"
    "Abra no Excel: Dados > De Texto/CSV, separador ponto e vírgula, codificação UTF-8.\r\n"
    "Por segurança, senhas de usuários e configurações internas não são incluídas.\r\n"
)


def _celula_segura(valor):
    """Evita que o Excel execute uma célula de texto que comece com = + - @ (injeção de fórmula)."""
    if isinstance(valor, str) and valor[:1] in ('=', '+', '-', '@'):
        return "'" + valor
    return valor


def gerar_zip_de_dados(caminho_banco: str) -> bytes:
    conexao = sqlite3.connect(f"file:{caminho_banco}?mode=ro", uri=True)
    try:
        tabelas = [
            linha[0] for linha in conexao.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            if linha[0] not in TABELAS_IGNORADAS
        ]
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as pacote:
            pacote.writestr('LEIAME.txt', LEIAME.format(data=datetime.now().strftime('%d/%m/%Y %H:%M')))
            for tabela in tabelas:
                cursor = conexao.execute(f'SELECT * FROM "{tabela}"')
                nomes = [c[0] for c in cursor.description]
                manter = [i for i, nome in enumerate(nomes) if not COLUNAS_SENSIVEIS.search(nome)]
                texto = io.StringIO(newline='')
                escritor = csv.writer(texto, delimiter=';')
                escritor.writerow([nomes[i] for i in manter])
                for linha in cursor:
                    escritor.writerow([_celula_segura(linha[i]) for i in manter])
                # utf-8-sig: o Excel reconhece os acentos
                pacote.writestr(f'{tabela}.csv', texto.getvalue().encode('utf-8-sig'))
        return saida.getvalue()
    finally:
        conexao.close()
