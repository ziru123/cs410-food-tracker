#!/usr/bin/env python3
"""Single-user local web interface. Bind only to 127.0.0.1."""
import argparse
import base64
from dataclasses import asdict
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import threading
import time
import webbrowser
from urllib.parse import parse_qs, urlsplit

from food_tracker import Catalog, Inventory, ROOT, parse_receipt
from ocr import backend, recognize

MAX_BODY = 14 * 1024 * 1024


class TrackerServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, database):
        super().__init__(address, Handler)
        self.database = database
        self.token = secrets.token_urlsafe(32)
        self.catalog = Catalog.load()
        self.drafts = {}
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Do not log receipt contents, query terms, or form fields.
        pass

    def send(self, status, body, content_type='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def local_request(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host') != expected:
            self.send(403, {'error': 'Open this app using its 127.0.0.1 address'})
            return False
        origin = self.headers.get('Origin')
        if origin and origin != f'http://{expected}':
            self.send(403, {'error': 'Cross-origin requests are not accepted'})
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            return
        url = urlsplit(self.path)
        files = {'/': ('index.html','text/html; charset=utf-8'),
                 '/app.js': ('app.js','application/javascript; charset=utf-8'),
                 '/style.css': ('style.css','text/css; charset=utf-8')}
        if url.path in files:
            name, kind = files[url.path]
            return self.send(200, (ROOT/'web'/name).read_bytes(), kind)
        if url.path == '/api/session':
            return self.send(200, {'token': self.server.token, 'ocr': backend()})
        if url.path == '/api/sample':
            return self.send(200, {'text': (ROOT/'data/demo_receipt.txt').read_text()})
        if url.path == '/api/items':
            query = parse_qs(url.query)
            inventory = Inventory(self.server.database)
            try:
                term = query.get('q', [''])[0].strip()
                rows = inventory.search(term) if term else inventory.list(query.get('all') == ['1'])
                return self.send(200, {'items': rows})
            finally:
                inventory.close()
        return self.send(404, {'error': 'Page not found'})

    def do_POST(self):
        if not self.local_request():
            return
        if not secrets.compare_digest(self.headers.get('X-Tracker-Token',''), self.server.token):
            return self.send(403, {'error': 'Reload the page before saving changes'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length < 1 or length > MAX_BODY:
                return self.send(413, {'error': 'Request is too large or empty'})
            if self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                raise ValueError('Expected JSON')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('Expected a JSON object')
            self.handle_post(urlsplit(self.path).path, payload)
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as error:
            self.send(400, {'error': str(error)})

    def handle_post(self, path, data):
        if path == '/api/ocr':
            if not isinstance(data.get('image'), str):
                raise ValueError('Choose an image')
            content = base64.b64decode(data['image'], validate=True)
            if not content or len(content) > 10*1024*1024:
                raise ValueError('Choose an image smaller than 10 MB')
            with tempfile.TemporaryDirectory(prefix='food-tracker-') as folder:
                image = Path(folder)/'receipt-image'
                image.write_bytes(content)
                result = recognize(image)
            # Temporary receipt image is deleted as soon as OCR finishes.
            return self.send(200, result)
        if path == '/api/preview':
            text = data.get('text', '')
            if not isinstance(text, str) or not text.strip() or len(text) > 100000:
                raise ValueError('Paste receipt text (up to 100,000 characters)')
            source = str(data.get('source', 'Pasted receipt'))[:200]
            items = []
            for item in parse_receipt(text):
                candidates = self.server.catalog.rank(item.description)
                suggestion = candidates[0] if candidates[0]['score'] >= .3 else None
                items.append({**asdict(item), 'name': suggestion['name'] if suggestion else item.description,
                              'candidates': candidates})
            if len(items) > 100:
                raise ValueError('Use a receipt with at most 100 item lines')
            # Preserve punctuation and digits; collapse whitespace/case only.
            fingerprint = hashlib.sha256(' '.join(text.casefold().split()).encode()).hexdigest()
            draft_id = secrets.token_urlsafe(24)
            with self.server.lock:
                now = time.monotonic()
                self.server.drafts = {k:v for k,v in self.server.drafts.items() if now-v['created'] < 3600}
                if len(self.server.drafts) >= 50:
                    del self.server.drafts[next(iter(self.server.drafts))]
                self.server.drafts[draft_id] = dict(fingerprint=fingerprint, source=source, created=now)
            return self.send(200, {'draft_id': draft_id, 'items': items})
        if path == '/api/import':
            with self.server.lock:
                draft = self.server.drafts.get(data.get('draft_id'))
            if not draft or time.monotonic()-draft['created'] >= 3600:
                raise ValueError('Preview expired. Preview the receipt again.')
            if not isinstance(data.get('items'), list) or not all(isinstance(r,dict) for r in data['items']):
                raise ValueError('Expected reviewed items')
            inventory = Inventory(self.server.database)
            try:
                ids = inventory.import_reviewed(data['items'], draft['source'], draft['fingerprint'])
            finally:
                inventory.close()
            return self.send(200, {'saved': len(ids), 'ids': ids})
        if path == '/api/update':
            if type(data.get('id')) is not int:
                raise ValueError('Invalid item ID')
            inventory = Inventory(self.server.database)
            try:
                inventory.update(data['id'], name=data.get('name'), use_by=data.get('use_by') or None,
                                 clear_date=data.get('clear_date', False), status=data.get('status'))
            finally:
                inventory.close()
            return self.send(200, {'updated': data['id']})
        return self.send(404, {'error': 'Endpoint not found'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8410)
    parser.add_argument('--db', type=Path, default=ROOT/'inventory.sqlite3')
    parser.add_argument('--open', action='store_true', help='Open the app after the server binds')
    args = parser.parse_args()
    server = TrackerServer(('127.0.0.1', args.port), args.db)
    print(f'Food Tracker: http://127.0.0.1:{server.server_port}', flush=True)
    print('Local-only. Keep this terminal running; Ctrl+C stops the app.', flush=True)
    if args.open:
        webbrowser.open(f'http://127.0.0.1:{server.server_port}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
