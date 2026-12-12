"""Envia pendencias da fila offline para o Supabase."""

import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import requests
from supabase import create_client
from dotenv import load_dotenv

from migrar_notebooks_supabase import get_configuration
from supabase_login import get_supabase_client
from supabase_session import SupabaseSessionStore
from sync_queue import SyncQueue


BASE_DIR = Path(__file__).resolve().parent
_sync_health_lock = threading.Lock()
_sync_health = {
    "last_attempt": None,
    "last_success": None,
    "last_error": None,
}
SYNC_ORDER = (
    "ativo",
    "usuario",
    "sessao_uso",
    "historico",
    "problema",
    "agendamento",
    "almox_produto",
    "almox_movimentacao",
    "configuracao",
    "almox_produto_delete",
)


def get_sync_configuration():
    load_dotenv(BASE_DIR / ".env")
    url = os.getenv("SUPABASE_URL")
    anon_key = os.getenv("SUPABASE_ANON_KEY")
    if not url or not anon_key:
        raise RuntimeError("SUPABASE_URL e SUPABASE_ANON_KEY devem estar configurados.")
    return {
        "url": url.rstrip("/"),
        "anon_key": anon_key,
        "colegio_id": os.getenv("COLEGIO_ID"),
        "serial_pdv": os.getenv("PDV_SERIAL"),
        "chave_ativacao": os.getenv("PDV_CHAVE"),
    }


def get_access_token():
    stored_session = SupabaseSessionStore().load()
    if not stored_session:
        raise RuntimeError("Faça login com uma conta Supabase para sincronizar.")

    client = get_supabase_client()
    if client is None:
        raise RuntimeError("Cliente Supabase não configurado.")
    response = client.auth.refresh_session(stored_session["refresh_token"])
    if not response.session:
        raise RuntimeError("Sessão Supabase expirada. Faça login novamente.")

    SupabaseSessionStore().save(
        response.session.access_token,
        response.session.refresh_token,
    )
    return response.session.access_token


def _ordered_events(events):
    ordered = []
    for entity_type in SYNC_ORDER:
        for event in events:
            is_product_delete = (
                event["entity_type"] == "almox_produto"
                and event["operation"] == "delete"
            )
            if entity_type == "almox_produto_delete" and is_product_delete:
                ordered.append(event)
            elif entity_type == event["entity_type"] and not is_product_delete:
                ordered.append(event)
    return ordered


# Classificacao de uma recusa da nuvem:
#   EVENTO   : culpa do proprio dado (400, tenant errado, nao confirmado). Conta falha na hora.
#   INCERTO  : HTTP 500. Pode ser o dado ou a nuvem instavel; so conta falha se, na mesma
#              passada, outros eventos foram aceitos (prova de que a nuvem esta de pe).
#   SISTEMA  : sessao/licenca invalida, nuvem indisponivel, sem internet. Para o envio e
#              tenta de novo depois, como sempre. Nunca gera quarentena.
EVENTO, INCERTO, SISTEMA = "evento", "incerto", "sistema"


def _classificar_recusa(status_code, detalhe):
    if status_code == 400:
        return EVENTO
    if status_code == 403 and "tenant" in (detalhe or "").lower():
        return EVENTO
    if status_code == 500:
        return INCERTO
    return SISTEMA


def _enviar_lote(endpoint, configuration, token, device_license, batch):
    """Envia um lote. Devolve (ok, detalhe, classe_da_recusa)."""
    headers = {"apikey": configuration["anon_key"]}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = requests.post(
        endpoint,
        json={"events": batch, "device_license": device_license if not token else None},
        headers=headers,
        timeout=30,
    )
    if response.status_code != 200:
        try:
            detalhe = response.json().get("mensagem")
        except (ValueError, AttributeError):
            detalhe = None
        detalhe = detalhe or f"Edge Function recusou a sincronizacao: HTTP {response.status_code}"
        return False, detalhe, _classificar_recusa(response.status_code, detalhe)
    result = response.json()
    if not result.get("ok") or result.get("processed") != len(batch):
        return False, "Edge Function nao confirmou todas as operacoes.", EVENTO
    return True, None, None


def sync_with_edge_function(queue):
    events = queue.pending()
    if not events:
        return 0, 0

    configuration = get_sync_configuration()
    try:
        token = get_access_token()
    except Exception:
        token = None
    device_license = {
        "colegio_id": configuration.get("colegio_id"),
        "serial_pdv": configuration.get("serial_pdv"),
        "chave_ativacao": configuration.get("chave_ativacao"),
    }
    if not token and not all(device_license.values()):
        raise RuntimeError(
            "Sincronização requer uma sessão Supabase ou uma licença de instalação válida."
        )
    endpoint = f"{configuration['url']}/functions/v1/sincronizar-operacoes"
    ordered_events = _ordered_events(events)
    sent = 0

    for start in range(0, len(ordered_events), 100):
        batch = ordered_events[start:start + 100]
        ok, detalhe, classe = _enviar_lote(endpoint, configuration, token, device_license, batch)
        if ok:
            for event in batch:
                queue.remove(event["id"])
            sent += len(batch)
            continue
        if classe == SISTEMA:
            raise RuntimeError(detalhe)

        # O lote foi recusado por causa de algum evento. Reenvia um a um para que um evento
        # ruim nao trave os demais. O ruim soma falhas e, no limite, vai para a quarentena.
        aceitos_na_passada = 0
        falhas = []  # (evento, detalhe, classe)
        for event in batch:
            ok, detalhe, classe = _enviar_lote(endpoint, configuration, token, device_license, [event])
            if ok:
                queue.remove(event["id"])
                sent += 1
                aceitos_na_passada += 1
            elif classe == SISTEMA:
                raise RuntimeError(detalhe)
            else:
                falhas.append((event, detalhe, classe))

        incertos_sem_prova = []
        for event, detalhe, classe in falhas:
            if classe == EVENTO or aceitos_na_passada:
                queue.register_failure(event["id"], detalhe)
            else:
                incertos_sem_prova.append(detalhe)
        if incertos_sem_prova:
            # Nada foi aceito e a nuvem respondeu 500: pode ser a nuvem instavel. Nao pune os
            # eventos; deixa o erro aparecer no painel e tenta de novo no proximo ciclo.
            raise RuntimeError(incertos_sem_prova[0])
    return len(events), sent


