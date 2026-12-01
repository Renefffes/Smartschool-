"""ASGI entrypoint for Vercel, Render, Northflank and the Dockerfile.

    uvicorn app:app --host 0.0.0.0 --port 8080 --workers 1

Environment:
  MCP_SECRET_KEY   a long random string (keeps everyone logged in); required
  MCP_ISSUER_URL   your public https URL, no trailing slash, e.g.
                   https://p01--smartschool--xxxx.code.run. Setting it turns
                   the OAuth login on, on any host. On Vercel and Render it
                   defaults to the platform's own address.
"""

from smartschool_mcp.asgi import build_app

app = build_app()
