"""Response compression — JSON only (Phase 5).

Why not Starlette's ``GZipMiddleware``? It compresses **every** body,
including ``text/event-stream``. A gzipped SSE stream is buffered by
proxies and by several mobile HTTP stacks, which turns live token
streaming into "wait, then everything at once" — exactly what the chat
UI must not do.

So this middleware only compresses ``application/json`` bodies above
``minimum_size``. Lists (conversations, tasks, approvals, data pages)
are the payloads that matter: a 100-conversation page is ~40KB of JSON
and ~6KB on the wire.
"""
import gzip

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class JsonGZipMiddleware:
    def __init__(self, app: ASGIApp, minimum_size: int = 1024, compresslevel: int = 6) -> None:
        self.app = app
        self.minimum_size = minimum_size
        self.compresslevel = compresslevel

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        accept = Headers(scope=scope).get("accept-encoding", "")
        if "gzip" not in accept.lower():
            return await self.app(scope, receive, send)

        start: Message | None = None
        chunks: list[bytes] = []
        compress = False

        async def send_wrapper(message: Message) -> None:
            nonlocal start, compress

            if message["type"] == "http.response.start":
                start = message
                headers = MutableHeaders(scope=message)
                ctype = headers.get("content-type", "")
                compress = "application/json" in ctype and "content-encoding" not in headers
                if not compress:
                    await send(message)
                return

            if message["type"] == "http.response.body" and compress:
                chunks.append(message.get("body", b""))
                if message.get("more_body", False) or start is None:
                    return
                raw = b"".join(chunks)
                headers = MutableHeaders(scope=start)
                if len(raw) < self.minimum_size:
                    headers["content-length"] = str(len(raw))
                    await send(start)
                    await send({"type": "http.response.body", "body": raw})
                    return
                packed = gzip.compress(raw, compresslevel=self.compresslevel)
                headers["content-encoding"] = "gzip"
                headers["content-length"] = str(len(packed))
                headers.add_vary_header("accept-encoding")
                await send(start)
                await send({"type": "http.response.body", "body": packed})
                return

            await send(message)

        await self.app(scope, receive, send_wrapper)
