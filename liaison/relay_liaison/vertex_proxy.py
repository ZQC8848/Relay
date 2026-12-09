"""A local OpenAI-compatible endpoint in front of the model on Google Cloud.

Hermes' custom provider sends a fixed API key. The platform wants a Google access token
that expires within the hour. This proxy listens on localhost only, attaches a fresh token
to each request, pins the model, and passes everything else through, streaming included.

    VERTEX_PROJECT=<project> VERTEX_MODEL=deepseek-ai/deepseek-v4.1-flash-maas python -m relay_liaison.vertex_proxy
"""
import json
import os
import re

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from .vertex import GoogleToken, vertex_url


def build_proxy(project: str, model: str, http: httpx.AsyncClient | None = None) -> Starlette:
    http = http or httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10))
    tokens = GoogleToken(http)
    # `tools` is every tool name the agent has offered the model: the evidence of what it can call.
    stats = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "tools": []}

    def count(text: str) -> None:
        for key in ("prompt_tokens", "completion_tokens"):
            found = re.findall(rf'"{key}"\s*:\s*(\d+)', text)
            stats[key] += int(found[-1]) if found else 0

    async def chat(request):
        try:
            body = json.loads(await request.body())
        except ValueError:
            return JSONResponse({"error": {"message": "body is not JSON"}}, status_code=400)
        body["model"] = model  # whatever name the client used, one model is served
        try:
            headers = {"authorization": f"Bearer {await tokens.get()}", "content-type": "application/json"}
        except RuntimeError as e:  # 401, so the agent stops at once and does not retry
            return JSONResponse({"error": {"message": str(e), "type": "authentication_error"}}, status_code=401)
        stats["requests"] += 1
        offered = {t.get("function", {}).get("name") for t in body.get("tools") or [] if isinstance(t, dict)}
        stats["tools"] = sorted(set(stats["tools"]) | {name for name in offered if name})
        if body.get("stream"):
            body.setdefault("stream_options", {"include_usage": True})
            upstream = await http.send(http.build_request("POST", vertex_url(project), json=body, headers=headers), stream=True)

            async def relay():
                tail = b""
                try:
                    async for chunk in upstream.aiter_bytes():  # decoded: the upstream may compress, the client is told nothing of it
                        tail = (tail + chunk)[-4096:]
                        yield chunk
                finally:
                    await upstream.aclose()
                    count(tail.decode("utf-8", "replace"))  # the usage block rides on the last event

            return StreamingResponse(relay(), status_code=upstream.status_code, media_type=upstream.headers.get("content-type", "text/event-stream"))
        upstream = await http.post(vertex_url(project), json=body, headers=headers)
        count(upstream.text)
        return Response(upstream.content, status_code=upstream.status_code, media_type="application/json")

    async def models(_request):
        return JSONResponse({"object": "list", "data": [{"id": model, "object": "model", "owned_by": "google-cloud"}]})

    async def health(_request):
        return JSONResponse({"ok": True, "model": model, **stats})

    return Starlette(routes=[Route("/v1/chat/completions", chat, methods=["POST"]), Route("/v1/models", models), Route("/health", health)])


if __name__ == "__main__":
    app = build_proxy(os.environ.get("VERTEX_PROJECT") or os.environ["GOOGLE_CLOUD_PROJECT"], os.environ.get("VERTEX_MODEL", "deepseek-ai/deepseek-v4.1-flash-maas"))
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PROXY_PORT", "8791")), log_level="warning")
