"""Vercel entrypoint: Vercel serves the ASGI ``app`` defined here.

Required environment variable on Vercel:
  MCP_SECRET_KEY   a long random string (keeps everyone logged in)
Optional:
  MCP_ISSUER_URL   your public URL, e.g. https://mijn-smartschool-mcp.vercel.app
                   (defaults to the project's production domain)
"""

from smartschool_mcp.asgi import build_app

app = build_app()
