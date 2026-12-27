"""Only manage the temporary endpoint created in this process after a local opt-in.
https://docs.ycloud.com/api-reference/webhook-endpoints/create-a-webhook-endpoint
https://docs.ycloud.com/api-reference/webhook-endpoints/update-a-webhook-endpoint
"""
import json
import re
import ycloud_in as yc
from pilot_channel import PilotError

EVENTS=(yc.INBOUND,yc.UPDATE,yc.ECHO)
PATH='/v2/webhookEndpoints'
NEED_CHECK='临时通知状态待核，请到 YCloud 的 Webhooks 检查本次 ZCZ 测试地址，若仍启用请停用。'

class Subscription:
    def __init__(self,client,url):
        if not re.fullmatch(r'https://[a-z0-9-]+\.trycloudflare\.com/hooks/ycloud/[0-9a-f]{36}',url):
            raise PilotError('本机接收地址无效')
        self.client=client
        self.url=url
        self.path=''
        self.label='ZCZ pilot 5701 '+url[-8:]
        self.status='off'
    def matches(self,obj,status=None):
        events=obj.get('enabledEvents')
        return (obj.get('url')==self.url and obj.get('description')==self.label and
                self.path==PATH+'/'+str(obj.get('id')) and isinstance(events,list)
                and len(events)==3 and all(x in events for x in EVENTS)
                and (not status or obj.get('status')==status))
    def enable(self):
        if self.status!='off' or self.path or self.client._secret or not self.client.state()['verified']:
            raise PilotError('请核对当前测试账号和通知设置，不要重复开启')
        self.status='checking'
        obj=dict(url=self.url,description=self.label,enabledEvents=EVENTS,status='disabled')
        try:
            data=self.client._request('POST',PATH,json.dumps(obj).encode())
            eid=data.get('id')
            if not isinstance(eid,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{6,100}',eid):
                raise PilotError(NEED_CHECK)
            self.path=PATH+'/'+eid
            if not self.matches(data,'disabled'):raise PilotError(NEED_CHECK)
            secret=data.get('secret')
            if (not isinstance(secret,str) or not re.fullmatch('[!-~]{12,512}',secret)
                    or secret==self.client._key):
                raise PilotError(NEED_CHECK)
            self.client._secret=secret.encode()
            active=self.client._request('PATCH',self.path,b'{"status":"active"}')
            if not self.matches(active,'active') or not self.matches(self.client._request('GET',self.path),'active'):
                raise PilotError(NEED_CHECK)
            self.status='active'
        except Exception:
            self.status='unknown'
            if self.path:
                try:self.stop()
                except Exception:pass
            raise PilotError(NEED_CHECK) from None
    def stop(self):
        if self.status in ('off','disabled'):return
        self.status='unknown'
        try:
            if not self.path:raise PilotError(NEED_CHECK)
            old=self.client._request('GET',self.path)
            if not self.matches(old):raise PilotError(NEED_CHECK)
            if old.get('status')!='disabled':
                response=self.client._request('PATCH',self.path,b'{"status":"disabled"}')
                if not self.matches(response,'disabled'):raise PilotError(NEED_CHECK)
                if not self.matches(self.client._request('GET',self.path),'disabled'):
                    raise PilotError(NEED_CHECK)
            self.status='disabled'
        except Exception:raise PilotError(NEED_CHECK) from None
        finally:self.client._secret=b''
