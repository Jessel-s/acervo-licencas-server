import unittest

import sync_supabase
from sync_supabase import sync_once


class FakeTable:
    def __init__(self):
        self.payload = None
        self.conflict = None

    def upsert(self, payload, on_conflict):
        self.payload = payload
        self.conflict = on_conflict
        return self

    def execute(self):
        return self


class FakeClient:
    def __init__(self):
        self.table_instance = FakeTable()

    def table(self, name):
        self.table_name = name
        return self.table_instance


class FakeQueue:
    def __init__(self):
        self.removed = []

    def pending(self):
        return [{
            "id": 1,
            "entity_type": "ativo",
            "entity_id": "99999",
            "operation": "upsert",
            "payload": {"id": "99999", "colegio_id": "tenant"},
        }]

    def remove(self, queue_id):
        self.removed.append(queue_id)


class SyncSupabaseTests(unittest.TestCase):
    def test_sync_once_closes_queue_after_synchronizing(self):
        import sync_supabase

        class Queue:
            closed = False

            def close(self):
                self.closed = True

        queue = Queue()
        original_queue = sync_supabase.SyncQueue
        original_sync_with_edge_function = sync_supabase.sync_with_edge_function
        try:
            sync_supabase.SyncQueue = lambda _: queue
            sync_supabase.sync_with_edge_function = lambda _: (2, 2)

            self.assertEqual(sync_once("temporary.db"), (2, 2))
            self.assertTrue(queue.closed)
        finally:
            sync_supabase.SyncQueue = original_queue
            sync_supabase.sync_with_edge_function = original_sync_with_edge_function

    def test_edge_function_sync_removes_events_after_confirmation(self):
        queue = FakeQueue()
        calls = []
        original_configuration = sync_supabase.get_sync_configuration
        original_token = sync_supabase.get_access_token
        original_post = sync_supabase.requests.post
        try:
            sync_supabase.get_sync_configuration = lambda: {"url": "https://example.test", "anon_key": "anon"}
            sync_supabase.get_access_token = lambda: "token"
            sync_supabase.requests.post = lambda *args, **kwargs: calls.append((args, kwargs)) or type(
                "Response", (), {"status_code": 200, "json": lambda _: {"ok": True, "processed": 1}}
            )()

            pending, sent = sync_supabase.sync_with_edge_function(queue)

            self.assertEqual((pending, sent), (1, 1))
            self.assertEqual(queue.removed, [1])
            self.assertEqual(calls[0][0][0], "https://example.test/functions/v1/sincronizar-operacoes")
            self.assertEqual(calls[0][1]["headers"]["Authorization"], "Bearer token")
        finally:
            sync_supabase.get_sync_configuration = original_configuration
            sync_supabase.get_access_token = original_token
            sync_supabase.requests.post = original_post

    def test_edge_function_sync_falls_back_to_installation_license(self):
        queue = FakeQueue()
        calls = []
        original_configuration = sync_supabase.get_sync_configuration
        original_token = sync_supabase.get_access_token
        original_post = sync_supabase.requests.post
        try:
            sync_supabase.get_sync_configuration = lambda: {
                "url": "https://example.test",
                "anon_key": "anon",
                "colegio_id": "tenant",
                "serial_pdv": "PDV-001",
                "chave_ativacao": "license-key",
            }
            sync_supabase.get_access_token = lambda: (_ for _ in ()).throw(
                RuntimeError("No Supabase login")
            )
            sync_supabase.requests.post = lambda *args, **kwargs: calls.append((args, kwargs)) or type(
                "Response", (), {"status_code": 200, "json": lambda _: {"ok": True, "processed": 1}}
            )()

            pending, sent = sync_supabase.sync_with_edge_function(queue)

            self.assertEqual((pending, sent), (1, 1))
            self.assertEqual(queue.removed, [1])
            payload = calls[0][1]["json"]
            self.assertEqual(payload["device_license"]["serial_pdv"], "PDV-001")
            self.assertEqual(payload["device_license"]["chave_ativacao"], "license-key")
            self.assertNotIn("Authorization", calls[0][1]["headers"])
        finally:
            sync_supabase.get_sync_configuration = original_configuration
            sync_supabase.get_access_token = original_token
            sync_supabase.requests.post = original_post