def sync_assets(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [event for event in queue.pending() if event["entity_type"] == "ativo"]
    sent = 0

    for event in pending:
        if event["operation"] == "upsert":
            client.table("ativos").upsert(
                event["payload"],
                on_conflict="colegio_id,id",
            ).execute()
        else:
            client.table("ativos").delete().eq(
                "colegio_id", configuration["COLEGIO_ID"]
            ).eq("id", event["entity_id"]).execute()
        queue.remove(event["id"])
        sent += 1

    return len(pending), sent


def sync_sessions(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [event for event in queue.pending() if event["entity_type"] == "sessao_uso"]
    sent = 0

    for event in pending:
        client.table("sessoes_uso").upsert(
            event["payload"],
            on_conflict="colegio_id,source_id",
        ).execute()
        queue.remove(event["id"])
        sent += 1

    return len(pending), sent


def sync_history(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [event for event in queue.pending() if event["entity_type"] == "historico"]
    sent = 0

    for event in pending:
        client.table("historico").upsert(
            event["payload"],
            on_conflict="colegio_id,source_id",
        ).execute()
        queue.remove(event["id"])
        sent += 1

    return len(pending), sent


def sync_issues(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [event for event in queue.pending() if event["entity_type"] == "problema"]
    sent = 0

    for event in pending:
        client.table("problemas").upsert(
            event["payload"],
            on_conflict="colegio_id,source_id",
        ).execute()
        queue.remove(event["id"])
        sent += 1

    return len(pending), sent


def sync_bookings(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [event for event in queue.pending() if event["entity_type"] == "agendamento"]
    sent = 0

    for event in pending:
        client.table("agendamentos").upsert(
            event["payload"],
            on_conflict="colegio_id,source_id",
        ).execute()
        queue.remove(event["id"])
        sent += 1

    return len(pending), sent


def sync_storeroom_products(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [
        event for event in queue.pending()
        if event["entity_type"] == "almox_produto" and event["operation"] == "upsert"
    ]
    sent = 0

    for event in pending:
        client.table("almox_produtos").upsert(
            event["payload"], on_conflict="colegio_id,source_id"
        ).execute()
        queue.remove(event["id"])
        sent += 1

    return len(pending), sent


def sync_storeroom_movements(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [event for event in queue.pending() if event["entity_type"] == "almox_movimentacao"]
    sent = 0

    for event in pending:
        if event["operation"] == "upsert":
            client.table("almox_movimentacoes").upsert(
                event["payload"], on_conflict="colegio_id,source_id"
            ).execute()
        else:
            client.table("almox_movimentacoes").delete().eq(
                "colegio_id", configuration["COLEGIO_ID"]
            ).eq("source_id", event["entity_id"]).execute()
        queue.remove(event["id"])
        sent += 1

    return len(pending), sent


def sync_storeroom_product_deletions(queue):
    configuration = get_configuration()
    client = create_client(
        configuration["SUPABASE_URL"],
        configuration["SUPABASE_SERVICE_ROLE_KEY"],
    )
    pending = [
        event for event in queue.pending()
        if event["entity_type"] == "almox_produto" and event["operation"] == "delete"
    ]
    sent = 0
    for event in pending:
        client.table("almox_produtos").delete().eq(
            "colegio_id", configuration["COLEGIO_ID"]
        ).eq("source_id", event["entity_id"]).execute()
        queue.remove(event["id"])
        sent += 1
    return len(pending), sent


def sync_once(queue_path="sync_queue.db"):
    queue = SyncQueue(queue_path)
    try:
        return sync_with_edge_function(queue)
    finally:
        queue.close()


def start_periodic_sync(queue_path, interval_seconds, log: Callable[[str], None]):
    last_message = {"text": None}

    def run():
        stop_event = threading.Event()
        while True:
            attempted_at = datetime.now(timezone.utc).isoformat()
            with _sync_health_lock:
                _sync_health["last_attempt"] = attempted_at
            try:
                pending, sent = sync_once(queue_path)
                if pending:
                    log(f"Sincronizacao de ativos concluida: {sent}/{pending} pendencias enviadas.")
                with _sync_health_lock:
                    _sync_health["last_success"] = datetime.now(timezone.utc).isoformat()
                    _sync_health["last_error"] = None
                last_message["text"] = None
            except Exception as error:
                detail = str(error) or type(error).__name__
                message = f"Sincronizacao pendente indisponivel: {detail}"
                with _sync_health_lock:
                    _sync_health["last_error"] = detail
                # Evita spam no log: so registra de novo se a mensagem mudar.
                if message != last_message["text"]:
                    last_message["text"] = message
                    log(message)
            stop_event.wait(interval_seconds)

    worker = threading.Thread(target=run, name="supabase-sync", daemon=True)
    worker.start()
    return worker


def get_sync_health():
    with _sync_health_lock:
        return dict(_sync_health)


def main():
    pending, sent = sync_once()
    print(f"Pendencias de ativos encontradas: {pending}")
    print(f"Sincronizacao concluida. Pendencias enviadas: {sent}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Falha na sincronizacao: {error}", file=sys.stderr)
        sys.exit(1)