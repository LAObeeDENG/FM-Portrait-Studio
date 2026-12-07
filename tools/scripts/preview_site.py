"""Preview the project website; expose only site files and selected public documents."""
import argparse
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / 'site'
PACKAGE = ROOT / 'local/releases/FM-Portrait-Studio-0.7.4.zip'
DOCUMENTS = ('README.md', 'LICENSE', 'docs/development/LICENSING.md', 'docs/GUIDE.md',
             'docs/PROVIDERS.md', 'docs/development/README.md', 'docs/development/CONTRACTS.md',
             'docs/development/CAREER_CONTEXT.md', 'docs/development/BUILD.md')
DOWNLOAD = '/downloads/' + PACKAGE.name


class Preview(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE), **kwargs)

    def send_head(self):
        route = unquote(urlsplit(self.path).path)
        if route == '/preview-config.js':
            payload = ('window.PORTRAIT_SITE = ' + json.dumps({
                'downloadUrl': DOWNLOAD if PACKAGE.is_file() else None,
                'readmeUrl': '/README.md', 'sourceUrl': 'https://github.com/LAObeeDENG/FM-Portrait-Studio'
            }) + ';').encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return BytesIO(payload)
        if route == DOWNLOAD:
            target = PACKAGE
            content_type = 'application/zip'
        elif route.lstrip('/') in DOCUMENTS:
            target = ROOT / route.lstrip('/')
            content_type = 'text/plain; charset=utf-8'
        else:
            target = (SITE / (route.lstrip('/') or 'index.html')).resolve()
            if not target.is_relative_to(SITE.resolve()) or any(p.startswith('.') for p in target.relative_to(SITE.resolve()).parts):
                self.send_error(404)
                return None
            content_type = self.guess_type(str(target))
        if not target.is_file():
            self.send_error(404)
            return None
        stream = target.open('rb')
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(target.stat().st_size))
        self.send_header('Cache-Control', 'no-cache')
        if route == DOWNLOAD:
            self.send_header('Content-Disposition', 'attachment; filename="' + PACKAGE.name + '"')
        self.end_headers()
        return stream


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8840)
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), Preview) as server:
        print(f'Local: http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
