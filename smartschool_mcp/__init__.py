"""
Smartschool MCP Server
Provides tools to interact with Smartschool: courses, results, planner,
messages (read + send), people, documents and more.
"""

import os as _os

__version__ = "1.0.0"

# Serverless hosts (Vercel) only allow writing to /tmp. The smartschool
# library keeps its cookie cache under $HOME/.cache, so point HOME there.
if _os.environ.get("VERCEL") or not _os.access(_os.path.expanduser("~"), _os.W_OK):
    _os.environ["HOME"] = "/tmp"
