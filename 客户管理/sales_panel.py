"""Local consent and status for new human-requested WhatsApp replies only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import re
import secrets
import threading

HOST = '127.0.0.1'
PORT = 28782
PAGE = Path(__file__).resolve().parent / '界面' / '正式直发.html'


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError()
    return dict(pairs)


class Panel(ThreadingHTTPServer):
    def __init__(self, control, *, port=PORT):
        self.control = control
        self.template = PAGE.read_bytes()
        self.change = threading.Lock()
        self.csrf = secrets.token_hex(32)
        super().__init__((HOST, port), Request)
        self.authority = HOST + ':' + str(self.server_port)

    def handle_error(self, *args):
        pass


class Request(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, *args):
        pass

    def send_error(self, code, *args, **kwargs):
        self._reply(code)

    def _reply(self, code, body=b'', mime='text/plain', nonce=''):
        self.close_connection = True
        self.send_response_only(code)
        self.send_header('Connection', 'close')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        csp = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; connect-src 'self'"
        if nonce:
            csp += f"; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'"
        self.send_header('Content-Security-Policy', csp)
        self.end_headers()
        self.wfile.write(body)

    def _local(self):
        return self.client_address[0] == HOST and self.headers.get_all('Host') == [self.server.authority]

    def _same(self):
        return self._local() and self.headers.get_all('Sec-Fetch-Site', ['same-origin']) == ['same-origin'] \
            and self.headers.get_all('X-ZCZ-CSRF') == [self.server.csrf]

    def _status(self):
        try:
            obj = self.server.control.status()
            safe = {k: obj[k] for k in ('enabled', 'remaining', 'notice', 'ready')}
            if not (type(safe['enabled']) is bool and type(safe['ready']) is bool and
                    type(safe['remaining']) is int and type(safe['notice']) is str):
                raise ValueError()
            body = json.dumps(safe, ensure_ascii=False).encode()
        except Exception:
            return self._reply(503)
        return self._reply(200, body, 'application/json')

    def do_GET(self):
        if self.path == '/' and self._local() and self.headers.get('Sec-Fetch-Dest', 'document') == 'document':
            nonce = secrets.token_hex(16)
            body = self.server.template.replace(b'__NONCE__', nonce.encode()).replace(b'__CSRF__', self.server.csrf.encode())
            return self._reply(200, body, 'text/html', nonce)
        if self.path == '/state' and self._same():
            return self._status()
        self._reply(403)

    def do_POST(self):
        if not self._same() or self.headers.get_all('Origin') != ['http://' + self.server.authority]:
            return self._reply(403)
        if self.path not in ('/activate', '/disable'):
            return self._reply(404)
        try:
            if self.headers.get_all('Content-Type') != ['application/json'] or 'Transfer-Encoding' in self.headers:
                raise ValueError()
            size, = self.headers.get_all('Content-Length', [])
            if not re.fullmatch('[0-9]{1,5}', size) or not 2 <= int(size) <= 17000:
                raise ValueError()
            raw = self.rfile.read(int(size))
            if len(raw) != int(size):
                raise ValueError()
            params = json.loads(raw.decode(), object_pairs_hook=_unique)
            del raw
            if self.path == '/activate':
                if (type(params) is not dict or set(params) != {'key', 'limit', 'confirmed'} or
                        params['confirmed'] is not True or type(params['limit']) is not int or
                        not 1 <= params['limit'] <= 1000 or type(params['key']) is not str or
                        not re.fullmatch('[!-~]{1,8192}', params['key'])):
                    raise ValueError()
            elif params != {}:
                raise ValueError()
        except Exception:
            return self._reply(400)
        if not self.server.change.acquire(blocking=False):
            return self._reply(409)
        try:
            if self.path == '/activate':
                if self.server.control.status()['enabled'] is not False:
                    return self._reply(409)
                self.server.control.activate(params.pop('key'), params['limit'])
            else:
                self.server.control.disable()
        except Exception:
            return self._reply(503)
        finally:
            self.server.change.release()
        self._status()


def serve(control):
    with Panel(control) as server:
        server.serve_forever()
