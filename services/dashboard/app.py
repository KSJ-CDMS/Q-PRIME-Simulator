"""Q-PRIME application service - gateway + results dashboard.

Single entry point for the whole stack (default http://localhost:8080):

    /            landing page with live health badges
    /dashboard/  the results dashboard (this service's own UI)
    /simulator/  proxied to the device simulator      (qprime-simulator:8090)
    /assistant/  proxied to the AI/NLP web app        (qprime-nlp-web:3000)
    /core/       proxied to the Q-PRIME core API      (qprime-core:5005)

The EdgeX console is linked directly on :4000 - it does not tolerate being
served under a sub-path. Every service also keeps its own port, so the URLs
from earlier releases still work.
"""

import os

import requests
from flask import Flask, Response, jsonify, redirect, request, send_from_directory

CORE_URL = os.getenv("QPRIME_CORE_URL", "http://localhost:5005").rstrip("/")
SIM_URL = os.getenv("QPRIME_SIM_URL", "http://localhost:8090").rstrip("/")
ASSISTANT_URL = os.getenv("QPRIME_ASSISTANT_URL", "http://localhost:3000").rstrip("/")
NLP_URL = os.getenv("QPRIME_NLP_URL", "http://localhost:5500").rstrip("/")
# The EdgeX console does not tolerate sub-paths, so the landing page links to
# it directly - that URL is the browser's, while the health probe needs the
# address this container can reach.
EDGEX_UI_URL = os.getenv("QPRIME_EDGEX_UI_URL", "http://localhost:4000").rstrip("/")
EDGEX_PROBE_URL = os.getenv("QPRIME_EDGEX_INTERNAL_URL", EDGEX_UI_URL).rstrip("/")

SIM_URL_PUBLIC = os.getenv("QPRIME_SIM_PUBLIC_URL", "")  # shown as a link in the UI

# Hop-by-hop headers must not be forwarded (RFC 7230 6.1); content-encoding
# and content-length are dropped because requests has already decoded the body.
SKIP_REQUEST_HEADERS = {"host", "content-length", "connection", "accept-encoding"}
SKIP_RESPONSE_HEADERS = {
    "content-encoding", "content-length", "transfer-encoding", "connection",
    "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
    "upgrade",
}

app = Flask(__name__, static_folder="static")


# ------------------------------------------------------------------- proxying
def proxy(base_url: str, path: str, timeout: int = 60) -> Response:
    """Forward the current request to ``base_url`` and relay the response.

    ``path`` is appended verbatim, so the caller controls whether the target
    keeps a trailing slash - Next.js and Flask disagree about which form is
    canonical, and guessing here would bounce the browser between them.
    """
    target = f"{base_url}/{path.lstrip('/')}" if path else base_url
    headers = {
        key: value
        for key, value in request.headers
        if key.lower() not in SKIP_REQUEST_HEADERS
    }
    try:
        upstream = requests.request(
            request.method,
            target,
            params=request.args,
            data=request.get_data(),
            headers=headers,
            cookies=request.cookies,
            allow_redirects=False,
            timeout=timeout,
        )
    except Exception as exc:
        return jsonify({"error": f"{base_url} unreachable: {exc}"}), 502

    passthrough = [
        (key, value)
        for key, value in upstream.headers.items()
        if key.lower() not in SKIP_RESPONSE_HEADERS
    ]
    return Response(upstream.content, status=upstream.status_code, headers=passthrough)


@app.route("/core/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
@app.route("/dashboard/core/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
def core_proxy(subpath):
    return proxy(CORE_URL, subpath)


@app.route("/simulator", methods=["GET"])
def simulator_root():
    # the simulator UI resolves its assets relative to the trailing slash
    return redirect("/simulator/", code=302)


@app.route("/simulator/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
@app.route("/simulator/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
def simulator_proxy(subpath):
    return proxy(f"{SIM_URL}/", subpath)


@app.route(
    "/assistant",
    defaults={"subpath": ""},
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    strict_slashes=False,
)
@app.route("/assistant/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
def assistant_proxy(subpath):
    """Next.js is built with basePath=/assistant, so it wants the prefix back.

    Next treats ``/assistant`` (no trailing slash) as canonical. This route
    therefore serves both forms itself (``strict_slashes=False``) instead of
    redirecting to the slashed one - that redirect would fight Next's own and
    bounce the browser back and forth.
    """
    suffix = "/" if (not subpath and request.path.endswith("/")) else ""
    return proxy(f"{ASSISTANT_URL}/assistant{suffix}", subpath, timeout=120)


# --------------------------------------------------------------------- health
def _probe(url: str, timeout: int = 3):
    try:
        response = requests.get(url, timeout=timeout)
        return response.ok, response
    except Exception as exc:
        return False, str(exc)


@app.route("/api/gateway/health")
def gateway_health():
    """Everything the landing page needs to colour its badges."""
    core_ok, core_response = _probe(f"{CORE_URL}/api/health")
    core_body = {}
    if core_ok:
        try:
            core_body = core_response.json()
        except Exception:
            core_ok = False

    sim_ok, _ = _probe(f"{SIM_URL}/api/status")
    assistant_ok, _ = _probe(f"{ASSISTANT_URL}/assistant")
    nlp_ok, _ = _probe(f"{NLP_URL}/api/health")
    edgex_ok, _ = _probe(f"{EDGEX_PROBE_URL}/")

    return jsonify(
        {
            "core": core_body,
            "edgex_url": EDGEX_UI_URL,
            "services": {
                "core": {"ok": core_ok, "detail": CORE_URL},
                "dashboard": {"ok": core_ok, "detail": "results dashboard"},
                "simulator": {"ok": sim_ok, "detail": SIM_URL},
                "assistant": {"ok": assistant_ok and nlp_ok, "detail": ASSISTANT_URL},
                "nlp": {"ok": nlp_ok, "detail": NLP_URL},
                "edgex": {"ok": edgex_ok, "detail": EDGEX_UI_URL},
            },
        }
    )


@app.route("/api/ui-config")
@app.route("/dashboard/api/ui-config")
def ui_config():
    return jsonify({"simulator_url": SIM_URL_PUBLIC})


# ----------------------------------------------------------------- static UI
@app.route("/")
def home():
    return send_from_directory("static", "home.html")


@app.route("/dashboard")
def dashboard_root():
    return redirect("/dashboard/", code=302)


@app.route("/dashboard/")
def dashboard_index():
    return send_from_directory("static", "index.html")


@app.route("/dashboard/<path:filename>")
def dashboard_files(filename):
    return send_from_directory("static", filename)


@app.route("/<path:filename>")
def static_files(filename):
    """Backwards compatibility: the dashboard used to live at the root."""
    return send_from_directory("static", filename)


if __name__ == "__main__":
    port = int(os.getenv("DASH_PORT", "8080"))
    app.run(host="0.0.0.0", port=port, threaded=True)
