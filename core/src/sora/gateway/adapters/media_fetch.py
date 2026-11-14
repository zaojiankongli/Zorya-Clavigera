"""附件字节的下载口（入站消息链在 QQ 一侧的那一段）。

平台的图片地址由**事件**给出，也就是由对端控制。直接去取是一个典型的
服务端请求伪造（SSRF）入口：事件里写 ``http://127.0.0.1:8080/…`` 就能让
Core 去敲本机服务。这里的门是：

- 只允许 ``https``；
- 主机名解析出的**每一个**地址都必须是全局可路由地址（回环、私有、
  链路本地、保留、组播一律拒绝）；
- 连接钉在已校验的地址上：自己解析一次，给这次请求的 transport 一个
  只含该地址的解析表，httpx 不再走系统 DNS，先解析再连接之间换掉
  解析结果的 DNS 重绑定窗口从根上消失；
- 体量上限与读取期限都有硬界限，超了就地拒绝。
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import anyio
import httpcore
import httpx
from httpcore._backends.anyio import AnyIOStream
from httpcore._backends.base import AsyncNetworkBackend
from httpcore._exceptions import ConnectError

#: 一段入站附件字节的上限。与网关上传口（8 MiB）同一个量级：
#: 平台给的图片本来就该是几百 KB 到几 MB。
MAX_MEDIA_BYTES = 8 * 1024 * 1024
DEFAULT_TIMEOUT_S = 15.0


class MediaFetchError(Exception):
    """下载失败。``code`` 是闭词汇，可读、可计数，不带对端内容。"""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _resolve_pinned(host: str, port: int) -> list[tuple]:
    """把主机名解析成 (family, sockaddr) 列表，交给 transport 钉住。

    解析结果是后面那张白名单表的原料：列表为空说明解析不出任何地址，
    调用方按 host_not_global 拒绝。
    """

    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError:
        return []
    return [(info[0], info[4]) for info in infos]


def _addresses_are_global(infos: list[tuple]) -> bool:
    """对已解析的地址列表做全局可路由判定，规则与逐地址判定一致。"""

    if not infos:
        return False
    for _family, raw in infos:
        try:
            address = ipaddress.ip_address(raw[0])
        except ValueError:
            return False
        # IPv4-mapped IPv6（::ffff:127.0.0.1 / ::ffff:10.0.0.1）的 is_loopback /
        # is_private 对外层 IPv6 判 False——展开成内嵌的 IPv4 再判，否则一个
        # 解析到映射回环地址的域名就能敲到本机服务。
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            return False
        # RFC 6598 共享地址空间（100.64.0.0/10，含部分云厂商元数据服务）：
        # is_private / is_global 都不覆盖它，但它不可全局路由。
        if isinstance(address, ipaddress.IPv4Address) and address in ipaddress.ip_network(
            "100.64.0.0/10"
        ):
            return False
    return True


def _parse_target(url: str) -> tuple[str, int | None]:
    """把 URL 拆成 (host, port)；对端控制的字符串形状一律不可信。

    `urlsplit` 对括号不配对的 IPv6 地址直接抛 ``ValueError``，``port`` 属性
    在端口非数字时同样抛——这两个异常都归一成 ``invalid_url``，不让解析
    错误以裸 ``ValueError`` 穿过下载门（调用方只接 ``MediaFetchError``）。
    """

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise MediaFetchError("invalid_url") from exc
    # 明文 http 只接受 loopback：同机部署的媒体代理/转存服务会用
    # （http://127.0.0.1:<port>/…）提供图片，公网 http 会变成明文请求伪造入口。
    # 非 loopback 的 http 在这里拒绝；loopback 仍要过下面的全局地址门，
    # 生产路径的 _guard 会把它判成 host_not_global，安全边界没有放宽。
    if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise MediaFetchError("https_required")
    if parts.scheme not in {"http", "https"}:
        raise MediaFetchError("https_required")
    host = parts.hostname
    if not host:
        raise MediaFetchError("invalid_url")
    if port is not None and not 0 < port <= 65535:
        raise MediaFetchError("invalid_url")
    return host, port


class _PinnedAddressBackend(AsyncNetworkBackend):
    """连接只发往构造时给定的那批地址的传输后端。

    httpcore 的连接建立走 connect_tcp(host, port)，host 是 URL 里的
    主机名。本后端忽略主机名，把连接直接拨到已通过全局可路由判定的
    地址上：DNS 重绑定窗口从根上消失。TLS 的 SNI 与证书校验仍按 URL
    主机名走——那一步在 start_tls 里，与这里的拨号地址互不影响。
    """

    def __init__(self, infos: list[tuple]) -> None:
        self._infos = infos

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ):
        last: OSError | None = None
        options = list(socket_options or [])
        for _family, sockaddr in self._infos:
            addr = sockaddr[0] if isinstance(sockaddr, tuple) else sockaddr
            addr_port = sockaddr[1] if isinstance(sockaddr, tuple) and len(sockaddr) > 1 else port
            try:
                with anyio.fail_after(timeout):
                    stream = await anyio.connect_tcp(
                        remote_host=addr,
                        remote_port=addr_port,
                        local_host=local_address,
                    )
                # httpcore 默认经 socket_options 传 TCP_NODELAY 等选项；
                # AnyIOBackend 在连接后逐项 setsockopt，这里同样处理，
                # 与系统路径的 socket 行为一致。
                for option in options:
                    stream._raw_socket.setsockopt(*option)
                return AnyIOStream(stream)
            except OSError as exc:
                last = exc
        raise ConnectError("pinned addresses refused the connection") from last


class AttachmentFetcher:
    """按上面的门取回一段字节。

    ``allow_private_hosts`` 只给测试用：本机起的假服务必然在回环地址上，
    而生产路径不允许。它由适配器自己构造，用户配置碰不到。
    """

    def __init__(
        self,
        *,
        max_bytes: int = MAX_MEDIA_BYTES,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        allow_private_hosts: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self._max_bytes = max_bytes
        self._timeout_s = timeout_s
        self._allow_private_hosts = allow_private_hosts
        self._transport = transport

    async def _guard(self, url: str) -> list[tuple] | None:
        """解析并校验 URL 的主机名，返回钉住连接用的地址表。

        返回 None 表示跳过钉住（测试路径）：调用方自带 transport 时连接
        去哪由 transport 决定，allow_private_hosts 时本机地址就是要去的
        地址。校验过的地址表交给 fetch() 的传输层。
        """

        host, port = _parse_target(url)
        if self._allow_private_hosts or self._transport is not None:
            return None
        # getaddrinfo 是同步解析，放进线程池：解析慢时不能把整个事件循环
        # （含 QQ 适配器自己的心跳 ACK）一起卡住。解析本身也要有上界：
        # 共享线程池被占满的代价不该由一条恶意主机名决定。
        try:
            infos = await asyncio.wait_for(
                asyncio.to_thread(_resolve_pinned, host, port or 443),
                timeout=5.0,
            )
        except TimeoutError as exc:
            raise MediaFetchError("dns_timeout") from exc
        if not _addresses_are_global(infos):
            raise MediaFetchError("host_not_global")
        return infos

    async def fetch(self, url: str) -> bytes:
        pinned = await self._guard(url)
        # trust_env=False：环境里的 HTTP(S)_PROXY 会让真正的连接由代理完成，
        # _guard 里「地址全是全局可路由」的前提就被绕过了。IP 校验要约束的
        # 是这次连接本身，代理不该在门外换掉它。
        client_kwargs: dict[str, object] = {
            "timeout": self._timeout_s,
            "trust_env": False,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        elif pinned is not None:
            # 连接钉在已校验的地址上：httpx 的 transport 是 httpcore
            # AsyncConnectionPool 的薄包装，直接构造池并注入自定义
            # network_backend。连接阶段不查询系统 DNS，校验过的地址
            # 与实际连接的地址是同一份；TLS 的 SNI 与证书仍按 URL
            # 主机名校验。
            client_kwargs["transport"] = httpx.AsyncHTTPTransport()
            client_kwargs["transport"]._pool = httpcore.AsyncConnectionPool(
                network_backend=_PinnedAddressBackend(pinned),
            )
        body = bytearray()
        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                async with client.stream("GET", url) as response:
                    if not 200 <= response.status_code < 300:
                        # 3xx 也不是内容：follow_redirects=False 时拿到的
                        # 是重定向页本身，把它存成图片只会喂给视觉模型一段
                        # 垃圾字节。
                        raise MediaFetchError("http_error")
                    declared = response.headers.get("content-length")
                    if declared is not None and declared.isdigit():
                        if int(declared) > self._max_bytes:
                            raise MediaFetchError("too_large")
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > self._max_bytes:
                            raise MediaFetchError("too_large")
                        body.extend(chunk)
        except MediaFetchError:
            raise
        except (httpx.HTTPError, httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
            # InvalidURL / UnsupportedProtocol 不在 HTTPError 之下：URL 形态
            # 是对端给的，解析层没拦住的形状在这里归一成传输错误，不让一条
            # 脏 URL 掀翻接收会话。
            raise MediaFetchError("transport_error") from exc
        if not body:
            raise MediaFetchError("empty_body")
        return bytes(body)
