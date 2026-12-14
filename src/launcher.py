"""One-command launcher: starts the server and opens the browser. Used by the packaged app."""
import argparse
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from api.main import VERSION, app


def _open_when_ready(url: str) -> None:
    for _ in range(50):
        try:
            urllib.request.urlopen(f"{url}/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Agent Penguin")
    parser.add_argument("--host", default="127.0.0.1", help="Address to listen on (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser")
    args = parser.parse_args()

    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}"
    print(f"Agent Penguin v{VERSION} (beta, for testing only) -> {url}")
    if not args.no_browser:
        threading.Thread(target=_open_when_ready, args=(url,), daemon=True).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
