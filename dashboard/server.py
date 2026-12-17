"""Tiny Flask server: serves the dashboard page and the current state as JSON."""
import logging
import os
import threading

from flask import Flask, jsonify, request, send_from_directory

from . import state

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
app = Flask(__name__, static_folder=STATIC)
logging.getLogger("werkzeug").setLevel(logging.ERROR)


@app.route("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.route("/api/state")
def api_state():
    return jsonify(state.snapshot())


# set by the agent: function(text) that queues a chat-style command
command_handler = None


@app.route("/api/command", methods=["POST"])
def api_command():
    text = (request.get_json(silent=True) or {}).get("text", "").strip()
    if not text or command_handler is None:
        return jsonify({"ok": False, "reason": "no bot connected"}), 400
    command_handler(text)
    return jsonify({"ok": True})


def start(port=3000):
    t = threading.Thread(target=lambda: app.run(host="127.0.0.1", port=port, debug=False,
                                                use_reloader=False), daemon=True)
    t.start()
    state.log(f"dashboard on http://localhost:{port}")
    return t
