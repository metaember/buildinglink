"""Tiny web UI for BuildingLink deliveries."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Any

# Shared state — updated by the poll loop in main
_state: dict[str, Any] = {"count": 0, "deliveries": [], "last_updated": None, "error": None}


def update_state(deliveries: list[dict], error: str | None = None) -> None:
    _state["deliveries"] = deliveries
    _state["count"] = len(deliveries)
    _state["last_updated"] = datetime.now(timezone.utc).isoformat()
    _state["error"] = error


def _render_html() -> str:
    deliveries = _state["deliveries"]
    count = _state["count"]
    last_updated = _state["last_updated"]
    error = _state["error"]

    if last_updated:
        dt = datetime.fromisoformat(last_updated)
        updated_str = dt.strftime("%b %d %-I:%M %p")
    else:
        updated_str = "never"

    rows = ""
    if deliveries:
        for d in deliveries:
            received = ""
            if d.get("received_utc"):
                dt = datetime.fromisoformat(d["received_utc"])
                received = dt.astimezone().strftime("%b %d %-I:%M %p")
            comment = d.get("comment", "")
            if len(comment) > 30:
                comment = comment[:27] + "..."
            rows += f"""
            <tr>
                <td>{d.get('type', 'Unknown')}</td>
                <td class="mono">{comment}</td>
                <td>{received}</td>
            </tr>"""
    else:
        rows = '<tr><td colspan="3" class="empty">No deliveries waiting</td></tr>'

    error_html = f'<div class="error">{error}</div>' if error else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Deliveries</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
    background: #0a0a0a; color: #e0e0e0;
    min-height: 100vh; padding: 2rem;
  }}
  .container {{ max-width: 600px; margin: 0 auto; }}
  header {{
    display: flex; align-items: baseline; justify-content: space-between;
    margin-bottom: 1.5rem; border-bottom: 1px solid #222; padding-bottom: 1rem;
  }}
  h1 {{ font-size: 1.4rem; font-weight: 600; }}
  .count {{
    font-size: 2rem; font-weight: 700;
    color: {"#4ade80" if count == 0 else "#facc15" if count <= 2 else "#f87171"};
  }}
  .meta {{ color: #666; font-size: 0.8rem; margin-bottom: 1.5rem; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th {{
    text-align: left; font-size: 0.75rem; text-transform: uppercase;
    color: #666; padding: 0.5rem 0; border-bottom: 1px solid #222;
  }}
  td {{ padding: 0.75rem 0; border-bottom: 1px solid #151515; }}
  .mono {{ font-family: 'SF Mono', 'Fira Code', monospace; font-size: 0.85rem; color: #999; }}
  .empty {{ text-align: center; color: #444; padding: 2rem 0; }}
  .error {{
    background: #1a0505; border: 1px solid #7f1d1d; border-radius: 6px;
    padding: 0.75rem 1rem; margin-bottom: 1rem; color: #fca5a5; font-size: 0.85rem;
  }}
  .dot {{
    display: inline-block; width: 8px; height: 8px; border-radius: 50%;
    background: {"#4ade80" if not error else "#f87171"};
    margin-right: 0.5rem; vertical-align: middle;
  }}
</style>
<meta http-equiv="refresh" content="60">
</head>
<body>
<div class="container">
  <header>
    <h1><span class="dot"></span>Deliveries</h1>
    <span class="count">{count}</span>
  </header>
  {error_html}
  <p class="meta">Last checked: {updated_str}</p>
  <table>
    <thead><tr><th>Type</th><th>Details</th><th>Received</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</div>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/api/deliveries":
            body = json.dumps(_state).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            body = _render_html().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass  # silence request logs


def start_server(port: int = 8099) -> None:
    """Start the web server (blocking)."""
    server = HTTPServer(("0.0.0.0", port), Handler)
    log_mod = __import__("logging").getLogger("buildinglink")
    log_mod.info("Web UI running on http://0.0.0.0:%d", port)
    server.serve_forever()
