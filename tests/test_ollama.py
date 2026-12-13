import json
import unittest

import httpx

from llm.ollama_client import OllamaClient, OllamaModelNotFound, OllamaTimeout, OllamaUnavailable


class OllamaClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_uses_json_mode_and_seed(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"message": {"content": '{"action":"idle"}'}})

        client = OllamaClient(model="qwen2.5:3b", transport=httpx.MockTransport(handler), retries=0)
        result = await client.chat("system", "prompt")
        self.assertEqual(result, '{"action":"idle"}')
        self.assertEqual(len(requests), 1)
        request = requests[0]
        self.assertEqual(request.url.path, "/api/chat")
        payload = json.loads(request.content)
        self.assertEqual(payload["model"], "qwen2.5:3b")
        self.assertEqual(payload["format"], "json")
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["messages"], [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "prompt"},
        ])
        self.assertEqual(payload["options"]["seed"], 42)

    async def test_retries_transient_errors_once(self):
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(503, json={"error": "busy"})
            return httpx.Response(200, json={"message": {"content": '{"action":"eat"}'}})

        client = OllamaClient(transport=httpx.MockTransport(handler), retries=1, retry_delay_seconds=0)
        self.assertEqual(await client.chat("system", "prompt"), '{"action":"eat"}')
        self.assertEqual(calls, 2)

    async def test_timeout_is_reported(self):
        def handler(request):
            raise httpx.ReadTimeout("slow", request=request)

        client = OllamaClient(transport=httpx.MockTransport(handler), retries=0)
        with self.assertRaises(OllamaTimeout):
            await client.chat("system", "prompt")

    async def test_connection_error_is_reported(self):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        client = OllamaClient(transport=httpx.MockTransport(handler), retries=0)
        with self.assertRaises(OllamaUnavailable):
            await client.chat("system", "prompt")

    async def test_missing_model_is_reported(self):
        def handler(request):
            return httpx.Response(404, json={"error": "model 'qwen2.5:3b' not found"})

        client = OllamaClient(transport=httpx.MockTransport(handler), retries=0)
        with self.assertRaises(OllamaModelNotFound):
            await client.chat("system", "prompt")

    async def test_health_checks_model_list(self):
        def handler(request):
            self.assertEqual(request.url.path, "/api/tags")
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})

        client = OllamaClient(transport=httpx.MockTransport(handler), retries=0)
        self.assertEqual(await client.check_model(), ["qwen2.5:3b"])

    async def test_generate_endpoint_is_supported(self):
        def handler(request):
            self.assertEqual(request.url.path, "/api/generate")
            payload = json.loads(request.content)
            self.assertEqual(payload["format"], "json")
            return httpx.Response(200, json={"response": '{"action":"rest"}'})

        client = OllamaClient(transport=httpx.MockTransport(handler), retries=0)
        self.assertEqual(await client.generate("prompt", system="system"), '{"action":"rest"}')


if __name__ == "__main__":
    unittest.main()
