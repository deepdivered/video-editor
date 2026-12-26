#!/usr/bin/env python3
"""Videotools MCP server: FastMCP over streamable HTTP on 127.0.0.1:8795, served ONLY at /<secret>/mcp.

The secret is the one line of the file named by env VT_PATH_FILE (>= 32 url-safe characters). Every other
path answers 404 with no body. The secret and the full path are never logged or printed.
Env: VT_PATH_FILE (needed), VT_PORT (8795), VT_ROOT / VT_DROP / VT_LIBRARY (see tools.Config),
VT_ALLOWED_HOSTS (extra Host header values, comma separated).
"""
import hmac
import os
import re
import sys

if __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = 'videotools'

from mcp.server.fastmcp import FastMCP                       # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings   # noqa: E402

import editorconf                                             # noqa: E402
from videotools import tools                                  # noqa: E402

HOST, PORT = '127.0.0.1', 8795
SECRET_RE = re.compile(r'[A-Za-z0-9_-]{32,}')
DEFAULT_HOSTS = ['127.0.0.1:*', 'localhost:*', '127.0.0.1', 'localhost'] + (
    [editorconf.EXTRA_HOSTS['videotools']] if editorconf.EXTRA_HOSTS['videotools'] else [])


def load_secret(path):
    """The secret from the one-line file, or SystemExit (the message never contains it)."""
    if not path:
        raise SystemExit('videotools: VT_PATH_FILE is not set')
    try:
        with open(path, encoding='utf-8') as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        raise SystemExit('videotools: cannot read the path file')
    secret = text.strip()
    if not SECRET_RE.fullmatch(secret) or len(text.strip().splitlines()) != 1:
        raise SystemExit('videotools: the path file must hold one line of at least 32 characters (A-Z a-z 0-9 _ -)')
    return secret


class Gate:
    """ASGI wrapper: only the exact secret path reaches the app; everything else is a bare 404."""

    def __init__(self, inner, path):
        self.inner, self.path = inner, path.encode()

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            return await self.inner(scope, receive, send)
        if scope['type'] == 'http' and hmac.compare_digest(scope.get('path', '').encode(), self.path):
            return await self.inner(scope, receive, send)
        if scope['type'] == 'http':
            await send({'type': 'http.response.start', 'status': 404, 'headers': [(b'content-length', b'0')]})
            await send({'type': 'http.response.body', 'body': b''})
        elif scope['type'] == 'websocket':
            await send({'type': 'websocket.close', 'code': 1008})


def make_app(secret, toolset):
    if not isinstance(secret, str) or not SECRET_RE.fullmatch(secret):
        raise ValueError('bad secret')
    path = '/%s/mcp' % secret
    hosts = DEFAULT_HOSTS + [h.strip() for h in os.environ.get('VT_ALLOWED_HOSTS', '').split(',') if h.strip()]
    mcp = FastMCP('videotools', streamable_http_path=path, stateless_http=True, json_response=True,
                  host=HOST, log_level='WARNING',
                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                                               allowed_hosts=hosts, allowed_origins=[]))
    for name in tools.TOOL_NAMES:
        fn = getattr(toolset, name)
        mcp.add_tool(fn, name=name, description=(fn.__doc__ or name).strip())
    return Gate(mcp.streamable_http_app(), path)


def main():
    import uvicorn
    secret = load_secret(os.environ.get('VT_PATH_FILE'))
    app = make_app(secret, tools.Tools(tools.Config.from_env()))
    port = int(os.environ.get('VT_PORT') or PORT)
    uvicorn.run(app, host=HOST, port=port, access_log=False, log_level='warning', server_header=False)


if __name__ == '__main__':
    main()
