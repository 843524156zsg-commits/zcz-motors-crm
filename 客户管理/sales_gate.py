"""Only readiness and a rotating, non-secret generation. No provider credentials."""
import json,os,re,secrets,time
from pathlib import Path

def deployed(root):
    """A stale, invalid or unreadable marker must never imply legacy queue mode."""
    try:
        (Path(root)/'.正式回复状态').lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True

def read(root):
    try:
        p=Path(root)/'.正式回复状态'
        if p.is_symlink() or p.stat().st_mode&0o077 or p.stat().st_uid!=os.getuid(): raise ValueError
        d=json.loads(p.read_text())
        if d['mode'] in ('on','draft') and re.fullmatch('[0-9a-f]{32}',d['epoch']) and 0<=time.time()-d['beat']<20:
            return d['mode'],d['epoch']
    except (OSError,ValueError,TypeError,KeyError): pass
    return 'offline',''

def write(root,mode,epoch):
    root=Path(root)
    prev=read(root)
    def put(name,data):
        tmp=root/(name+'.'+secrets.token_hex(8))
        with tmp.open('x') as f:
            os.fchmod(f.fileno(),0o600)
            f.write(data)
        os.replace(tmp,root/name)
    put('.正式回复状态',json.dumps(dict(mode=mode,epoch=epoch,beat=time.time())))
    if prev!=(mode,epoch): put('.实时刷新',secrets.token_hex(16))
