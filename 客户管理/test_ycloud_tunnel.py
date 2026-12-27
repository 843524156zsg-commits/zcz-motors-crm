"""完全离线。子进程由无网络的本地管道替代。"""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import threading
import unittest
from unittest.mock import patch

import ycloud_tunnel as tunnel


ORIGIN = 'https://trial-fixture.trycloudflare.com'
LINE = ('clock INF |  ' + ORIGIN + '   |\n').encode()


class Child:
    def __init__(self, data=b'', *, quiet=False, stuck=False):
        reader, writer = os.pipe()
        self.stdout = os.fdopen(reader, 'rb', buffering=0)
        self.writer = os.fdopen(writer, 'wb', buffering=0)
        self.writer.write(data)
        if not quiet:
            self.writer.close()
        self.stuck = stuck
        self.calls = []

    def poll(self):
        return None

    def terminate(self):
        self.calls.append('terminate')
        self.writer.close()

    def kill(self):
        self.calls.append('kill')

    def wait(self, timeout=None):
        self.calls.append('wait')
        if timeout and self.stuck:
            raise subprocess.TimeoutExpired('synthetic',timeout)
        return 0


class Budget(threading.Event):
    def __init__(self, attempts):
        super().__init__()
        self.attempts = attempts
        self.delays = []

    def wait(self, timeout=None):
        if not self.is_set():
            self.delays.append(timeout)
            if len(self.delays) >= self.attempts:
                self.set()
        return self.is_set()


class TestTunnel(unittest.TestCase):
    def setUp(self):
        mock = patch.object(subprocess, 'Popen')
        self.popen = mock.start()
        self.addCleanup(mock.stop)
        self.popen.side_effect = AssertionError('测试不允许启动任何真实程序')
        binary = patch.object(tunnel, '_BINARY', Path(__file__).resolve())
        binary.start()
        self.addCleanup(binary.stop)

    def test_origin_only_private_environment_and_own_child(self):
        child = Child(LINE + LINE, quiet=True)
        self.popen.side_effect = [child]
        seen, stop, logs = [], threading.Event(), StringIO()

        def callback(origin):
            seen.append(origin)
            if origin:
                stop.set()

        with redirect_stdout(logs), redirect_stderr(logs):
            tunnel.run(28780, callback, stop)
        self.assertEqual(logs.getvalue(),'')
        self.assertEqual(seen,[ORIGIN,None])
        self.assertEqual(child.calls,['terminate','wait'])
        self.assertTrue(child.stdout.closed)
        args, kw = self.popen.call_args
        self.assertEqual(args[0][args[0].index('--url')+1], 'http://127.0.0.1:28780')
        self.assertEqual(args[0][args[0].index('--metrics')+1], '127.0.0.1:0')
        self.assertIn('--no-autoupdate',args[0])
        self.assertEqual(kw['env'],dict(PATH='/usr/bin:/bin',HOME=kw['cwd'],TMPDIR=kw['cwd']))
        self.assertFalse(Path(kw['cwd']).exists())
        self.assertTrue(kw['close_fds'] and kw['start_new_session'])
        self.assertEqual(kw['stdin'],subprocess.DEVNULL)

    def test_reject_unsafe_port_and_pre_cancel(self):
        for value in ('28780',28780.0,28781,0,True,None):
            with self.assertRaises(ValueError):
                tunnel.run(value,lambda _: None,threading.Event())
        done = threading.Event()
        done.set()
        tunnel.run(28780,self.fail,done)
        self.popen.assert_not_called()

    def test_strict_url_and_no_replacement_from_logs(self):
        for value in (ORIGIN+'.evil.example', ORIGIN+'?q=a', ORIGIN+':999', ORIGIN+'/route',
                      ORIGIN+'@example.org', 'x'+ORIGIN, ORIGIN.upper(), ORIGIN+' '+ORIGIN,
                      'https://-test.trycloudflare.com','https://test-.trycloudflare.com',
                      'https://foo.bad.trycloudflare.com','http://foo.trycloudflare.com'):
            self.popen.side_effect = [Child((value+'\n').encode())]
            seen=[]
            tunnel.run(28780,seen.append,Budget(1))
            self.assertEqual(seen,[])
        self.popen.side_effect = [Child(LINE+LINE.replace(b'trial',b'other'))]
        seen=[]
        tunnel.run(28780,seen.append,Budget(1))
        self.assertEqual(seen,[ORIGIN,None])

    def test_split_pipe_output_connect_then_backoff(self):
        children = [Child(LINE),Child(LINE)]
        self.popen.side_effect = [OSError(ORIGIN), *children]
        seen, stop, logs = [], Budget(3), StringIO()
        read = os.read
        with patch.object(os,'read',side_effect=lambda fd,size: read(fd,3)), \
                redirect_stdout(logs), redirect_stderr(logs):
            tunnel.run(28780,seen.append,stop)
        self.assertEqual(seen,[ORIGIN,None,ORIGIN,None])
        self.assertEqual(stop.delays,[1,2,4])
        self.assertEqual(logs.getvalue(),'')
        self.assertTrue(all(p.stdout.closed for p in children))

    def test_deadline_and_forced_cleanup_no_child_output(self):
        child = Child(quiet=True,stuck=True)
        self.popen.side_effect = [child]
        seen=[]
        with patch.object(tunnel, '_START_TIMEOUT',0):
            tunnel.run(28780,seen.append,Budget(1))
        self.assertEqual(seen,[])
        self.assertEqual(child.calls,['terminate','wait','kill','wait'])
        self.assertTrue(child.stdout.closed)

    def test_callback_failure_revokes_url_and_never_logs(self):
        child = Child(LINE)
        self.popen.side_effect = [child]
        seen, logs = [], StringIO()

        def callback(origin):
            seen.append(origin)
            if origin:
                raise RuntimeError(origin)

        with redirect_stdout(logs), redirect_stderr(logs):
            tunnel.run(28780,callback,Budget(1))
        self.assertEqual(seen,[ORIGIN,None])
        self.assertEqual(logs.getvalue(),'')
        self.assertTrue(child.stdout.closed)


if __name__ == '__main__':
    unittest.main()
