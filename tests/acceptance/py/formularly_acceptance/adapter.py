"""Adapter protocol helpers shared by the runner and command line tools."""

from __future__ import annotations

import inspect

__all__ = ["PROTOCOL_VERSION", "validate_response", "pick_adapter", "invoke_adapter"]

PROTOCOL_VERSION = 1


def validate_response(response):
    if not isinstance(response, dict):
        return {"ok": False, "reason": "response must be an object"}
    if not isinstance(response.get("ok"), bool):
        return {"ok": False, "reason": "response.ok must be a boolean"}
    if response["ok"]:
        if "result" not in response:
            return {"ok": False, "reason": "successful response is missing result"}
        result = response["result"]
        if result is None:
            return {"ok": False, "reason": "successful response has a null or undefined result"}
        if isinstance(result, str) and result.strip() == "":
            return {"ok": False, "reason": "successful response has an empty result string"}
        if isinstance(result, float) and not (result == result and abs(result) != float("inf")):
            return {"ok": False, "reason": "successful response has a non-finite numeric result"}
        if "steps" in response and response["steps"] is not None and not isinstance(response["steps"], list):
            return {"ok": False, "reason": "steps must be an array when present"}
        return {"ok": True}
    err = response.get("error")
    if not isinstance(err, dict):
        return {"ok": False, "reason": "error response must include an error object"}
    if not isinstance(err.get("code"), str) or not err["code"].strip():
        return {"ok": False, "reason": "error.code must be a non-empty string"}
    if not isinstance(err.get("message"), str) or not err["message"].strip():
        return {"ok": False, "reason": "error.message must be a non-empty string"}
    if "position" in err and err["position"] is not None:
        pos = err["position"]
        if isinstance(pos, bool) or not isinstance(pos, int) or pos < 0:
            return {"ok": False, "reason": "error.position must be a non-negative integer"}
    return {"ok": True}


def pick_adapter(candidate, config=None):
    if candidate is None:
        return None
    if callable(candidate) and not inspect.ismodule(candidate):
        if hasattr(candidate, "create_adapter"):
            return candidate.create_adapter(config)
        return candidate
    if isinstance(candidate, dict):
        for key in ("default", "adapter"):
            if key in candidate:
                picked = pick_adapter(candidate[key], config)
                if picked is not None:
                    return picked
        if callable(candidate.get("invoke")):
            return candidate
    if hasattr(candidate, "invoke") and callable(candidate.invoke):
        return candidate
    if hasattr(candidate, "create_adapter") and callable(candidate.create_adapter):
        return pick_adapter(candidate.create_adapter(config), config)
    return None


def invoke_adapter(adapter, request):
    if callable(adapter):
        fn = adapter
    elif hasattr(adapter, "invoke") and callable(adapter.invoke):
        fn = adapter.invoke
    else:
        return {"protocolError": "adapter must be a function or expose invoke(request)"}
    try:
        response = fn(request)
    except Exception as exc:  # noqa: BLE001 - report the adapter's own exception text
        return {"threw": True, "message": f"{type(exc).__name__}: {exc}"}
    if inspect.isawaitable(response):
        try:
            import asyncio
            response = asyncio.run(response)
        except Exception as exc:  # noqa: BLE001
            return {"threw": True, "message": f"{type(exc).__name__}: {exc}"}
    checked = validate_response(response)
    if not checked["ok"]:
        return {"response": response, "protocolError": checked["reason"]}
    return {"response": response}
