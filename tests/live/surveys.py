"""A small HTTP service which answers as hips2fits of the CDS does, so that the live tests need no internet."""

import http.server
import json
import threading
import urllib.parse


class SurveyService:
    """The service. The survey ``unknown`` does not exist, and ``slow`` never answers.

    ``requests`` has the parameters of each request, and ``closed`` is set when the backend ends a slow request.
    """

    def __init__(self, image):
        self.requests = []
        self.closed = threading.Event()
        self._stop = threading.Event()
        service = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                service.requests.append(query)
                if query["hips"] == "slow":
                    self.connection.settimeout(0.05)
                    while not service._stop.is_set():
                        try:
                            if not self.connection.recv(1):
                                service.closed.set()
                                break
                        except TimeoutError:
                            pass
                        except OSError:
                            service.closed.set()
                            break
                    self.close_connection = True
                    return
                known = query["hips"] != "unknown"
                body = image.read_bytes() if known else json.dumps({"description": "No such survey"}).encode()
                self.send_response(200 if known else 400)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.address = f"http://127.0.0.1:{self._server.server_address[1]}/hips2fits"

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._server.shutdown()
        self._server.server_close()
