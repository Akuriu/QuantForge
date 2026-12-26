"""Generate the static, read-only public demo; no third-party snapshots."""
from pathlib import Path
import base64
import hashlib
import re
from terminal import bundle

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "demo"


def build():
    live = bundle()
    source = (ROOT / "demo" / "sample.js").read_text()
    if "</script" in source.lower():
        raise ValueError("Invalid script")
    digest = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()
    synthetic = live.replace("connect-src 'self' wss://pumpportal.fun https://api.dexscreener.com https://api.geckoterminal.com", "connect-src 'none'")
    synthetic = synthetic.replace("img-src https://cdn.dexscreener.com", "img-src 'none'")
    synthetic = synthetic.replace("script-src ", f"script-src 'sha256-{digest}' ", 1)
    synthetic = synthetic.replace("<body>", f"<body><script>{source}</script>", 1)
    synthetic = synthetic.replace("Read only</strong>", "Synthetic</strong>").replace("Solana</div>", "Sample</div>", 1)
    synthetic = synthetic.replace("Pump.fun · Launches", "Fictional launches")
    synthetic = synthetic.replace("Research only. No wallet or trading.", "Fictional data for demonstration. No network or trading.")
    synthetic = synthetic.replace("QuantForge · Solana terminal", "QuantForge · Synthetic demonstration")
    assert re.search(r"connect-src 'none'", synthetic)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "terminal.html").write_text(live)
    (OUT / "sample.html").write_text(synthetic)
    (ROOT / "docs" / ".nojekyll").touch()


if __name__ == "__main__":
    build()
