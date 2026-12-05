"""Relay the reference fork's optional native embeddings without sharing credentials."""
import asyncio
import json
import sys
import threading
import httpx
from unittest.mock import patch

MODEL = 'text-embedding-3-small'


class CellRelay:
    def __init__(self):
        self.lock = threading.Lock()
        self.searches = []

    def exchange(self, event):
        with self.lock:
            print(json.dumps(event), flush=True)
            return json.loads(sys.stdin.readline())

    def install(self, stack, reference, enabled):
        async def chat(client, request, **kwargs):
            if str(request.url) != 'https://api.openai.com/v1/chat/completions':
                raise ValueError('Unexpected chat destination')
            reply = await asyncio.to_thread(self.exchange, {'request': json.loads(request.content)})
            return httpx.Response(reply['status'], request=request, json=reply['data'])
        stack.enter_context(patch.object(httpx.AsyncClient, 'send', chat))
        if reference:
            from server.services.execution import search
            if not enabled:
                stack.enter_context(patch.object(search, 'openai_embedder', return_value=None))
                return
            native = search._semantic_scores
            def counted(*args, **kwargs):
                scores = native(*args, **kwargs)
                self.searches.append(len(scores))
                return scores
            stack.enter_context(patch.object(search, '_semantic_scores', counted))

            def embed(client, request, **kwargs):
                if str(request.url) != 'https://api.openai.com/v1/embeddings':
                    raise ValueError('Unexpected embedding destination')
                reply = self.exchange({'embeddings': json.loads(request.content)})
                return httpx.Response(reply['status'], request=request, json=reply['data'])
            stack.enter_context(patch.object(httpx.Client, 'send', embed))


class ProviderEmbeddings:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0
        self.tokens = 0

    def request(self, payload, key, ledger, cap, adjust):
        if payload.get('model') != MODEL or not isinstance(payload.get('input'), list):
            raise ValueError('Unexpected embedding request')
        reserve = (len(json.dumps(payload).encode()) + 2048) * 0.02 / 1e6
        adjust(ledger, reserve, cap)
        resp = httpx.post('https://api.openai.com/v1/embeddings', json={'model': MODEL, 'input': payload['input']},
                          headers={'Authorization': 'Bearer ' + key}, timeout=90)
        resp.raise_for_status()
        data = resp.json()
        assert data['model'] == MODEL and len(data['data']) == len(payload['input'])
        tokens = data['usage']['total_tokens']
        adjust(ledger, tokens * .02 / 1e6 - reserve, cap)
        with self.lock:
            self.calls += 1
            self.tokens += tokens
        return {'status': resp.status_code, 'data': data}
