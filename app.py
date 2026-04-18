from __future__ import annotations

import argparse

from mini_gradescope import db
from mini_gradescope.web import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Mini-Gradescope local web app.")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind.")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on.")
    args = parser.parse_args()

    db.initialize_database()
    server = create_server(host=args.host, port=args.port)

    print(f"Mini-Gradescope running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

