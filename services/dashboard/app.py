"""Q-PRIME application service - results dashboard.

Serves the interactive results UI (default http://localhost:8080) and
proxies API calls to the Q-PRIME core service so the browser only ever
talks to one origin.
"""

import os

import requests
from flask import Flask, Response, jsonify, request, send_from_directory

CORE_URL = os.getenv("QPRIME_CORE_URL", "http://localhost:5005").rstrip("/")
SIM_URL_PUBLIC = os.getenv("QPRIME_SIM_PUBLIC_URL", "")  # shown as a link in the UI

app = Flask(__name__, static_folder="static")


@app.route("/api/ui-config")
def ui_config():
    return jsonify({"simulator_url": SIM_URL_PUBLIC})


@app.route("/core/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE"])
def core_proxy(subpath):
    url = f"{CORE_URL}/{subpath}"
    try:
        resp = requests.request(
            request.method,
            url,
            params=request.args,
            json=request.get_json(silent=True),
            timeout=60,
        )
        return Response(
            resp.content,
            status=resp.status_code,
            content_type=resp.headers.get("Content-Type", "application/json"),
            headers={
                k: v
                for k, v in resp.headers.items()
                if k.lower() == "content-disposition"
            },
        )
    except Exception as exc:
        return jsonify({"error": f"core unreachable: {exc}"}), 502


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/<path:filename>")
def static_files(filename):
    return send_from_directory("static", filename)


if __name__ == "__main__":
    port = int(os.getenv("DASH_PORT", "8080"))
    app.run(host="0.0.0.0", port=port, threaded=True)
