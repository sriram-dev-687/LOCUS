"""Separate bearer or OAuth access-token boundaries for optional transports."""

import os
from pathlib import Path
from secrets import compare_digest

import jwt
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import Response


class Access:
    def __init__(self, app, scope):
        self.app = app
        self.scope = "locus:" + scope
        self.token = os.getenv("LOCUS_" + scope.upper() + "_TOKEN", "")
        self.key = None
        if os.getenv("LOCUS_JWT_PUBLIC_KEY"):
            self.key = Path(os.environ["LOCUS_JWT_PUBLIC_KEY"]).read_bytes()
            self.issuer = os.environ["LOCUS_JWT_ISSUER"]
            self.audience = os.environ["LOCUS_JWT_AUDIENCE"]
            if not self.issuer or not self.audience or self.token:
                raise ValueError("Configure one authentication mode")
        elif (
            not self.token.isascii()
            or len(self.token) < 32
            or any(c.isspace() for c in self.token)
        ):
            raise ValueError(
                f"Configure LOCUS_{scope.upper()}_TOKEN (32+ characters) or JWT verification"
            )

    def valid(self, token):
        if not token or len(token) > 8192 or not token.isascii():
            return False
        if not self.key:
            return compare_digest(token, self.token)
        try:
            claims = jwt.decode(
                token,
                self.key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "sub", "iss", "aud"]},
            )
            return self.scope in str(claims.get("scope", "")).split()
        except (jwt.PyJWTError, ValueError, TypeError):
            return False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = Headers(scope=scope).getlist("authorization")
            if (
                len(headers) != 1
                or not headers[0].startswith("Bearer ")
                or not await run_in_threadpool(self.valid, headers[0][7:])
            ):
                return await Response(
                    status_code=401, headers={"WWW-Authenticate": "Bearer"}
                )(scope, receive, send)
        await self.app(scope, receive, send)
