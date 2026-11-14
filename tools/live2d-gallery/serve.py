"""本地静态服务器：以仓库根目录为根，供画廊页面读取模型与 Cubism 运行库。

比 python -m http.server 多两件事：
  1. 请求的路径没有扩展名时，补上 .js —— shell/vendor/cubism/dist 里的模块互相按
     TypeScript 的写法引用（"./id/cubismidmanager"），浏览器不接受缺扩展名的地址。
  2. 明确几类文件的内容类型，并且不缓存，改完刷新就能看到。
"""

import argparse
import functools
import http.server
import os
import pathlib
import socketserver
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
GALLERY_URL = "/tools/live2d-gallery/"


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map)
    extensions_map.update({
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".json": "application/json",
        ".css": "text/css",
        ".html": "text/html",
        ".moc": "application/octet-stream",
        ".moc3": "application/octet-stream",
        ".wasm": "application/wasm",
        ".png": "image/png",
        ".motion3.json": "application/json",
    })

    def do_GET(self):
        self.rewrite_extension()
        super().do_GET()

    def do_HEAD(self):
        self.rewrite_extension()
        super().do_HEAD()

    def rewrite_extension(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path.endswith("/"):
            return
        filesystem = self.translate_path(self.path)
        if os.path.exists(filesystem):
            return
        if os.path.isfile(filesystem + ".js"):
            self.path = self.path + ".js"

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    # 一个模型页面会同时取动作、纹理、物理等几十个文件，排队长度留宽一点，
    # 默认的 5 在同时开着画廊与检查脚本时会丢掉连接。
    request_queue_size = 128

    def handle_error(self, request, client_address):
        # 浏览器中途取消一个还没传完的请求是常态（换模型、关标签页），
        # 这类连接中断不是服务器故障，不往日志里写整段回溯。
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionAbortedError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


def main():
    parser = argparse.ArgumentParser(description="启动 Live2D 模型画廊的本地服务器")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    handler = functools.partial(Handler, directory=str(REPO_ROOT))
    with Server((args.host, args.port), handler) as httpd:
        print("画廊地址 http://" + args.host + ":" + str(args.port) + GALLERY_URL)
        print("仓库根目录 " + str(REPO_ROOT))
        print("按 Ctrl+C 结束")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
