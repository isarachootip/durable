"""HTTP reverse proxy forwarding /temporal/* to the local Temporal Web UI."""
import os

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

TEMPORAL_UI_UPSTREAM = os.environ.get("TEMPORAL_UI_UPSTREAM", "http://127.0.0.1:8233").rstrip("/")
HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
    "content-encoding", "accept-encoding",
})

router = APIRouter()


def _filter_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in HOP_BY_HOP}


@router.api_route("/temporal", methods=["GET"])
async def redirect_temporal_root() -> RedirectResponse:
    return RedirectResponse(url="/temporal/", status_code=307)


@router.api_route("/temporal/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
async def proxy_temporal_ui(subpath: str, request: Request) -> Response:
    query = f"?{request.url.query}" if request.url.query else ""
    target_url = f"{TEMPORAL_UI_UPSTREAM}/temporal/{subpath}{query}"
    req_headers = _filter_headers(dict(request.headers))
    body = await request.body()

    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            upstream = await client.request(
                method=request.method,
                url=target_url,
                headers=req_headers,
                content=body if body else None,
            )
    except httpx.HTTPError as exc:
        return Response(
            content=f"Temporal Web UI upstream unavailable: {exc}",
            status_code=502,
            media_type="text/plain",
        )

    resp_headers = _filter_headers(dict(upstream.headers))
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=resp_headers,
        media_type=upstream.headers.get("content-type"),
    )
