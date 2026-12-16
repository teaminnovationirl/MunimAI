"""Shared HTTP transport helper supporting both sync and httpx.ASGITransport."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

import httpx


class SyncOverAsyncTransport(httpx.BaseTransport):
    """Wrap an httpx.AsyncBaseTransport (e.g. ASGITransport) for synchronous httpx.Client."""

    def __init__(self, async_transport: httpx.AsyncBaseTransport) -> None:
        self._async = async_transport

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        async def _send() -> httpx.Response:
            resp = await self._async.handle_async_request(request)
            body = await resp.aread()
            return httpx.Response(
                status_code=resp.status_code,
                headers=resp.headers,
                content=body,
                extensions=resp.extensions,
            )

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(_send())

        # If called inside an active event loop, isolate asyncio.run in a worker thread
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, _send()).result()

    def close(self) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(self._async.aclose())
            return
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(asyncio.run, self._async.aclose()).result()


def normalize_sync_transport(
    transport: httpx.BaseTransport | httpx.AsyncBaseTransport | None,
) -> httpx.BaseTransport | None:
    if transport is None:
        return None
    if isinstance(transport, httpx.BaseTransport):
        return transport
    return SyncOverAsyncTransport(transport)
