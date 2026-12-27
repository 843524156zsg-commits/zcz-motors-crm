"""Private inbound attachments. Acknowledge the signed event before fetching.

Only the receiver accesses temporary locators. Readers join on messages.mid,
select status='ready' and recheck the bound contact before serving any bytes.
"""
from contextlib import closing
from hashlib import sha256
import time

if __package__:
    from . import whatsapp_events as wa, ycloud_media
else:
    import whatsapp_events as wa
    import ycloud_media


_TABLE = """CREATE TABLE IF NOT EXISTS inbound_assets (
    mid TEXT PRIMARY KEY NOT NULL REFERENCES messages(mid),
    sha256 TEXT NOT NULL, kind TEXT NOT NULL, mime TEXT NOT NULL,
    size INTEGER, status TEXT NOT NULL DEFAULT 'pending',
    link TEXT, expires INTEGER NOT NULL, due INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0, needs_key INTEGER NOT NULL DEFAULT 0,
    raw BLOB,
    CHECK ((status='ready' AND link IS NULL AND raw IS NOT NULL AND size IS NOT NULL
            AND size>0 AND length(raw)=size)
        OR (status='pending' AND link IS NOT NULL AND raw IS NULL)
        OR (status='expired' AND link IS NULL AND raw IS NULL))
)"""
_LIFETIME = 7 * 86400
_LEASE = 90
_BACKOFF = (3, 10, 30, 60, 300, 900, 3600)


def enqueue(con, mid, info, now):
    """Called by the verified one-message transaction. Never fetch here."""
    con.execute(_TABLE)
    con.execute("CREATE INDEX IF NOT EXISTS inbound_due ON inbound_assets(due) WHERE status='pending'")
    prior = con.execute('SELECT sha256,kind,mime,size FROM inbound_assets WHERE mid=?', (mid,)).fetchone()
    metadata = info['sha256'], info['kind'], info['mime']
    if prior:
        if prior[:3] != metadata or None not in (prior[3], info['size']) and prior[3] != info['size']:
            raise ValueError('同一消息的附件标识冲突')
        return  # A redelivery cannot undo a completed download or its retry delay.
    con.execute('''INSERT INTO inbound_assets(mid,sha256,kind,mime,size,link,expires)
                   VALUES (?,?,?,?,?,?,?)''',
                (mid, *metadata, info['size'], info['link'], int(now) + _LIFETIME))


def _exists(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inbound_assets'").fetchone()


def _has_inbox(root):
    return (wa.inbox_root(root) / '私有推送' / '收件.sqlite3').is_file()


def stats(root):
    counts = dict(ready=0, pending=0, expired=0)
    if _has_inbox(root):
        # Keep the same SQLite open mode as the receiver: mixing ro and rw
        # handles in one macOS process can break journal locks under load.
        with closing(wa._database(root, create=True)) as con:
            con.execute('PRAGMA query_only=ON')
            if _exists(con):
                for status, total in con.execute('SELECT status,COUNT(*) FROM inbound_assets GROUP BY status'):
                    counts[status] = total
    return counts


_NEXT = """SELECT a.mid,a.expires,a.attempts,a.link,a.mime,a.kind,a.sha256,a.size
           FROM inbound_assets a JOIN messages m ON m.mid=a.mid
           WHERE m.side='in' AND a.status='pending'
             AND (a.expires<=? OR (a.due<=? AND (a.needs_key=0 OR ?)))
           ORDER BY a.due, a.rowid LIMIT 1"""


def process_one(root, api_key=None):
    """One bounded download or expiry, outside the receiver's transaction."""
    now = int(time.time())
    query = (now, now, int(bool(api_key)))
    if not _has_inbox(root):
        return False
    with closing(wa._database(root, create=True)) as con:
        if not _exists(con) or not con.execute(_NEXT, query).fetchone():
            return False
        con.execute('PRAGMA secure_delete=ON')
        with con:
            con.execute('BEGIN IMMEDIATE')
            job = con.execute(_NEXT, query).fetchone()
            if not job:
                return False
            mid, expiry, attempts, link, mime, kind, digest, size = job
            if expiry <= now:
                con.execute("UPDATE inbound_assets SET link=NULL,status='expired' WHERE mid=?", (mid,))
                return True
            # Lease expires after a crash. A late worker cannot overwrite its successor.
            con.execute('UPDATE inbound_assets SET attempts=attempts+1,due=? WHERE mid=?',
                        (now + _LEASE, mid))
        info = dict(link=link, mime=mime, kind=kind, sha256=digest, size=size)
        claim = (mid, attempts + 1)
        match = " WHERE mid=? AND attempts=? AND status='pending'"
        try:
            raw = ycloud_media.download(info, api_key)
            if (type(raw) is not bytes or not raw or size not in (None, len(raw))
                    or sha256(raw).hexdigest() != digest):
                raise ycloud_media.MediaError('integrity')
        except Exception as error:
            # No errors, tokens, remote body or URLs are copied into CRM or logs.
            code = str(error) if isinstance(error, ycloud_media.MediaError) else ''
            now = int(time.time())
            with con:
                if code == 'expired' or expiry <= now:
                    con.execute("UPDATE inbound_assets SET link=NULL,status='expired'" + match, claim)
                else:
                    needs_key = code == 'credential' and not api_key
                    delay = 0 if needs_key else _BACKOFF[min(attempts, len(_BACKOFF)-1)]
                    con.execute('UPDATE inbound_assets SET due=?,needs_key=?' + match,
                                (now + delay, int(needs_key), *claim))
            return True
        with con:
            con.execute("""UPDATE inbound_assets SET status='ready',link=NULL,size=?,raw=?,
                           needs_key=0,due=0""" + match, (len(raw), raw, *claim))
        return True
