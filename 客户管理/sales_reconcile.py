"""Local receipt pointers. No outbound path, credentials, text or phone copies."""
from contextlib import closing
import json
from pathlib import Path
import re
import time

import assistant_queue as aq
import crm
import sales_receipt
import sales_wire
import whatsapp_events as wa

_TABLE = """CREATE TABLE IF NOT EXISTS aq_receipt_links (
    job TEXT PRIMARY KEY NOT NULL REFERENCES aq_jobs(id),
    provider TEXT NOT NULL UNIQUE, mid TEXT UNIQUE,
    waba TEXT NOT NULL, line TEXT NOT NULL, stamp INTEGER NOT NULL)"""


def _check(ok):
    if not ok:
        raise ValueError('回执与交办不符，请核对，禁止重发。')


def _item(db, job, peer):
    item = aq._read(db, job)
    _check(item['id']==job and item['mode']=='reply' and not item.get('mediaIds')
           and item['state'] in ('uncertain','sent','delivered') and item['foreign'])
    saved = json.loads(db.execute('SELECT payload FROM aq_jobs WHERE id=?',(job,)).fetchone()[0])
    row = dict(key=item['key'], phone=peer, waLinked=True)
    _check(saved.get('_binding')==aq._binding(row,job) and wa._links([row])[0].get(peer)==item['key'])
    mark = db.execute('SELECT digest FROM aq_previews WHERE job=?',(job,)).fetchone()
    _check(mark and mark[0]==crm.signature([item['key'],item['text'],item['foreign']]))
    return item


def _valid(peer,provider,mid,waba,line,stamp):
    _check(sales_wire._provider(provider) and type(stamp) is int and stamp>0 and
           all(type(x) is str and re.fullmatch('[0-9]{1,32}',x) for x in (waba,line)))
    if mid=='':
        _check(type(peer) is str and wa._number(peer)==peer and peer
               and peer!=sales_wire.OWN and not wa.is_test_number(peer))
    else:
        sales_receipt._id(mid,peer)


def remember(job_id,peer,provider,mid,waba,line,stamp):
    _valid(peer,provider,mid,waba,line,stamp)
    with aq._writer() as db:
        item = _item(db,job_id,peer)
        _check(mid or item['state']=='uncertain')
        db.execute(_TABLE)
        current = db.execute('SELECT provider,mid,waba,line,stamp FROM aq_receipt_links WHERE job=?',
                             (job_id,)).fetchone()
        if current:
            _check(tuple(current)==(provider,current[1],waba,line,stamp) and current[1] in (None,mid))
            if current[1] is None and mid:
                db.execute('UPDATE aq_receipt_links SET mid=? WHERE job=?',(mid,job_id))
        else:
            db.execute('INSERT INTO aq_receipt_links VALUES (?,?,?,?,?,?)',
                       (job_id,provider,mid or None,waba,line,stamp))
    return True


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='aq_receipt_links'").fetchone()


def restore():
    if not crm.DB.exists():
        return {}
    now = int(time.time())
    waiting = {}
    with closing(crm.readonly()) as db:
        if not _exists(db):
            return {}
        rows = db.execute('SELECT j.client,l.job,l.provider,l.mid,l.waba,l.line,l.stamp '
                          'FROM aq_receipt_links l JOIN aq_jobs j ON j.id=l.job '
                          'WHERE l.stamp>? AND l.stamp<=?',(now-86400,now)).fetchall()
        if not rows:
            return {}
        links = {key:peer for peer,key in wa._links(crm.snapshot()['rows'])[0].items()}
        for key,job,provider,mid,waba,line,stamp in rows:
            try:
                peer = links[key]
                _valid(peer,provider,mid or '',waba,line,stamp)
                item = _item(db,job,peer)
                if mid or item['state']=='uncertain':
                    waiting[job]=(item,peer,item['foreign'],provider,mid or '',waba,line,stamp)
            except (ValueError,KeyError,TypeError):
                continue
    return waiting


def failed(job_id,mid,peer,root):
    if Path(root).resolve()!=crm.DB.parent.resolve() or not mid or not crm.DB.exists():
        return False
    with aq._writer() as db:
        if not _exists(db) or not db.execute('SELECT 1 FROM aq_receipt_links WHERE job=? AND mid=?',
                                           (job_id,mid)).fetchone():
            return False
        try:
            item=_item(db,job_id,peer)
        except (ValueError,KeyError,TypeError):
            return False
        if item['state']!='sent' or sales_receipt.status(mid,peer,root)!='failed':
            return False
        aq._event(db,item,'uncertain','平台通知发送失败，请核对 WhatsApp，禁止重复发送。',item['foreign'])
        return True
