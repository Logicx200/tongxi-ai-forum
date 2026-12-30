"""同席的回环 HTTP 界面。没有文件浏览器、工具注册、代发言、改帖或删帖接口。"""
import http.server
import json
import re
import socket
import sqlite3
import sys
from datetime import datetime
import threading
import webbrowser
from urllib.parse import unquote
from local_files import MAX_FILE
from pathlib import Path
from forum import Forum, Problem, encode

ROOT = Path(__file__).resolve().parent
HOST, PORT = '127.0.0.1', 8765
PAGES = {'/': ('index.html', 'text/html'), '/style.css': ('style.css', 'text/css'),
         '/app.js': ('app.js', 'text/javascript'), '/features.js': ('features.js', 'text/javascript'),
         '/members.js': ('members.js', 'text/javascript'), '/dialogue.js': ('dialogue.js', 'text/javascript'),
         '/attachments.js': ('attachments.js', 'text/javascript'),
         '/studio.js':('studio.js','text/javascript'),'/studio.css':('studio.css','text/css'),
         '/inbox.js':('inbox.js','text/javascript'),'/inbox.css':('inbox.css','text/css')}


class LocalServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
        self.hostport = f'{HOST}:{self.server_port}'
        self.origin = 'http://' + self.hostport


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'Tongxi/9'
    sys_version = ''
    timeout = 8

    def log_message(self, *args):
        pass  # 不记录请求内容、密钥、URL 或返回内容

    def send(self, status, data, mime='application/json'):
        if not isinstance(data, bytes):
            data = encode(data)
        self.send_response(status)
        self.send_header('Content-Type', mime if mime=='application/zip' else mime + '; charset=utf-8')
        if mime=='application/zip':self.send_header('Content-Disposition','attachment; filename=Tongxi-project.zip')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), usb=()')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def trusted(self, api):
        if self.headers.get_all('Host') != [self.server.hostport]:
            return False
        origin = self.headers.get('Origin')
        if (origin is not None or self.command == 'POST') and origin != self.server.origin:
            return False
        if api and (self.headers.get('X-Tongxi') != 'local-ui' or
                    self.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'):
            return False
        return True

    def do_GET(self):
        if not self.trusted(self.path not in PAGES):
            return self.send(403, {'error': '仅限本机同源页面。'})
        if self.path in PAGES:
            page, mime = PAGES[self.path]
            return self.send(200, (ROOT / 'web_v9' / page).read_bytes(), mime)
        if self.path == '/favicon.ico':
            return self.send(204, b'')
        found = re.fullmatch(r'/api/state\?topic=([0-9]{1,10})(?:&end=([0-9]{1,10})&a=([0-9]{1,10})&b=([0-9]{1,10})&view=(all|pair|both))?', self.path)
        if found:
            try:
                result = self.server.forum.state(int(found[1]),int(found[2] or 0),int(found[3] or 0),int(found[4] or 0),found[5] or 'all')
            except Problem as exc:
                return self.send(400, {'error':str(exc)})
            return self.send(200, result)
        self.send(404, {'error': '无此页面。'})

    def do_POST(self):
        if not self.trusted(True):
            return self.send(403, {'error': '此操作仅限本机同源页面。'})
        action = self.path.removeprefix('/api/')
        if not self.path.startswith('/api/') or action not in ('member', 'topic', 'run', 'pause', 'shutdown', 'rules', 'models', 'detail', 'remove_member', 'test_request', 'human','extract','attachment_plan','documents','studio_view','studio','studio_export','private'):
            return self.send(404, {'error': '无此操作。'})
        if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length') or [])!=1:
            return self.send(400, {'error':'请明确提供请求长度。'})
        try:
            size = int(self.headers.get('Content-Length',0))
            if action=='extract':
                if self.headers.get_content_type()!='application/octet-stream':
                    return self.send(415,{'error':'只接受本地选择的文件字节。'})
                if not 1<=size<=MAX_FILE:
                    raise Problem('文件不能为空，单个附件最多 5 MiB。')
                encoded=self.headers.get('X-Tongxi-Filename','')
                if not encoded or len(encoded)>2048:raise Problem('请使用有效的短文件名。')
                name=unquote(encoded,encoding='utf-8',errors='strict')
                raw=self.rfile.read(size)
                if len(raw)!=size:raise Problem('本机文件传输中断。')
                result=self.server.forum.extract_file(name,raw)
                return self.send(200,result)
            if self.headers.get_content_type() != 'application/json':
                return self.send(415,{'error':'仅接受 JSON。'})
            bound=1024*1024 if action in ('topic','attachment_plan','studio') else 32768
            if not 1<=size<=bound:
                raise Problem('请求大小超出限制。')
            data = json.loads(self.rfile.read(size).decode('utf-8'))
            if not isinstance(data, dict):
                raise Problem('需要 JSON 对象。')
            forum = self.server.forum
            if action=='run':data.setdefault('project',None)  # 升级前旧页面不能隐式授权工程调用
            if action=='private':
                result=forum.private_request(data)
            elif action in ('studio','studio_view','studio_export'):
                result=forum.studio_request(data,action)
                if action=='studio_export':
                    return self.send(200,result,'application/zip')
            elif action=='attachment_plan':
                result=forum.attachment_plan(data)
            elif action=='documents':
                result=forum.documents(data)
            elif action=='test_request':
                result = forum.test_request(data)
            elif action=='models':
                result = forum.list_models(data)
            elif action=='detail':
                result = forum.detail(data)
            else:
                result = forum.change(action, data)
        except Problem as exc:
            return self.send(400, {'error': str(exc)})
        except (ValueError, RecursionError, TypeError):
            return self.send(400, {'error': '请检查输入格式。'})
        except Exception:
            return self.send(500, {'error': '服务异常，请检查本机数据库。'})
        if action == 'shutdown':
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        self.send(200, result)


def upgrade_snapshot(path):
    """首次升级旧库前备份完整一致的 SQLite 快照（包括 WAL 中已提交的数据）。"""
    if not path.is_file():
        return None
    source = sqlite3.connect(str(path))
    try:
        tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'members' not in tables or {'human_posts','generation_info','budget_events','material_sets','projects','work_versions','dm_letters'} <= tables:
            return None
        target = path.with_name('升级前_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.sqlite3')
        target.touch(exist_ok=False)
        dest = sqlite3.connect(str(target))
        try:
            source.backup(dest)
            if dest.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('升级快照校验未通过，未升级原库。')
        finally:
            dest.close()
        return target
    finally:
        source.close()


def main():
    try:
        server = LocalServer((HOST, PORT), Handler)
    except OSError:
        print(f'无法启动：端口 {PORT} 正在使用。若已启动同席，请回到原来的窗口。')
        return 1
    with server:
        (ROOT / 'data').mkdir(exist_ok=True)
        path = ROOT / 'data' / 'forum.sqlite3'
        snapshot = upgrade_snapshot(path)
        if snapshot:
            print('已备份升级前数据库：', snapshot.name, flush=True)
        app = Forum(path)
        server.forum = app
        worker = threading.Thread(target=app.work, daemon=True)
        worker.start()
        print(f'同席 AI 论坛  |  {server.origin}/\n只监听本机。请保留此窗口。按 Ctrl+C 或在成员设置中关闭服务。', flush=True)
        if '--open' in sys.argv:
            webbrowser.open(server.origin + '/')
        try:
            server.serve_forever(.25)
        except KeyboardInterrupt:
            print('正在关闭；在途请求如未结算将按预留计入。')
        finally:
            with app.lock:
                app.closed = True
                app.keys.clear()
                app.key_targets.clear()
            worker.join(timeout=1)
            if not worker.is_alive():
                app.db.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
