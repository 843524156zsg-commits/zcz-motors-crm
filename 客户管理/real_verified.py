"""正式手机代回的只读证据核对。无默认凭据、网络、发送、认领或补录。

VerifiedInfo(...) 供 direct_worker.Worker 的 verified_info 参数使用。所有回调必须
来自可信后台，不接收浏览器填写的身份、核验标记或旧缓存。缺证时保留人工处理。

mobile_actions.verified_operator(item) -> 站点实名，须与当前手机回执及单次批准摘要一致
conversation(job, peer) -> job, own, peer, waba_id, phone_number_id, session, latestId,
  lastInboundId, language, languageSourceId, firstAdModel, firstAdSource, caughtUp,
  protected, boundariesVerified, checkedAt。消息 ID 均为原始 wamid 的 SHA256。
free_window(job, peer, session, lastInboundId) -> job, peer, session, lastInboundId,
  free, expiresAt, checkedAt。不能仅凭 24 小时内来信推断免费。
media_review(job, peer, session) -> 该交办的已审核副本列表，另由 Worker 逐项核实。
时间均为 UTC Unix 秒。roster() 返回最新授权的实名集合。
"""
from contextlib import closing
from hashlib import sha256
import json
import re
import sqlite3
import time
import uuid

if __package__:
    from . import whatsapp_events as wa
else:
    import whatsapp_events as wa


_OWN = '+642100006501'
_LANG = {'英语':'en','蒙古语':'mn','俄语':'ru','塔吉克语':'tg','达里语':'fa','普什图语':'ps'}
_ROLES = ('Frank','Henry','Derek')
_ERROR = '本次交办缺少一致、有效的原会话或授权依据，请转人工核对。'


def _need(value):
    if not value:
        raise ValueError(_ERROR)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _readonly(path):
    _need(path.is_file() and not path.is_symlink() and path.stat().st_nlink==1)
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)


def _context(aq,item):
    """从只读 SQL 和手机相同的只读快照验证任务，不能调用会持久化档案的 full_snapshot。"""
    import handoff
    import mobile_actions
    job,key=item['id'],item['key']
    _need(item['mode']=='reply' and item['state'] in ('queued','claimed'))
    with closing(aq.crm.readonly()) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        _need(aq._read(db,job)==item)
        loaded=db.execute('SELECT client,mode,payload FROM aq_jobs WHERE id=?',(job,)).fetchone()
        _need(loaded[0]==key and loaded[1]=='reply')
        saved=json.loads(loaded[2])
        rows=aq.crm.snapshot(con=db,receipt_keys=(key,))['rows']
        [bound]=[r for r in rows if r['key']==key]
        peer=bound['phone']
        _need(wa._links(rows)[0].get(peer)==key and peer!=_OWN and aq.crm.normalize_phone(key,peer)==peer)
        [row]=mobile_actions._rows({'rows':[dict(r) for r in rows]},only=key)
        _need(row['key']==key and row['phone']==peer and row['waLinked'] is True
              and not row.get('lookupOnly') and (handoff.qualified_at(row) or row.get('directOnly') is True))
        aq._verify(row,item,rows,saved=saved)
        _need(aq._binding(row,job)==saved['_binding'] and aq._dialog_revision(row)==saved['_dialog'])
        _need(item['firstAdVerified'] is True and row['firstAdVerified'] is True and
              all(item[k] and item[k]==row[k]==saved[k] for k in ('firstAdModel','firstAdSource')))
        operator=mobile_actions.verified_operator(item)
        with closing(_readonly(aq.crm.DB.with_name('手机操作回执.sqlite3'))) as tickets:
            [(uid,digest,person,proof)]=tickets.execute(
                'SELECT uid,digest,operator,approval_digest FROM receipts WHERE job=?',(job,)).fetchall()
        _need(str(uuid.UUID(uid))==uid and uuid.UUID(uid).int and
              db.execute('SELECT 1 FROM aq_nonces WHERE nonce=? AND job=?',(uid,job)).fetchone())
        fields=[item.get(k) for k in ('id','key','mode','revision','ver','text','mediaIds','reviewOnce')]
        approval=['zcz-mobile-reply-v1',uid,operator,digest,fields]
        _need(person==operator and operator in _ROLES and re.fullmatch('[0-9a-f]{64}',digest)
              and _digest(json.dumps(approval,ensure_ascii=False,sort_keys=True,separators=(',',':')))==proof)
    return row,operator


