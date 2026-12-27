"""Record a confirmed single human text reply in the private WhatsApp archive.

Only the trusted worker calls this after an actual receipt. Never use a preview,
an accepted submission or an untrusted client field as proof. No network access.
"""
from contextlib import closing
from hashlib import sha256
import re

if __package__:
    from . import whatsapp_events as wa
    from .sales_wire import OWN
else:
    import whatsapp_events as wa
    from sales_wire import OWN


_RANK = ('', 'sent', 'failed', 'delivered', 'read')


def _require(ok):
    if not ok:
        raise ValueError('外发记录与已核实消息不符，禁止重复发送。')


def _id(mid, peer):
    _require(type(mid) is str and re.fullmatch(r'wamid\.[!-~]{1,1018}', mid)
             and type(peer) is str and re.fullmatch(r'\+[1-9][0-9]{6,14}', peer)
             and peer != OWN and not wa.is_test_number(peer))
    return sha256(mid.encode()).hexdigest()


def _highest(con, digest, peer):
    rows = con.execute('SELECT status FROM receipts WHERE mid=? AND peer=?', (digest, peer))
    return max((s for s, in rows if s in _RANK), key=_RANK.index, default='')


def status(mid, peer, root):
    """Query by the raw WhatsApp ID and exact E.164 number. Empty means unverified."""
    try:
        digest = _id(mid, peer)
    except ValueError:
        return ''
    con = wa._database(root)
    if con is None:
        return ''
    with closing(con):
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipts'").fetchone():
            return ''
        return _highest(con, digest, peer)


def archive_sent(job, peer, text, result, waba_id, phone_number_id, stamp, root):
    """Add one confirmed text or enrich its exact echo. Return the strongest receipt."""
    _require(type(result) is dict and result.get('state') in ('sent', 'delivered', 'read')
             and type(job) is dict and job.get('mode', 'reply') == 'reply' and not job.get('mediaIds')
             and all(type(x) is str and re.fullmatch('[0-9]{1,32}', x) for x in (waba_id, phone_number_id))
             and type(stamp) is int and 0 < stamp < 10**10)
    digest = _id(result.get('mid'), peer)
    if 'key' in job:
        _require(type(job['key']) is str and
                 wa._links([dict(key=job['key'],phone=peer,waLinked=True)])[0].get(peer)==job['key'])
    zh = job.get('text')
    _require(all(type(v) is str and v.strip() and '\0' not in v and len(v)<=4096 for v in (zh,text)))
    values = (digest, peer, stamp, 'out', text, zh, 'CRM 真人代回')
    scope = sha256((waba_id+'/'+phone_number_id).encode()).hexdigest()
    with closing(wa._database(root, True)) as con, con:
        con.execute('BEGIN IMMEDIATE')
        for sql in wa.SCHEMA:
            con.execute(sql)
        con.execute('INSERT OR IGNORE INTO account VALUES (1,?)', (scope,))
        if con.execute('SELECT scope FROM account').fetchone() != (scope,):
            raise PermissionError('收件账户不符，未登记。')
        _require(not con.execute('SELECT 1 FROM receipts WHERE mid=? AND peer<>?', (digest,peer)).fetchone())
        existing = con.execute('SELECT * FROM messages WHERE mid=?', (digest,)).fetchone()
        if existing is None:
            con.execute('INSERT INTO messages VALUES (?,?,?,?,?,?,?)', values)
        elif wa._reply_echo(values, existing):
            # The echo has the actual platform time. Keep it and attach the original Chinese.
            con.execute('UPDATE messages SET zh=?,kind=? WHERE mid=?', (zh, values[6], digest))
        else:
            _require(existing[:2] == values[:2] and existing[3:] == values[3:]
                     and abs(existing[2]-stamp) <= 60)
        state = result['state']
        if not con.execute('SELECT 1 FROM receipts WHERE mid=? AND peer=? AND status=?',
                           (digest, peer, state)).fetchone():
            con.execute('INSERT INTO receipts VALUES (?,?,?,?)', (digest,peer,state,stamp))
        return _highest(con, digest, peer)
