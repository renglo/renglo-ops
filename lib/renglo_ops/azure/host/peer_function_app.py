"""Internal trigger for one peer.

The hub scheduler is the only caller. This module forwards the event
document to handlers_router.handle. It is not a product API.
"""

from __future__ import annotations

import json

import azure.functions as func

from handlers_router import handle

app = func.FunctionApp()


@app.route(route="dispatch", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
@app.queue_output(arg_name="started", queue_name="peer-events", connection="AzureWebJobsStorage")
def dispatch(req: func.HttpRequest, started: func.Out[str]) -> func.HttpResponse:
    raw = req.get_body().decode() or "{}"
    if (req.headers.get("x-peer-mode") or "").strip().lower() == "start":
        started.set(raw)
        body = json.dumps({"accepted": True})
        return func.HttpResponse(body, status_code=202, mimetype="application/json")
    result = handle(json.loads(raw), None)
    status = int(result.get("statusCode") or 200) if isinstance(result, dict) else 200
    return func.HttpResponse(json.dumps(result), status_code=status, mimetype="application/json")


@app.queue_trigger(arg_name="message", queue_name="peer-events", connection="AzureWebJobsStorage")
def started(message: func.QueueMessage) -> None:
    handle(json.loads(message.get_body().decode()), None)
