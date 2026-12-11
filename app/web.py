"""Serve the supplied HTML designs with the existing report store."""
import base64
import binascii
import io
import json
import re
import secrets
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import qrcode
from PIL import Image

import store
from history import nearby


ROOT = Path(__file__).resolve().parent
DESIGNS = ROOT.parent / "ui_Design"
BROWSER_PYTHON = """
<script src="https://cdnjs.cloudflare.com/ajax/libs/brython/3.12.5/brython.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/brython/3.12.5/brython_stdlib.min.js"></script>
<script type="text/python" src="/design.py"></script>
<script>window.addEventListener("load", () => brython());</script>
"""


def design(folder):
    html = (DESIGNS / folder / "code.html").read_text(encoding="utf-8")
    if folder == "qr":
        return re.sub(r"https://pine-guardian\.kr", "현장 신고 주소", html).replace(
            "</body>", BROWSER_PYTHON + "</body>"
        )
    markup, script = html.rsplit("<script>", 1)
    markup = markup.replace("../pine-wilt-report/PineWiltReport.html", "/")
    if folder == "2":
        original_checklist = script.split("  const gpsMapContainer", 1)[0]
        if "const gpsMapContainer" in original_checklist:
            original_checklist = script.split("const gpsMapContainer", 1)[0]
        markup = markup.replace(' checked class=', ' class=')
        markup += "<script>" + original_checklist + "updateChecklistUI();\n})();</script>"
        markup += '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">'
        markup += '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" defer></script>'
    return markup + BROWSER_PYTHON + "</body></html>"


def public_report(row):
    details = json.loads(row["details"])
    allowed = ("symptoms", "lat", "lon", "count", "address")
    return {
        **{key: row[key] for key in ("number", "created", "stage", "department", "assignee", "dispatch", "result")},
        **{key: details[key] for key in allowed},
        "photos": len(store.report_photos(row["number"])),
    }


class Site(BaseHTTPRequestHandler):
    def reply(self, content, kind="application/json", status=200):
        if kind == "application/json":
            content = json.dumps(content, ensure_ascii=False).encode()
        elif isinstance(content, str):
            content = content.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind if kind == "image/jpeg" or kind == "image/png" else kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        url = urlsplit(self.path)
        params = {key: values[0] for key, values in parse_qs(url.query).items()}
        if url.path in {"/", "/status", "/qr"}:
            self.reply(design({"/": "2", "/status": "1", "/qr": "qr"}[url.path]), "text/html")
        elif url.path == "/design.py":
            self.reply((ROOT / "design.py").read_bytes(), "text/plain")
        elif url.path == "/qr.png":
            address = params.get("url", "")
            try:
                target = urlsplit(address)
                if target.scheme not in {"http", "https"} or not target.hostname or len(address) > 500:
                    raise ValueError
            except ValueError:
                self.reply({"error": "신고 주소를 확인해 주세요."}, status=400)
                return
            picture = io.BytesIO()
            qrcode.make(address).save(picture, format="PNG")
            self.reply(picture.getvalue(), "image/png")
        elif url.path == "/api/history":
            try:
                lat, lon = float(params["lat"]), float(params["lon"])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError
                state, period, rows = nearby(lat, lon)
                self.reply(dict(state=state, period=period, total=len(rows), rows=rows[:500]))
            except (KeyError, ValueError):
                self.reply({"error": "좌표를 확인해 주세요."}, status=400)
            except sqlite3.Error:
                self.reply({"state": "failed"}, status=503)
        elif url.path in {"/api/report", "/api/photo"}:
            row = store.lookup(params.get("id", ""))
            if not row:
                self.reply({"error": "접수 링크를 확인해 주세요."}, status=404)
            elif url.path == "/api/photo":
                photos = store.report_photos(row["number"])
                if photos:
                    self.reply(photos[0], "image/jpeg")
                else:
                    self.reply({"error": "첨부 사진이 없습니다."}, status=404)
            else:
                self.reply(public_report(row))
        elif url.path == "/admin":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:8501/?view=admin")
            self.end_headers()
        else:
            self.reply({"error": "페이지를 찾을 수 없습니다."}, status=404)

    def do_POST(self):
        if self.path != "/api/report":
            self.reply({"error": "페이지를 찾을 수 없습니다."}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16 * 1024 * 1024:
                self.reply({"error": "첨부 사진 크기를 줄여 주세요."}, status=413)
                return
            payload = json.loads(self.rfile.read(length))
            token = payload.get("token") or secrets.token_urlsafe(32)
            if not re.fullmatch(r"[\w-]{32,90}", token, flags=re.ASCII):
                raise ValueError("접수 식별값을 확인해 주세요.")
            details = {
                **{key: str(payload.get(key, ""))[:1000] for key in ("count", "address", "memo", "notes", "phone")},
                "lat": float(payload["lat"]), "lon": float(payload["lon"]),
                "symptoms": sorted({int(value) for value in payload["symptoms"]}),
            }
            photos = []
            if len(payload.get("photos", [])) > 3:
                raise ValueError("사진을 최대 3장 첨부할 수 있습니다.")
            for encoded in payload.get("photos", []):
                raw = base64.b64decode(encoded, validate=True)
                with Image.open(io.BytesIO(raw)) as source:
                    image = source.convert("RGB")
                    image.thumbnail((1800, 1800))
                    output = io.BytesIO()
                    image.save(output, "JPEG", quality=86)
                    photos.append(output.getvalue())
            number = store.submit(token, details, photos)
            self.reply({"number": number, "id": token}, status=201)
        except (binascii.Error, TypeError, ValueError, KeyError, OSError, AttributeError, Image.DecompressionBombError):
            self.reply({"error": "입력한 증상, 신고 좌표 또는 사진을 확인해 주세요."}, status=400)
        except sqlite3.Error:
            self.reply({"error": "신고를 저장하지 못했습니다. 다시 시도해 주세요."}, status=503)

    def log_request(self, code="-", size="-"):
        # Report capabilities are carried in the URL and must stay out of logs.
        return


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8502), Site) as server:
        print("소나무 지킴이: http://127.0.0.1:8502", flush=True)
        server.serve_forever()
