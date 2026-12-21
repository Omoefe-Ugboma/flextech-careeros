"""Security headers on every response (API, frontend files and errors).

A route that sets one of these headers itself keeps its own value (the
CV download, for example, sets its own Content-Disposition and
Cache-Control). Pure ASGI, so streaming responses are not buffered.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The production frontend is served from the API's own origin (app.serve)
# and loads nothing from elsewhere. style-src allows inline style
# attributes, which React components use; scripts stay 'self' only.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

BASE_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    # Reset and verification links carry their token in the URL: never
    # send it to another site in a Referer header.
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "cross-origin-opener-policy": "same-origin",
    "content-security-policy": CONTENT_SECURITY_POLICY,
}

# Sent only when the deployment is HTTPS (COOKIE_SECURE): a browser that
# sees it refuses plain HTTP to this host for a year.
HSTS = "max-age=31536000"


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, https: bool) -> None:
        self.app = app
        self.headers = dict(BASE_HEADERS)
        if https:
            self.headers["strict-transport-security"] = HSTS
        self.encoded = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in self.headers.items()]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {name.lower() for name, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [
                    (name, value) for name, value in self.encoded if name not in existing
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)
