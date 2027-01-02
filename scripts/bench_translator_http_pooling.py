"""Run with --repo PATH for each checkout using the same Python environment."""

import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace


class CountingServer(ThreadingHTTPServer):
    connections = 0

    def get_request(self):
        connection, address = super().get_request()
        self.connections += 1
        return connection, address


class EchoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Avoid delayed ACKs when writing the headers and body separately.
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = payload["messages"][-1]["content"]
        lines = prompt.split("\n\n")[-1].splitlines()
        content = json.dumps([line.split(". ", 1)[1] for line in lines])
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        time.sleep(self.server.delay)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--latency-ms", type=float, default=20)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo.resolve()))
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
    import httpx
    from src.core import translation_engines, translator

    # Keep Redis configuration reads out of the timed translation path.
    translator.settings = SimpleNamespace(lang_names={})
    close = getattr(translation_engines, "close_shared_http_client", lambda: None)
    with CountingServer(("127.0.0.1", 0), EchoHandler) as server:
        server.delay = args.latency_ms / 1000
        config = dict(api_type="openai_compatible", api_key="dummy", model="echo",
                      base_url=f"http://127.0.0.1:{server.server_port}/v1")
        texts = [f"subtitle {i}" for i in range(args.requests * 2)]
        print(f"{translator.__file__} httpx={httpx.__version__} "
              f"requests/phase={args.requests} latency={args.latency_ms}ms "
              f"default={translator._extract_concurrency(config)}")
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            for phase in ("sequential", "translate_texts"):
                close()
                initial = server.connections
                start = time.perf_counter()
                if phase == "sequential":
                    for _ in range(args.requests):
                        client = translation_engines.make_engine_client(config)
                        if client.complete("echo", "1. test") != '["test"]':
                            raise RuntimeError("Unexpected completion")
                else:
                    result = translator.translate_texts(
                        texts, "en", "zh-CN", engine_config=config, batch_size=2
                    )
                    if result != texts:
                        raise RuntimeError("Unexpected translation order or content")
                elapsed = time.perf_counter() - start
                print(f"{phase}: {elapsed:.6f}s, {server.connections - initial} TCP connections")
        finally:
            close()
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