def _signed_dialog(root,scope,row,now):
    """读取真实接收事务留下的原始秒数。没有消息正文的回执不能构成可用窗口。"""
    peer=row['phone']
    db=wa._database(root,create=False)
    _need(db is not None)
    with closing(db):
        db.execute('BEGIN')
        _need(db.execute('SELECT scope FROM account WHERE singleton=1').fetchone()==(scope,))
        latest=db.execute('SELECT mid,stamp,side,original,kind FROM messages WHERE peer=? '
                          'ORDER BY stamp DESC LIMIT 2',(peer,)).fetchall()
        incoming=db.execute("SELECT mid,stamp,side,original,kind FROM messages WHERE peer=? AND side='in' "
                            "ORDER BY stamp DESC LIMIT 2",(peer,)).fetchall()
        for pair in (latest,incoming):
            _need(pair and (len(pair)==1 or pair[0][1]!=pair[1][1]))
            mid,stamp,side,text,kind=pair[0]
            _need(re.fullmatch('[0-9a-f]{64}',mid) and 0<=now-stamp<86400 and side in ('in','out')
                  and text.strip() and '占位' not in kind)
            at=wa._at(stamp)
            matches=[m for m in row['dialog'] if m['side']==side and m['at']==at
                     and m['original'].strip()==text.strip()]
            _need(len(matches)==1)
            if side=='out':
                _need(matches[0]['state'] in ('已发送','已送达','已读'))
        last=latest[0]
        first=incoming[0]
        _need(wa._at(first[1])==row['lastIn'] and wa._at(last[1])==row['latest']
              and row['lastSide']==last[2])
        _need(not db.execute('SELECT 1 FROM receipts r WHERE r.peer=? AND r.stamp>=? AND NOT EXISTS '
                             "(SELECT 1 FROM messages m WHERE m.peer=r.peer AND m.mid=r.mid AND m.side='out')",
                             (peer,first[1])).fetchone())
    return last[0],first[0],first[1]


class VerifiedInfo:
    def __init__(self,*,waba_id,phone_number_id,roster,conversation,free_window,
                 media_review=None,clock=time.time):
        _need(all(type(s) is str and re.fullmatch('[0-9]{1,32}',s) for s in (waba_id,phone_number_id)))
        self.waba,self.line=waba_id,phone_number_id
        self.scope=_digest(waba_id+'/'+phone_number_id)
        self.roster=roster
        self.conversation,self.free_window=conversation,free_window
        self.media_review,self.clock=media_review,clock

    def _verify(self,item):
        import assistant_queue as aq
        job=item['id']
        identity_at=self.clock()
        row,operator=_context(aq,item)
        peer=row['phone']
        roster=self.roster()
        _need(isinstance(roster,(set,frozenset,list,tuple)) and len(roster)==len(set(roster))
              and operator in roster and set(roster).issubset(_ROLES))
        latest,inbound,stamp=_signed_dialog(aq.crm.DB.parent,self.scope,row,self.clock())
        live=self.conversation(job,peer)
        _need((live['job'],live['own'],live['peer'],live['waba_id'],live['phone_number_id'])==
              (job,_OWN,peer,self.waba,self.line))
        _need(live['latestId']==latest and live['lastInboundId']==inbound==live['languageSourceId']
              and live['caughtUp'] is True and live['protected'] is False and live['boundariesVerified'] is True)
        _need(all(live[k]==row[k] for k in ('firstAdModel','firstAdSource')))
        lang,session=live['language'],live['session']
        _need(type(session) is str and session.strip() and lang in _LANG.values())
        recorded=row.get('language','')
        if recorded in _LANG or recorded in _LANG.values():
            _need(_LANG.get(recorded,recorded)==lang)
        assets=[]
        if item.get('mediaIds'):
            assets=self.media_review(job,peer,session)
            _need(type(assets) is list and len(assets)==len(item['mediaIds']))
        billing=self.free_window(job,peer,session,inbound)
        _need((billing['job'],billing['peer'],billing['session'],billing['lastInboundId'])==
              (job,peer,session,inbound) and billing['free'] is True)
        now=self.clock()
        times=(identity_at,live['checkedAt'],billing['checkedAt'])
        _need(all(type(t) in (float,int) and 0<=now-t<=15 for t in times))
        _need(type(billing['expiresAt']) in (int,float) and now<billing['expiresAt']<=stamp+86400)
        _need(stamp<=min(live['checkedAt'],billing['checkedAt']))
        # Return the oldest independent check, not the local time this function finished.
        return dict(job=job,key=row['key'],revision=item['revision'],peer=peer,own=live['own'],
                    checkedAt=min(times),lastInboundAt=stamp,session=session,latestId=latest,
                    identityVerified=(operator in _ROLES),operator=operator,language=lang,
                    firstAdModel=row['firstAdModel'],firstAdVerified=row['firstAdVerified'],
                    conversationVerified=live['caughtUp'],protected=live['protected'],
                    boundariesVerified=live['boundariesVerified'],authorized=(operator in _ROLES),
                    free=billing['free'],media=assets)

    def __call__(self,item):
        try:
            return self._verify(item)
        except Exception:
            raise ValueError(_ERROR) from None
