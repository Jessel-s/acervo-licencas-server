"""Backfill unico: coloca na fila de sincronizacao os dados locais antigos.

NAO fala com o Supabase e NAO apaga nada. Le o banco local (somente leitura) e
enfileira em sync_queue.db usando as mesmas funcoes enqueue_* do sistema. Quem
envia e a sincronizacao normal do app (upsert idempotente por colegio_id + id /
source_id), em lotes de 100 e na ordem correta.

Uso (na pasta do projeto):
    python backfill_supabase.py             # dry-run: so mostra o que faria
    python backfill_supabase.py --apply     # faz backup e enfileira
    python backfill_supabase.py --apply --sem-usuarios   # nao envia usuarios/hashes
"""

import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from sync_queue import (
    SyncQueue,
    enqueue_asset,
    CONFIGURACOES_LOCAIS,
    enqueue_config,
    enqueue_booking,
    enqueue_history,
    enqueue_issue,
    enqueue_issue_part,
    enqueue_issue_progress,
    enqueue_session,
    enqueue_storeroom_movement,
    enqueue_storeroom_address,
    enqueue_storeroom_inventory,
    enqueue_storeroom_inventory_item,
    enqueue_storeroom_product_code,
    enqueue_storeroom_receipt,
    enqueue_storeroom_receipt_item,
    enqueue_storeroom_supplier,
    enqueue_storeroom_product,
    enqueue_user,
)

BASE_DIR = Path(__file__).resolve().parent

# (rotulo, tabela, funcao de enfileirar, ordem de envio ja garantida pela sync)
ENTIDADES = (
    ("ativo", "notebooks", enqueue_asset),
    ("usuario", "usuarios", enqueue_user),
    ("sessao_uso", "sessoes_uso", enqueue_session),
    ("historico", "historico", enqueue_history),
    ("problema", "problemas", enqueue_issue),
    ("problema_andamento", "problema_andamentos", enqueue_issue_progress),
    ("problema_peca", "problema_pecas", enqueue_issue_part),
    ("agendamento", "agendamentos", enqueue_booking),
    ("almox_endereco", "almox_enderecos", enqueue_storeroom_address),
    ("almox_fornecedor", "almox_fornecedores", enqueue_storeroom_supplier),
    ("almox_produto", "almox_produtos", enqueue_storeroom_product),
    ("almox_produto_codigo", "almox_produto_codigos", enqueue_storeroom_product_code),
    ("almox_movimentacao", "almox_movimentacoes", enqueue_storeroom_movement),
    ("almox_recebimento", "almox_recebimentos", enqueue_storeroom_receipt),
    ("almox_recebimento_item", "almox_recebimento_itens", enqueue_storeroom_receipt_item),
    ("almox_inventario", "almox_inventarios", enqueue_storeroom_inventory),
    ("almox_inventario_item", "almox_inventario_itens", enqueue_storeroom_inventory_item),
    ("configuracao", "configuracoes_sistema", lambda linha, queue_path: enqueue_config(linha.chave, linha.valor, queue_path)),
)


