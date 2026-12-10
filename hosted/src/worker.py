"""Cloudflare entrypoint for the public, stateless ICD service."""

from urllib.parse import urlsplit

from js import Object
from mcp.server.transport_security import TransportSecuritySettings
from pyodide.ffi import to_js
from workers import Request, Response, WorkerEntrypoint, asgi

from release_data import EXAMPLE_JSON, EXAMPLE_XML, SERVER_NAME, SERVICE_URL, SOURCE_URL, VERSION


MAX_REQUEST_BYTES = 160 * 1024
PUBLIC_HOST = urlsplit(SERVICE_URL).hostname
HOSTS = [PUBLIC_HOST, f"{PUBLIC_HOST}:443", "127.0.0.1:*", "localhost:*"]
ORIGINS = [SERVICE_URL.rstrip("/"), "http://127.0.0.1:*", "http://localhost:*"]
TRANSPORT_SECURITY = TransportSecuritySettings(allowed_hosts=HOSTS, allowed_origins=ORIGINS)
NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

PAGES = {
    "/": (
        "Verint ICD Category Tools",
        f"""
        <p>Validate a Speech Analytics term list or build, inspect, and convert a sanitized category
        export. Use the local skill with production exports and destination-project templates.</p>
        <h2>Connect an MCP client</h2>
        <p>Use Streamable HTTP with no sign-in at <code>{SERVICE_URL}mcp</code>.</p>
        <p>Try the <a href="/examples/category.json">example term list</a> and
        <a href="/examples/template.xml">fictional XML template</a>. The fictional template demonstrates
        the file format. Use your destination-project template for a real import.</p>
        """,
    ),
    "/privacy": (
        "Privacy",
        """
        <p>Open Informatics operates this public service for fictional and sanitized category data.
        Use the local skill for production exports, transcripts, personal information, private terms,
        and internal project identifiers.</p>
        <p>The Worker processes arguments and results in memory during each call. The service
        has no accounts, cookies, file storage, or tool-payload logs. It sends responses with a
        no-store cache directive. Cloudflare processes network metadata and uses the connection
        IP for rate limiting.</p>
        <p>Your MCP client and Cloudflare apply their own privacy and retention policies.
        For a privacy question, use the <a href="https://open-informatics.org/">contact information
        on Open Informatics</a>. Keep confidential details out of public issues.</p>
        """,
    ),
    "/terms": (
        "Service terms",
        """
        <p>Open Informatics provides this independent tool for administering Verint Speech Analytics
        categories. The tool is unaffiliated with Verint. Use the service only with data you have
        permission to share and exclude production exports and confidential information.</p>
        <p>The service checks file structure and category term limits. Review the exact terms,
        ranking settings, and filters, then run Test Category in your destination project before
        activating or publishing a category. The service is provided as is.</p>
        <p>The source code is distributed under the repository's
        <a href="https://github.com/ajhcs/verint-icd-skill/blob/main/LICENSE">MIT License</a>.</p>
        """,
    ),
}


def page(title: str, main: str) -> Response:
    html = f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Open Informatics</title>
<header><a href="/">Verint ICD Category Tools</a> · <a href="https://open-informatics.org/">Open Informatics</a></header>
<main><h1>{title}</h1>{main}</main>
<footer><a href="/privacy">Privacy</a> · <a href="/terms">Terms</a> ·
<a href="{SOURCE_URL}/issues">Support</a> · <a href="{SOURCE_URL}">Source</a></footer>
</html>"""
    return Response(
        html,
        headers={
            **NO_STORE,
            "Content-Type": "text/html; charset=utf-8",
            "Content-Security-Policy": "default-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
        },
    )


async def read_body(request: Request) -> bytes | None:
    # The Cloudflare ASGI adapter buffers its input. Bound the raw stream before passing it in.
    try:
        if int(request.headers.get("content-length", "0")) > MAX_REQUEST_BYTES:
            return None
    except ValueError:
        return None
    if not request.body:
        return b""

    body = bytearray()
    reader = request.body.getReader()
    try:
        while True:
            part = await reader.read()
            if part.done:
                return bytes(body)
            if len(body) + part.value.byteLength > MAX_REQUEST_BYTES:
                await reader.cancel()
                return None
            body.extend(part.value.to_bytes())
    finally:
        reader.releaseLock()


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        url = urlsplit(request.url)
        if url.path == "/mcp":
            return await self.handle_mcp(request, url)
        if request.method != "GET":
            return Response("Method not allowed", status=405, headers={**NO_STORE, "Allow": "GET"})
        if url.path == "/healthz":
            return Response.json({"status": "ok", "name": SERVER_NAME, "version": VERSION}, headers=NO_STORE)
        if url.path in PAGES:
            return page(*PAGES[url.path])
        if url.path == "/examples/category.json":
            return Response(EXAMPLE_JSON, headers={**NO_STORE, "Content-Type": "application/json"})
        if url.path == "/examples/template.xml":
            return Response(
                EXAMPLE_XML,
                headers={
                    **NO_STORE,
                    "Content-Type": "application/xml",
                    "Content-Disposition": 'attachment; filename="template.xml"',
                },
            )
        if url.path == "/.well-known/openai-apps-challenge":
            challenge = getattr(self.env, "OPENAI_APPS_CHALLENGE", None)
            if challenge:
                return Response(challenge, headers={**NO_STORE, "Content-Type": "text/plain; charset=utf-8"})
        return Response("Not found", status=404, headers=NO_STORE)

    async def handle_mcp(self, request, url):
        headers = request.headers
        origin = headers.get("origin")
        if origin is not None and origin != f"{url.scheme}://{url.netloc}":
            return Response("Invalid origin", status=403, headers=NO_STORE)
        if request.method != "POST":
            return Response("Use POST for MCP", status=405, headers={**NO_STORE, "Allow": "POST"})
        if url.query:
            return Response("Send MCP arguments in the request body", status=400, headers=NO_STORE)
        if headers.get("content-encoding", "identity").lower() != "identity":
            return Response("Use an uncompressed JSON request", status=415, headers=NO_STORE)

        key = headers.get("cf-connecting-ip", "local")
        rate = await self.env.REQUEST_LIMIT.limit(to_js({"key": key}, dict_converter=Object.fromEntries))
        if not rate.success:
            return Response("Rate limit exceeded", status=429, headers={**NO_STORE, "Retry-After": "60"})
        body = await read_body(request)
        if body is None:
            return Response("MCP request exceeds 160 KiB", status=413, headers=NO_STORE)

        bounded_request = Request(request.url, method="POST", headers=list(headers.items()), body=body)
        # The SDK draws entropy when it constructs the server. Cloudflare permits this per request.
        from tools import server

        app = server.streamable_http_app(
            stateless_http=True,
            json_response=True,
            max_request_body_size=MAX_REQUEST_BYTES,
            transport_security=TRANSPORT_SECURITY,
        )
        result = await asgi.fetch(app, bounded_request, self.env)
        for name, value in NO_STORE.items():
            result.headers.set(name, value)
        return result
