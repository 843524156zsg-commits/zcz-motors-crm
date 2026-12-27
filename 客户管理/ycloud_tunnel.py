"""只为本机独立收件端口管理临时通道。无凭据、日志或业务操作。"""
import os
from pathlib import Path
import re
import selectors
import subprocess
import tempfile
import time


_BINARY = Path(__file__).resolve().parent / '销售助手' / 'var' / 'pilot-tools' / 'cloudflared'
_ORIGIN = re.compile(rb'https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com')
_START_TIMEOUT = 90
_STABLE = 60
_LINE_LIMIT = 8192


def _launch(home):
    if _BINARY.is_symlink() or not _BINARY.is_file():
        raise OSError('临时通道程序不可用')
    return subprocess.Popen(
        [str(_BINARY), 'tunnel', '--no-autoupdate', '--protocol', 'http2',
         '--metrics', '127.0.0.1:0', '--url', 'http://127.0.0.1:28780'],
        env={'PATH': '/usr/bin:/bin', 'HOME': home, 'TMPDIR': home}, cwd=home,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        close_fds=True, start_new_session=True, bufsize=0)


def _lines(proc, stop):
    # 管道可能长时间完全安静。等待换行或持续阻塞读取会使停止请求失效。
    deadline = time.monotonic() + _START_TIMEOUT
    tail = b''
    discard = published = False
    with selectors.DefaultSelector() as poller:
        poller.register(proc.stdout, selectors.EVENT_READ)
        while not stop.is_set() and proc.poll() is None:
            if not published and time.monotonic() >= deadline:
                break
            if not poller.select(0.2):
                continue
            block = os.read(proc.stdout.fileno(), 4096)
            if not block:
                break
            if published:
                continue  # 继续排空输出，不存储、转发或重新识别日志内容。
            chunks = (tail + block).split(b'\n')
            tail = chunks.pop()
            for line in chunks:
                if not discard and len(line) <= _LINE_LIMIT:
                    matches = [token for token in line.split() if _ORIGIN.fullmatch(token)]
                    if len(matches) == 1 and not stop.is_set() and proc.poll() is None:
                        published = True
                        yield matches[0].decode('ascii')
                        break
                discard = False
            if discard or len(tail) > _LINE_LIMIT or published:
                tail = b''
                discard = True


def _reap(proc):
    try:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    finally:
        proc.stdout.close()


def run(port, on_url, stop):
    """阻塞至 stop.set()。回调应快速返回，域名发现不代表端到端验证成功。"""
    if type(port) is not int or port != 28780 or not callable(on_url):
        raise ValueError('仅支持本机专用收件端口及有效回调')
    delay = 1
    while not stop.is_set():
        opened = None
        try:
            with tempfile.TemporaryDirectory(prefix='zcz-receiver-') as home:
                proc = _launch(home)
                try:
                    for origin in _lines(proc, stop):
                        opened = time.monotonic()
                        on_url(origin)
                finally:
                    try:
                        _reap(proc)
                    finally:
                        if opened is not None:
                            on_url(None)
        except Exception:
            # 子进程输出和回调异常可能包含临时入口。只做有界退避。
            pass
        if opened is not None and time.monotonic() - opened >= _STABLE:
            delay = 1
        if stop.wait(delay):
            break
        delay = min(delay * 2, 60)
