"""Pack the read-only dashboard into a portable HTML file, with CSP hashes."""
import argparse
import base64
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "apps" / "dashboard"


def bundle():
    html = (ROOT / "terminal.html").read_text(encoding="utf-8")
    css = (ROOT / "terminal.css").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="terminal.css">', f"<style>{css}</style>")
    hashes = []
    for name in ("chart.js", "launches.js", "terminal.js", "live.js"):
        js = (ROOT / name).read_text(encoding="utf-8")
        if "</script" in js.lower():
            raise ValueError(f"{name} cannot be safely embedded")
        digest = hashlib.sha256(js.encode()).digest()
        hashes.append("'sha256-" + base64.b64encode(digest).decode() + "'")
        html = html.replace(f'<script src="{name}"></script>', f"<script>{js}</script>")
    return html.replace("script-src 'self'", "script-src " + " ".join(hashes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New .html path")
    path = parser.parse_args().output
    if path.suffix.lower() != ".html":
        parser.error("Choose an .html file")
    html = bundle()
    with path.open("x", encoding="utf-8") as file:
        file.write(html)
    print(path)
