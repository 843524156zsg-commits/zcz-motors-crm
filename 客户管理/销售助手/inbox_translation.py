"""Asynchronous local glosses for demo text only. This worker never touches an outbox."""
import local_extra
import local_translate
import rules
from desk import one, record

def translate_one(app, stop):
    # Wait for the first routing pass. Do no model work under a database lock.
    with app.db() as c:
        row=one(c,"""SELECT m.id,m.cid,m.original,m.at,c.lang,a.done FROM messages m
            JOIN conversations c ON c.id=m.cid JOIN analysis a ON a.mid=m.id
            WHERE m.source IN ('live','phone') AND m.batch='' AND c.batch='' AND m.kind='text'
            AND c.lang IN ('en','es','ru','fa','ps','mn','tg')
            AND c.channel='WhatsApp' AND m.zh='' AND m.status='待人工核实' AND a.state='failed'
            AND NOT EXISTS(SELECT 1 FROM work WHERE cid=m.cid)
            ORDER BY m.at DESC, m.rowid LIMIT 1""")
    if not row or stop.is_set():return False
    lang=row['lang']
    raw=row['original']
    engine=local_extra if lang in ('mn','tg','fa','ps') and local_extra.enabled() else local_translate
    result=''
    try:
        if not rules.guard(raw,raw):
            candidate=engine.to_chinese(raw,lang)
            if candidate.get('status')=='ready' and not rules.guard(raw,candidate['text']):
                result=candidate['text']
    except (KeyError,ValueError,OSError):pass
    if stop.is_set():return False
    with app.db(True) as c:
        if stop.is_set():return False
        # Do not overwrite a retry, a language change, or any subsequent human edit.
        hit=c.execute("""UPDATE analysis SET state=? WHERE mid=? AND state='failed' AND done=?
               AND EXISTS(SELECT 1 FROM messages m JOIN conversations c ON c.id=m.cid
               WHERE m.id=analysis.mid AND c.id=? AND m.original=? AND m.zh='' AND c.lang=?
               AND c.batch='' AND m.batch='' AND m.status='待人工核实')""",
               ('done' if result else 'review',row['id'],row['done'],row['cid'],raw,lang)).rowcount
        if not hit:return False
        if result:
            c.execute("UPDATE messages SET zh=?,status='本机试译 · 待核对' WHERE id=?",(result,row['id']))
            c.execute("UPDATE tasks SET summary=? WHERE origin=? AND summary='待人工核对' AND cid=?",
                      (result,row['id'],row['cid']))
            c.execute("UPDATE usage SET provider='本机离线试译' WHERE mid=?",(row['id'],))
        record(c,app.clock(),'系统','本机试译待核对' if result else '未取得可靠译文',row['cid'])
    app.notify()
    return True

def run(app,stop):
    while not stop.is_set():
        try:
            if not translate_one(app,stop):stop.wait(.8)
        except Exception:
            # Do not affect reception or record sensitive source text on failure.
            stop.wait(3)
