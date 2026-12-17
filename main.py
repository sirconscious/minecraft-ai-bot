"""Entry point.

    python main.py --port 54321            # connect to the LAN world + dashboard on :3000
    python main.py --port 54321 --web 3001 # other dashboard port
"""
import argparse
import time

from dashboard import server, state


def main():
    ap = argparse.ArgumentParser(description="Minecraft AI bot (search + logic + metaheuristics)")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, required=True, help="LAN port shown by 'Open to LAN'")
    ap.add_argument("--username", default="AIBot")
    ap.add_argument("--version", default="1.20.4")
    ap.add_argument("--web", type=int, default=3000, help="dashboard port")
    args = ap.parse_args()

    server.start(args.web)
    from bot.agent import Agent          # imported here: starts Node.js through the bridge
    Agent(args.host, args.port, args.username, args.version)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        state.log("bye")


if __name__ == "__main__":
    main()
