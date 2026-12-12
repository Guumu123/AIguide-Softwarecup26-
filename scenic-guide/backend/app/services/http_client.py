"""按上游复用的长连接客户端池。

首音频链路每轮要访问 DashScope 两次（转写 + 生成）以及 Dify 一次，
每次新建 `httpx.AsyncClient` 都会重新握手，首轮还要额外承担冷启动。
这里按「事件循环 + 上游名」复用客户端：同一轮问答复用同一条 TCP/TLS 连接，
跨轮同样复用，既省握手时间也避免短时间大量建连。

不同上游的超时要求不同（DashScope 90 s、Dify 20 s），因此按上游名分池，
不共用同一个客户端实例。
"""

from __future__ import annotations

import asyncio
import logging

import httpx


logger = logging.getLogger(__name__)

_clients: dict[tuple[asyncio.AbstractEventLoop, str], httpx.AsyncClient] = {}

# 方案 09 §5.5 建议的连接池参数：连接池上限 20，空闲连接保留 60 s。
# 默认 httpx 的 keepalive_expiry 只有 5 s，跨轮问答时连接容易被回收重建。
_LIMITS = httpx.Limits(
    max_keepalive_connections=20,
    keepalive_expiry=60.0,
)


def shared_client(name: str, timeout: httpx.Timeout) -> httpx.AsyncClient:
    """返回当前事件循环下指定上游的复用客户端；已关闭时重建。"""
    loop = asyncio.get_running_loop()
    key = (loop, name)
    client = _clients.get(key)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(timeout=timeout, limits=_LIMITS)
        _clients[key] = client
        logger.debug("opened shared http client %s", name)
    return client


async def close_clients() -> None:
    """关闭全部复用客户端（应用退出时调用）。"""
    for key, client in list(_clients.items()):
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001
            logger.debug("failed to close shared http client %s", key[1], exc_info=True)
        _clients.pop(key, None)
