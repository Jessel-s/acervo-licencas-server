"""Fila persistente para sincronizar operacoes locais quando houver conexao."""

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List


def _pasta_do_sistema() -> str:
    """Mesma pasta que o app.py usa como `basedir`: ao lado do .exe (instalado) ou do codigo."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.abspath(os.path.dirname(__file__))


# Caminho COMPLETO da fila. Um caminho relativo dependeria da pasta de onde o sistema foi aberto
# (atalho sem "Iniciar em", inicializacao do Windows) e o evento deixaria de entrar no backup.
CAMINHO_PADRAO_FILA = os.path.join(_pasta_do_sistema(), "sync_queue.db")


# Depois de tantas falhas "do proprio evento" (nunca por falta de internet), o evento vai
# para a quarentena em vez de travar a fila inteira. Nada e apagado: fica guardado com o motivo.
MAX_FALHAS_ANTES_DA_QUARENTENA = 5


# Configuracoes que valem so para ESTE computador e por isso nao vao para o backup:
# a porta USB da fechadura muda de um PDV para outro (e ate de uma entrada USB para outra).
CONFIGURACOES_LOCAIS = frozenset({"porta_serial_iot"})


class SyncQueue:
    def __init__(self, db_path: str = CAMINHO_PADRAO_FILA) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.db_path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                operation TEXT NOT NULL CHECK (operation IN ('upsert', 'delete')),
                payload TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (entity_type, entity_id)
            )
            """
        )
        colunas = {row[1] for row in self.connection.execute("PRAGMA table_info(sync_queue)")}
        if "tentativas" not in colunas:
            self.connection.execute("ALTER TABLE sync_queue ADD COLUMN tentativas INTEGER NOT NULL DEFAULT 0")
        if "ultimo_erro" not in colunas:
            self.connection.execute("ALTER TABLE sync_queue ADD COLUMN ultimo_erro TEXT")
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_quarantine (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                operation TEXT NOT NULL,
                payload TEXT,
                motivo TEXT,
                tentativas INTEGER NOT NULL DEFAULT 0,
                quarentena_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (entity_type, entity_id)
            )
            """
        )
        self.connection.commit()

    def enqueue(self, entity_type: str, entity_id: str, operation: str, payload: Dict[str, Any] | None = None) -> None:
        if operation not in {"upsert", "delete"}:
            raise ValueError("A operacao deve ser 'upsert' ou 'delete'.")

        serialized_payload = json.dumps(payload, ensure_ascii=True, default=str) if payload else None
        self.connection.execute(
            """
            INSERT INTO sync_queue (entity_type, entity_id, operation, payload)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(entity_type, entity_id) DO UPDATE SET
                operation = excluded.operation,
                payload = excluded.payload,
                created_at = CURRENT_TIMESTAMP,
                tentativas = 0,
                ultimo_erro = NULL
            """,
            (entity_type, entity_id, operation, serialized_payload),
        )
        # Uma versao mais nova do mesmo registro substitui a que estava em quarentena.
        self.connection.execute(
            "DELETE FROM sync_quarantine WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        )
        self.connection.commit()

    def pending(self) -> List[Dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT id, entity_type, entity_id, operation, payload FROM sync_queue ORDER BY id"
        ).fetchall()
        return [
            {
                **dict(row),
                "payload": json.loads(row["payload"]) if row["payload"] else None,
            }
            for row in rows
        ]

    def pending_count(self) -> int:
        return self.connection.execute("SELECT COUNT(*) FROM sync_queue").fetchone()[0]

    def remove(self, queue_id: int) -> None:
        self.connection.execute("DELETE FROM sync_queue WHERE id = ?", (queue_id,))
        self.connection.commit()

    def register_failure(self, queue_id: int, motivo: str | None, limite: int = MAX_FALHAS_ANTES_DA_QUARENTENA) -> bool:
        """Conta uma falha do proprio evento. Ao atingir o limite, move-o para a quarentena
        (sem apagar nada) e devolve True; antes disso ele continua na fila e devolve False."""
        row = self.connection.execute(
            "SELECT entity_type, entity_id, operation, payload, tentativas FROM sync_queue WHERE id = ?",
            (queue_id,),
        ).fetchone()
        if row is None:
            return False
        tentativas = (row["tentativas"] or 0) + 1
        motivo = (motivo or "Recusado pela nuvem")[:500]
        if tentativas < limite:
            self.connection.execute(
                "UPDATE sync_queue SET tentativas = ?, ultimo_erro = ? WHERE id = ?",
                (tentativas, motivo, queue_id),
            )
            self.connection.commit()
            return False
        self.connection.execute(
            """
            INSERT INTO sync_quarantine (entity_type, entity_id, operation, payload, motivo, tentativas)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(entity_type, entity_id) DO UPDATE SET
                operation = excluded.operation, payload = excluded.payload, motivo = excluded.motivo,
                tentativas = excluded.tentativas, quarentena_em = CURRENT_TIMESTAMP
            """,
            (row["entity_type"], row["entity_id"], row["operation"], row["payload"], motivo, tentativas),
        )
        self.connection.execute("DELETE FROM sync_queue WHERE id = ?", (queue_id,))
        self.connection.commit()
        return True

    def quarantine_count(self) -> int:
        return self.connection.execute("SELECT COUNT(*) FROM sync_quarantine").fetchone()[0]

    def quarantine_items(self) -> List[Dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT entity_type, entity_id, operation, motivo, tentativas, quarentena_em FROM sync_quarantine ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]

    def requeue_quarantine(self) -> int:
        """Devolve os itens da quarentena para a fila (com a contagem de falhas zerada)."""
        rows = self.connection.execute(
            "SELECT id, entity_type, entity_id, operation, payload FROM sync_quarantine ORDER BY id"
        ).fetchall()
        for row in rows:
            self.connection.execute(
                """
                INSERT INTO sync_queue (entity_type, entity_id, operation, payload, tentativas, ultimo_erro)
                VALUES (?, ?, ?, ?, 0, NULL)
                ON CONFLICT(entity_type, entity_id) DO NOTHING
                """,
                (row["entity_type"], row["entity_id"], row["operation"], row["payload"]),
            )
            self.connection.execute("DELETE FROM sync_quarantine WHERE id = ?", (row["id"],))
        self.connection.commit()
        return len(rows)

    def close(self) -> None:
        self.connection.close()


def enqueue_asset(asset, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    queue = SyncQueue(queue_path)
    try:
        payload = None
        if operation == "upsert":
            payload = {
                "id": asset.id,
                "colegio_id": os.getenv("COLEGIO_ID"),
                "numero_carrinho": asset.numero_carrinho,
                "tipo": asset.tipo,
                "modelo": asset.modelo,
                "numero_serie": asset.numero_serie,
                "data_compra": asset.data_compra,
                "status": asset.status,
                "localizacao": asset.localizacao,
                "observacoes": asset.observacoes,
                "data_cadastro": asset.data_cadastro,
            }
        queue.enqueue("ativo", asset.id, operation, payload)
    finally:
        queue.close()


def enqueue_asset_removed(asset, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    """Registra a remocao local SEM apagar na nuvem.

    Envia um upsert marcando o ativo como 'Removido' e liberando o
    numero_carrinho (unique por colegio), para nao travar a fila quando o
    numero for reutilizado. O ativo e o historico continuam na nuvem.
    """
    payload = {
        "id": asset.id,
        "colegio_id": os.getenv("COLEGIO_ID"),
        "numero_carrinho": None,
        "tipo": asset.tipo,
        "modelo": asset.modelo,
        "numero_serie": asset.numero_serie,
        "data_compra": asset.data_compra,
        "status": "Removido",
        "localizacao": asset.localizacao,
        "observacoes": asset.observacoes,
        "data_cadastro": asset.data_cadastro,
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("ativo", asset.id, "upsert", payload)
    finally:
        queue.close()


def enqueue_session(session, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = {
        "colegio_id": os.getenv("COLEGIO_ID"),
        "source_id": str(session.id),
        "turma": session.turma,
        "professor": session.professor,
        "programa": session.programa,
        "data_inicio": session.data_inicio,
        "quantidade_notebooks": session.quantidade_notebooks,
        "observacoes": session.observacoes,
        "previsao_devolucao": session.previsao_devolucao,
        "usuario_movimentacao": session.usuario_movimentacao,
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("sessao_uso", str(session.id), "upsert", payload)
    finally:
        queue.close()


def enqueue_history(record, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = {
        "colegio_id": os.getenv("COLEGIO_ID"),
        "source_id": str(record.id),
        "id_etiqueta": record.id_etiqueta,
        "acao": record.acao,
        "usuario_movimentacao": record.usuario_movimentacao,
        "responsavel": record.responsavel,
        "data": record.data,
        "obs": record.obs,
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("historico", str(record.id), "upsert", payload)
    finally:
        queue.close()


def enqueue_issue(issue, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = {
        "colegio_id": os.getenv("COLEGIO_ID"),
        "source_id": str(issue.id),
        "ativo_id": issue.notebook_id,
        "tipo_problema": issue.tipo_problema,
        "descricao": issue.descricao,
        "data_registro": issue.data_registro,
        "responsavel": issue.responsavel,
        "status": issue.status,
        "prioridade": issue.prioridade,
        "categoria": issue.categoria,
        "parecer_tecnico": issue.parecer_tecnico,
        "local_incidente": issue.local_incidente,
        "data_resolucao": issue.data_resolucao,
        "tecnico": issue.tecnico,
        "data_inicio": issue.data_inicio,
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("problema", str(issue.id), "upsert", payload)
    finally:
        queue.close()


def enqueue_issue_progress(entry, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = {
        "colegio_id": os.getenv("COLEGIO_ID"),
        "source_id": str(entry.id),
        "problema_source_id": str(entry.problema_id),
        "tipo": entry.tipo,
        "texto": entry.texto,
        "usuario": entry.usuario,
        "data": entry.data,
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("problema_andamento", str(entry.id), "upsert", payload)
    finally:
        queue.close()


def enqueue_issue_part(part, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = {
        "colegio_id": os.getenv("COLEGIO_ID"),
        "source_id": str(part.id),
        "problema_source_id": str(part.problema_id),
        "produto_source_id": str(part.produto_id) if part.produto_id else None,
        "descricao": part.descricao,
        "quantidade": part.quantidade,
        "custo_unitario": part.custo_unitario,
        "usuario": part.usuario,
        "data": part.data,
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("problema_peca", str(part.id), "upsert", payload)
    finally:
        queue.close()


def enqueue_booking(booking, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = {
        "colegio_id": os.getenv("COLEGIO_ID"),
        "source_id": str(booking.id),
        "solicitante": booking.solicitante,
        "data_uso": booking.data_uso,
        "periodo": booking.periodo,
        "quantidade": booking.quantidade,
        "finalidade": booking.finalidade,
        "itens_reservados": booking.itens_reservados,
        "horario_retirada": booking.horario_retirada,
        "horario_devolucao": booking.horario_devolucao,
        "data_devolucao": getattr(booking, "data_devolucao", None),
        "status": booking.status,
        "data_criacao": booking.data_criacao,
        "registrado_por": booking.registrado_por,
        "codigo_reserva": booking.codigo_reserva,
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("agendamento", str(booking.id), "upsert", payload)
    finally:
        queue.close()


def enqueue_storeroom_address(address, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(address.id),
            "codigo": address.codigo,
            "deposito": address.deposito,
            "corredor": address.corredor,
            "prateleira": address.prateleira,
            "nivel": address.nivel,
            "posicao": address.posicao,
            "descricao": address.descricao,
            "ativo": address.ativo is not False,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_endereco", str(address.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_product(product, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(product.id),
            "sku": product.sku,
            "nome": product.nome,
            "categoria": product.categoria,
            "quantidade_atual": product.quantidade_atual,
            "estoque_minimo": product.estoque_minimo,
            "custo_unitario": product.custo_unitario,
            "unidade": getattr(product, "unidade", None) or "UN",
            "codigo_barras": getattr(product, "codigo_barras", None),
            "marca": getattr(product, "marca", None),
            "fornecedor": getattr(product, "fornecedor", None),
            "descricao": getattr(product, "descricao", None),
            "estoque_maximo": getattr(product, "estoque_maximo", None),
            "ativo": getattr(product, "ativo", None) is not False,
            "endereco_source_id": str(product.endereco_id) if getattr(product, "endereco_id", None) else None,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_produto", str(product.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_inventory(inventory, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(inventory.id),
            "codigo": inventory.codigo,
            "descricao": inventory.descricao,
            "escopo_tipo": inventory.escopo_tipo,
            "escopo_valor": inventory.escopo_valor,
            "cega": bool(inventory.cega),
            "status": inventory.status,
            "criado_por": inventory.criado_por,
            "criado_em": inventory.criado_em,
            "concluido_por": inventory.concluido_por,
            "concluido_em": inventory.concluido_em,
            "observacao": inventory.observacao,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_inventario", str(inventory.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_product_code(code, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(code.id),
            "produto_source_id": str(code.produto_id),
            "codigo": code.codigo,
            "origem": code.origem,
            "fornecedor": code.fornecedor,
            "criado_por": code.criado_por,
            "criado_em": code.criado_em,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_produto_codigo", str(code.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_supplier(supplier, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(supplier.id),
            "nome": supplier.nome,
            "documento": supplier.documento,
            "contato": supplier.contato,
            "telefone": supplier.telefone,
            "email": supplier.email,
            "observacao": supplier.observacao,
            "ativo": supplier.ativo is not False,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_fornecedor", str(supplier.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_receipt(receipt, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(receipt.id),
            "codigo": receipt.codigo,
            "fornecedor_source_id": str(receipt.fornecedor_id) if receipt.fornecedor_id else None,
            "documento": receipt.documento,
            "status": receipt.status,
            "criado_por": receipt.criado_por,
            "criado_em": receipt.criado_em,
            "concluido_por": receipt.concluido_por,
            "concluido_em": receipt.concluido_em,
            "observacao": receipt.observacao,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_recebimento", str(receipt.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_receipt_item(item, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(item.id),
            "recebimento_source_id": str(item.recebimento_id),
            "produto_source_id": str(item.produto_id),
            "quantidade_nota": item.quantidade_nota,
            "quantidade_conferida": item.quantidade_conferida,
            "endereco_source_id": str(item.endereco_id) if item.endereco_id else None,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_recebimento_item", str(item.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_inventory_item(item, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(item.id),
            "inventario_source_id": str(item.inventario_id),
            "produto_source_id": str(item.produto_id),
            "quantidade_sistema": item.quantidade_sistema,
            "quantidade_contada": item.quantidade_contada,
            "contado_por": item.contado_por,
            "contado_em": item.contado_em,
            "ajuste": item.ajuste,
            "observacao": item.observacao,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_inventario_item", str(item.id), operation, payload)
    finally:
        queue.close()


def enqueue_storeroom_movement(movement, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(movement.id),
            "produto_source_id": str(movement.produto_id),
            "tipo": movement.tipo,
            "quantidade": movement.quantidade,
            "usuario": movement.usuario,
            "destino_id": movement.destino_id,
            "data_movimentacao": movement.data_movimentacao,
            "observacao": movement.observacao,
            "motivo": getattr(movement, "motivo", None),
            "documento": getattr(movement, "documento", None),
            "setor": getattr(movement, "setor", None),
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("almox_movimentacao", str(movement.id), operation, payload)
    finally:
        queue.close()


def enqueue_user(user, operation: str = "upsert", queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    payload = None
    if operation == "upsert":
        last_login_val = None
        if hasattr(user.last_login, "isoformat"):
            last_login_val = user.last_login.isoformat()
        elif user.last_login:
            last_login_val = str(user.last_login)

        payload = {
            "colegio_id": os.getenv("COLEGIO_ID"),
            "source_id": str(user.id),
            "username": user.username,
            "password": user.password,
            "perm_movimentacao": bool(user.perm_movimentacao),
            "perm_cadastro": bool(user.perm_cadastro),
            "perm_config": bool(user.perm_config),
            "perm_kiosk": bool(user.perm_kiosk),
            "perm_chamados": bool(user.perm_chamados),
            "perm_ajuda": bool(user.perm_ajuda),
            "perm_almoxarifado": bool(user.perm_almoxarifado),
            "last_login": last_login_val,
        }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("usuario", str(user.id), operation, payload)
    finally:
        queue.close()


def enqueue_config(chave: str, valor, queue_path: str = CAMINHO_PADRAO_FILA) -> None:
    """Enfileira uma configuracao (upsert por colegio_id + chave). Nunca apaga na nuvem."""
    if chave in CONFIGURACOES_LOCAIS:
        return
    payload = {
        "colegio_id": os.getenv("COLEGIO_ID"),
        "chave": chave,
        "valor": None if valor is None else str(valor),
    }
    queue = SyncQueue(queue_path)
    try:
        queue.enqueue("configuracao", chave, "upsert", payload)
    finally:
        queue.close()