def abrir_somente_leitura(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def carregar_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(BASE_DIR / ".env")
    except ImportError:
        pass


def ler_linhas(conn, tabela):
    # configuracoes_sistema nao tem coluna id (a chave primaria e "chave").
    ordem = "chave" if tabela == "configuracoes_sistema" else "id"
    return [SimpleNamespace(**dict(row)) for row in conn.execute(f"SELECT * FROM {tabela} ORDER BY {ordem}")]


def verificar(conn, dados):
    """Retorna lista de problemas que fariam a nuvem rejeitar o lote."""
    problemas = []
    ativos = dados["notebooks"]
    ids_ativos = {a.id for a in ativos}
    numeros = {}
    for a in ativos:
        if not a.id:
            problemas.append("ativo sem id")
        if a.numero_carrinho is not None:
            numeros.setdefault(a.numero_carrinho, []).append(a.id)
    for numero, ids in numeros.items():
        if len(ids) > 1:
            problemas.append(f"numero_carrinho {numero} repetido nos ativos {ids} (unique na nuvem)")
    ids_produtos = {p.id for p in dados["almox_produtos"]}
    for m in dados["almox_movimentacoes"]:
        if m.produto_id not in ids_produtos:
            problemas.append(f"movimentacao {m.id} aponta para produto inexistente {m.produto_id} (FK na nuvem)")
    skus = {}
    for p in dados["almox_produtos"]:
        skus.setdefault(p.sku, []).append(p.id)
    for sku, ids in skus.items():
        if sku and len(ids) > 1:
            problemas.append(f"sku '{sku}' repetido nos produtos {ids} (unique na nuvem)")
    usernames = {}
    for u in dados["usuarios"]:
        usernames.setdefault(u.username, []).append(u.id)
    for nome, ids in usernames.items():
        if len(ids) > 1:
            problemas.append(f"username '{nome}' repetido nos usuarios {ids} (unique na nuvem)")
    return problemas


def separar_problemas_orfaos(dados):
    """Chamados cujo ativo nao existe localmente (ou sem ativo).

    Na nuvem, problemas.ativo_id tem FK para ativos: um ativo inexistente faria o
    lote inteiro ser rejeitado e travaria a fila. ativo_id vazio (NULL) e aceito.
    """
    ids_ativos = {a.id for a in dados["notebooks"]}
    validos, orfaos = [], []
    for p in dados["problemas"]:
        if p.notebook_id is None or p.notebook_id in ids_ativos:
            validos.append(p)
        else:
            orfaos.append(p)
    return validos, orfaos


def fazer_backup(db_path: Path, queue_path: Path) -> Path:
    destino = BASE_DIR / "backups"
    destino.mkdir(exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    copia_db = destino / f"pre_backfill_{carimbo}_{db_path.name}"
    origem = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    alvo = sqlite3.connect(copia_db)
    try:
        origem.backup(alvo)
    finally:
        alvo.close()
        origem.close()
    if queue_path.exists():
        shutil.copy2(queue_path, destino / f"pre_backfill_{carimbo}_{queue_path.name}")
    return copia_db


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="enfileira de verdade (padrao: dry-run)")
    parser.add_argument("--sem-usuarios", action="store_true", help="nao envia a tabela de usuarios")
    parser.add_argument("--orfaos-como-nulo", action="store_true",
                        help="envia chamados de ativos inexistentes com ativo_id vazio (padrao: nao envia)")
    parser.add_argument("--db", default=str(BASE_DIR / "patrimonio_ti.db"))
    parser.add_argument("--queue", default=str(BASE_DIR / "sync_queue.db"))
    args = parser.parse_args(argv)

    carregar_env()
    if not os.getenv("COLEGIO_ID"):
        print("ERRO: COLEGIO_ID nao definido (.env). Sem ele os eventos seriam rejeitados pela nuvem.")
        return 2

    db_path, queue_path = Path(args.db), Path(args.queue)
    if not db_path.exists():
        print(f"ERRO: banco local nao encontrado: {db_path}")
        return 2

    conn = abrir_somente_leitura(db_path)
    try:
        dados = {tabela: ler_linhas(conn, tabela) for _, tabela, _ in ENTIDADES}
    finally:
        conn.close()

    dados["configuracoes_sistema"] = [
        c for c in dados["configuracoes_sistema"] if c.chave not in CONFIGURACOES_LOCAIS
    ]
    problemas_validos, orfaos = separar_problemas_orfaos(dados)
    if orfaos and args.orfaos_como_nulo:
        dados["problemas"] = problemas_validos + [SimpleNamespace(**{**vars(p), "notebook_id": None}) for p in orfaos]
    else:
        dados["problemas"] = problemas_validos

    print(f"Modo: {'APLICAR' if args.apply else 'DRY-RUN (nada sera gravado)'}")
    print(f"Cliente (COLEGIO_ID): {os.getenv('COLEGIO_ID')}")
    if orfaos:
        ids = ", ".join(str(p.id) for p in orfaos)
        destino = "enviados com ativo_id vazio" if args.orfaos_como_nulo else "NAO enviados (continuam so no banco local)"
        print(f"Aviso: {len(orfaos)} chamado(s) apontam para ativo inexistente (ids {ids}): {destino}.")
    total = 0
    for rotulo, tabela, _ in ENTIDADES:
        if args.sem_usuarios and tabela == "usuarios":
            print(f"  {rotulo:<20} {len(dados[tabela]):>5}  (ignorado: --sem-usuarios)")
            continue
        print(f"  {rotulo:<20} {len(dados[tabela]):>5}")
        total += len(dados[tabela])
    print(f"Total de eventos a enfileirar: {total}")

    problemas = verificar(None, dados)
    if problemas:
        print("\nPROBLEMAS que a nuvem rejeitaria (corrija antes de aplicar):")
        for texto in problemas:
            print(f"  - {texto}")
        return 1
    print("Verificacoes de chaves e referencias: OK")

    if not args.apply:
        print("\nDry-run concluido. Use --apply para enfileirar.")
        return 0

    copia = fazer_backup(db_path, queue_path)
    print(f"\nBackup criado: {copia}")
    fila_antes = SyncQueue(str(queue_path))
    try:
        antes = fila_antes.pending_count()
    finally:
        fila_antes.close()

    for rotulo, tabela, enfileirar in ENTIDADES:
        if args.sem_usuarios and tabela == "usuarios":
            continue
        for linha in dados[tabela]:
            enfileirar(linha, queue_path=str(queue_path))

    fila_depois = SyncQueue(str(queue_path))
    try:
        depois = fila_depois.pending_count()
    finally:
        fila_depois.close()
    print(f"Fila: {antes} -> {depois} eventos pendentes. O app envia ao Supabase no proximo ciclo (60 s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
