"""本机历史来往。只读有来源的会话记录，不将备稿或待发消息当成实发。"""
from collections import defaultdict
from pathlib import Path
import re
from datetime import date, datetime

ROOT = Path(__file__).resolve().parent.parent / 'WhatsApp翻译'
RUN = ROOT / '三国值班'
CLOCK = r'(?:[01]\d|2[0-3]):[0-5]\d'
QUOTE = re.compile(r'「([^」\n]+)」|“([^”\n]+)”')
FOREIGN = re.compile('[А-ӿ؀-ۿ]')
IDS = re.compile(r'(?<![\d.,/])(?:\d{6}|\d{4}[A-C]?)(?![\dA-Za-z])')
# Raw four-digit identifiers can refer to different chats, even within one country.
# Legacy month/day-only notes belong to the original baseline.
LEGACY_YEAR = 2026
def read(path):
    return path.read_text(encoding='utf-8-sig').splitlines() if path.is_file() else []

def when(day, clock=''):
    m = re.search(CLOCK, clock)
    if isinstance(day,int):day=date(LEGACY_YEAR,12,day)
    return day.isoformat() + ('T'+m[0] if m else '')

def clean(s):
    s = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', s.replace('**',''))
    s = re.sub(r'https?://[^\s，。；、）>]+', '（链接）', s)
    s = re.sub(r'(?<!\d)\+(992|976|93|971|966|7|92)[ -]?(?:\d[ -]?){4,9}(\d{4})\b',r'+\1 …\2',s)
    return s.strip()

def quoted(text):
    return [(m.start(),m.end(),m.group(1) or m.group(2)) for m in QUOTE.finditer(text)]

def receipt(text):
    # Use the actual receipt, never an anticipated delivery or a negative.
    m = list(re.finditer(r'(?<![没未无待])(?:已送达|已发送|已读|仅已发|单灰勾|单勾|双灰勾|双勾)',text))
    if not m: return ''
    x=m[-1][0]
    if re.search(r'(?:未见|未确认|未显示|没有|尚无|待核).{0,4}$',text[:m[-1].start()]):return ''
    return {'仅已发':'已发送','单灰勾':'已发送','单勾':'已发送','双灰勾':'已送达','双勾':'已送达'}.get(x,x)

class Archive:
    def __init__(self,snapshot):
        self.rows={r['key']:[] for r in snapshot['rows']}
        self.ids=defaultdict(list)
        self.seen=defaultdict(set)
        for k in self.rows:self.ids[k.split('-',1)[-1]].append(k)

        # A bare suffix is never sufficient if any variant shares the tail.
        self.tails=defaultdict(list)
        for suffix,keys in self.ids.items():
            self.tails[suffix[:4]].extend(keys)
        self.candidates=set(self.ids)

    def key(self,t,context='',day=0):
        if t in self.rows:
            return t
        matches=self.tails.get(t,[]) if len(t)==4 else self.ids.get(t,[])
        return matches[0] if len(matches)==1 and t in self.ids else None

    def add(self,k,at,side,zh,source,original='',kind='',state=''):
        if k not in self.rows:return
        zh,original=clean(zh),clean(original)
        if not original and re.match(r'^(?:\d+\s*秒语音|语音催找)',zh):
            side,kind='note','语音摘要'
        if kind=='来信译文' and not original and re.match(r'^(?:\d+\s*秒语音|只见贴图)',zh):
            side,kind='note','附件记录'
        if not zh and not original:return
        if not zh and original:zh='仅留原话，现有材料未附译文。'
        if not kind:kind='对照译文' if original and zh else '原话摘录' if original else '沟通摘要'
        sig=(at,side,re.sub(r'\s+','',original or zh))
        if sig in self.seen[k]:return
        self.seen[k].add(sig)
        self.rows[k].append(dict(at=at,side=side,original=original,zh=zh,source=source,kind=kind,state=state))


    def early(self):
        # Import only incoming translations from explicitly named legacy files.
        for path in sorted(ROOT.glob('*月*日*新消息翻译.md')):
            match=re.fullmatch(r'(\d{1,2})月(\d{1,2})日.*新消息翻译\.md',path.name)
            if not match:continue
            day=date(LEGACY_YEAR,int(match[1]),int(match[2]))
            lines=read(path)
            for n,s in enumerate(lines):
                h=re.match(r'### (\d{4}[A-Z]?)\s+(.+?)\s+(\d+) 月 (\d+) 日 (\d\d:\d\d)',s)
                src=f'{path.name} L{n+1}'
                if h and n+2<len(lines):
                    orig=lines[n+4].strip() if n+4<len(lines) else ''
                    orig=orig[1:].strip() if orig.startswith('>') else ''
                    when_sent=when(date(LEGACY_YEAR,int(h[3]),int(h[4])),h[5])
                    self.add(self.key(h[1]),when_sent,'in',lines[n+2],src,orig,'来信译文')
                elif re.match(r'^\| \d\d:',s):
                    cells=[x.strip() for x in s.strip('|').split('|')]
                    if len(cells)==3:
                        tm,t,zh=cells
                        self.add(self.key(t),when(day,tm),'in',zh,src,kind='来信译文')

    def morning(self,path,day):
        lines=read(path)
        # The paired table gives time and translations. Raw messages are listed
        # in a separate section, sometimes several distinct people per line.
        raw={}
        for n,s in enumerate(lines,1):
            if not s.startswith('- '):continue
            for m in re.finditer(r'(\d{4}[AB]?)(?:\s*和\s*(\d{4}))?\s*(?:发来|回)?((?:「[^」]+」)+)',s):
                for t in m[1],m[2]:
                    if t:raw[t]=(' / '.join(x[2] for x in quoted(m[3])),n)
        for n,s in enumerate(lines,1):
            if not s.startswith('|'):continue
            c=[x.strip() for x in s.strip('|').split('|')]
            if len(c)<3:continue
            if c[0] in ('蒙古','阿富汗','塔吉克斯坦'):
                self.add(self.key(c[1]),when(day),'note',c[2],f'{path.name} L{n}',kind='核查记录')
                continue
            t=c[0].split('（')[0]
            k=self.key(t)
            if not k or not re.fullmatch(CLOCK,c[1]):continue
            orig,num=raw.get(t,('',0))
            src=f'{path.name} L{n}'+(f'、L{num}' if num else '')
            self.add(k,when(day,c[1]),'in',c[2],src,orig,'语音听译' if '语音' in s else '来信译文')
            if len(c)>=4 and c[3]:
                state=receipt(c[3])
                if state and re.match(CLOCK,c[3]) and not re.search('草稿|拟发|未发|待发',c[3]):
                    self.add(k,when(day,c[3]),'out',c[3][5:],src,state=state)
                else:
                    self.add(k,when(day,c[1]),'note',c[3],src,kind='核查记录')

    def handovers(self):
        for path in sorted(RUN.glob('????????-*.md')):
            if not path.name[:8].isdigit():continue
            day=datetime.strptime(path.name[:8],'%Y%m%d').date()
            if '早间已读交接' in path.name:
                self.morning(path,day)
            elif '手动补回' in path.name or '手动回复' in path.name:
                for n,s in enumerate(read(path),1):
                    if re.search('草稿|拟发|未发|待发',s):continue
                    cells=[c.strip() for c in s.strip('|').split('|')]
                    if len(cells)==6 and re.fullmatch(CLOCK,cells[0]) and cells[1]:
                        tm,who,_,zh,state,_=cells
                        if receipt(state):
                            self.add(self.key(who.split()[-1]),when(day,tm),'out',zh,f'{path.name} L{n}',state=receipt(state))

    def invitations(self):
        for path in sorted(RUN.glob('*邀约跟进.md')):
            for n,s in enumerate(read(path),1):
                cells=[c.strip() for c in s.strip('|').split('|')]
                if len(cells)!=4:continue
                t,model,action,status=cells
                nz=re.search(r'奥克兰 (?:(\d{4})/)?(\d{1,2})/(\d{1,2}) ('+CLOCK+')',action)
                if not nz or re.search('未邀|拟发|待发|未发',action):continue
                day=date(int(nz[1] or LEGACY_YEAR),int(nz[2]),int(nz[3]))
                state=receipt(action+' '+status)
                self.add(self.key(t),when(day,nz[4]),'out' if state else 'note',action,f'{path.name} L{n}',
                         kind='邀约记录',state=state)

    def progress(self):
        path=ROOT/'进度.md'
        day=None
        started=False
        for n,line in enumerate(read(path),1):
            if '## 历史核对记录' in line:started=True
            if not started:continue
            src=f'{path.name} L{n}'
            s=clean(line.lstrip('- '))
            m=re.match(r'^(?:#+\s*)?(?:(\d{4})[- 年]+)?(\d{1,2})[ /月-]+(\d{1,2})(?:日|\b|\s)',s)
            if m and (line.startswith('#') or m[1] or 'NZDT' in s[:30]):
                try:day=date(int(m[1] or LEGACY_YEAR),int(m[2]),int(m[3]))
                except ValueError:day=None
            if not day or s.startswith(('#','>')):continue
            if s.startswith('|'):
                cells=[x.strip() for x in s.strip('|').split('|')]
                if len(cells)==3 and re.fullmatch(CLOCK,cells[1]):
                    self.add(self.key(cells[0]),when(day,cells[1]),'in',cells[2],src,kind='来信译文')
                continue
            self.progress_line(s,day,src,n,line.startswith('- '))

    def progress_line(self,s,day,src,n,bullet):
        # Hide quotes and model years when finding customer boundaries. Only
        # consider IDs actually in the CRM, preserving leading zeros and A/B.
        shield=QUOTE.sub(lambda x:' '*len(x[0]),s)
        hits=[m for m in IDS.finditer(shield) if m[0] in self.candidates
              and not re.match(r'\s*(?:年款|公里|千米|美元|公斤|毫[米升]|km\b|USD|KG|kg|万蒙图|年生产|索莫尼)',s[m.end():])]
        if not hits:return
        # Consolidate only adjacent references to the same conversation.
        groups=[]
        for h in hits:
            if not groups or h[0]!=groups[-1][0]:groups.append(h)
        for i,h in enumerate(groups):
            end=groups[i+1].start() if i+1<len(groups) else len(s)
            prefix=s[:h.start()]
            token=h[0]
            piece=s[h.end():end]
            if i:
                left=s[groups[i-1].end():h.start()]
                if not re.search('[。，；]',left) and not re.search('^\s*(?:于 )?'+CLOCK,left):continue
                prefix=re.split('[。，；]',left)[-1]
            # Don't take a trailing reference to another chat as a new message.
            if re.search(r'(?:同尾|另有|不同于|区别于|使用|混同|未用|非|勿用|对比|不混|另核|未联系|原|勿与|专属|挪用)[… ]*$',prefix):continue
            if re.match('^(?:A|B)?(?:专属|的素材|专用|的旧片|一并|与|、|和|及另一|均已)',piece.strip()):continue
            if i+1<len(groups):
                cut=max(piece.rfind('。'),piece.rfind('；'),piece.rfind('，'))
                if cut>=0 and not quoted(piece[cut+1:]) and re.search(r'^(?:\s*|[^「」“”]{1,20})$',piece[cut+1:]):
                    piece=piece[:cut+1]
            code=self.key(token,prefix[-8:]+' '+piece,day)
            if not code:continue
            body=piece.strip('，、 。…　')
            if len(body)<2:continue
            thisday=day
            pre_tm=re.fullmatch(r'\s*('+CLOCK+r')(?::\d\d)?(?:–(?:\d\d:)?\d\d)?\s*(?:尾号|先回复|向)?\s*…?\s*',prefix)
            # A single bare quote may be a customer, an outgoing message or
            # text quoted for reference. Use named original messages first.
            if re.search('草稿|拟议|拟发|仅预设|尚未发送|预设待发|不会发送|仅供|先报后批|无新来信|无新增|无需联系|暂不发送|未经授权|只在内部|单纯核对',body):continue
            quotes=[(a,b,o) for a,b,o in quoted(body) if FOREIGN.search(o) or
                    re.fullmatch(r'[\s\da-zA-Z!?.,\x27…+×/–_:()-]+',o)]
            if quotes:
                self.extract_quotes(code,body,quotes,thisday,src,n,pre_tm)
            if not bullet and not quotes and not (re.match(CLOCK,body) and not prefix.strip()):continue
            if len(groups)>1 and not quotes and not re.match(CLOCK,body):continue
            # Keep chronological summaries if they contain evidence not
            # covered by a translated excerpt. Checks by themselves aren't sends.
            if quotes and not re.search('发出|已发|已送达|已读|单勾|询问|已报|已回|答复|已问|已用|说明|另发|发送|已答',body):continue
            if not quotes and not re.search('询|问|回复|答|已发|已读|送达|单勾|实发|复联|表示|称|确认|发来|收到|客运|照片|语音|会话|沟通|交车|催|转向|同意|补充|提供|报价|未接|明确|来电|客户|来信|价格|说明|客座|看车|要求|提到',body):continue
            if '「' in body and not quotes and body.count('「')!=body.count('」'):continue
            # Do not copy an excerpt containing any other customer ID.
            if any(x[0] in self.candidates and x[0]!=token for x in IDS.finditer(QUOTE.sub('',body))):continue
            tm=re.match(r'^(?:于\s*|12/\d\d\s*)?('+CLOCK+r')',body)
            clock=pre_tm[1] if pre_tm else tm[1] if tm else ''
            state=''
            side='note'
            if pre_tm and re.match(r'^(?:[^。]{0,28} )?(已送达|已读|已发送)。',body) and not re.search('复核|未对外发送|等时段|已人工处理|核对原话|待核发送',body):
                side='out';state=receipt(body.split('。')[0])
            elif pre_tm and re.search('客户已答|待决定。|待核。',body) and '已报' not in body:side='in'
            elif not quotes and clock and not re.search(r'未发|复核|仅核|先核|客户|旧价已读|预设|上一轮|已答。|新询|待决定|预约|未确认发送|无需|待处理|已报\s*Frank|先查|原文|未回复|上次|先前|之前|手动核|转为|已译报',body):
                if re.search(r'(?:主动|满24小时|俄语|塔语|蒙语|达里语|普什图语|已用|复联|已发|已说明|问|询).*(?:已送达|已读|已发送|单勾)',body):
                    side='out';state=receipt(body)
            if quotes:
                # The raw quote is already attached to its own record. Strip
                # quoted text from the context card and keep independent actions.
                rest=body[quotes[-1][1]:].strip()
                if not re.search('已发|已送达|单勾|已回|答复|已问|已用|发送|已答|已说明|已报 |已读。',rest):continue
                if len(rest)<22:continue
                body=rest
                m=re.search(r'('+CLOCK+r')\s*(?:俄语|蒙语|塔语|达里语|普什图语|已用|询|问|发|我方|已回|已答|已发|已报|说明|回复|用)',body)
                if m:
                    body=body[m.start():];clock=m[1]
                    if not re.search('待处理|只预设|未确认发|我方已读回执|未发出|已报\s*Frank',body) and receipt(body):
                        side='out';state=receipt(body)
                    else:side='note'
                else:
                    side='note';clock=''
                if re.match(r'^(已送达|已读|已发送|未读|未回复|无新增)',body):continue
            if side=='in' and '已发' in body:side='note'
            if side=='out' and (not state or re.search('未重复联系|未重复发送|等待Frank|仅复核|核.*问题已读，未|仍为单勾|核昨晚|发的两档|再次核对|回执待核|上次消息',body)):
                side='note';state=''
            if side=='out' and len(re.findall(CLOCK,body))>1 and not quotes:
                side='note';state=''
            if len(body)<5 or body.endswith(('仅','核','与','同尾','并','未联系','及','另有','已报','区分','联系','对比','重复','待')):continue
            body=body.strip('。，、 ')
            self.add(code,when(thisday,clock),side,body,src,state=state)

    def extract_quotes(self,k,text,quotes,day,src,n,pre_tm):
        # Keep adjacent fragments of one utterance together but never combine
        # an outgoing reply with the customer's question.
        groups=[]
        for a,b,q in quotes:
            if groups and not text[groups[-1][1]:a].strip(' 、，/'):
                groups[-1][1]=b
                groups[-1][2]+=' / '+q
            else:groups.append([a,b,q])
        for i,(a,b,original) in enumerate(groups):
            before=text[groups[i-1][1] if i else 0:a]
            after=text[b:groups[i+1][0] if i+1<len(groups) else None]
            if before.rstrip().endswith(('接上轮','再核对','引用旧文字','不能说','建议发','预填写成')):continue
            if re.search('建议真人|拟发|草稿|预设',before):continue
            side='in'
            words=re.sub(r'[。，：、 \n]+$','',before)
            if re.search(r'主动跟进|首次复联|已回|只发送|已发俄语|我方人工接话|我方.{0,10}问题|蒙语发|我方回复|按稿回复',words[-20:]):
                side='out'
            if '引用我方' in words:side='in'
            clocks=re.findall(CLOCK,before)
            clock=clocks[-1] if clocks else pre_tm[1] if pre_tm and not i else ''
            if re.search(r'杜尚别|喀布尔|乌兰巴托|北京',before):
                local=re.search(r'(?:奥克兰\s*('+CLOCK+r')|('+CLOCK+r')\s*(?:奥克兰|NZ))',before)
                if local:clock=local[1] or local[2]
                elif len(clocks)>1:clock=''
            if '接上轮' in before or '引用我方' in before and '奥克兰' not in before:clock=''
            state=receipt(after) if side=='out' else ''
            if side=='out' and not state and not re.search('实发|已发|已回|已答',words):
                side='note'
            translation=re.match(r'^[，。 、]*(?:中译|译文|中文|意为)[：: ]+([^。；\n]+)',after)
            zh=translation[1] if translation else ''
            zh=zh.strip(' ，）“”')
            if '语音' in before[-24:] or '听辨' in before[-20:]:kind='语音听译'
            else:kind='原文与摘要' if zh else '原话摘录'
            if re.search('预填|广告旧文|广告模板',before[-12:]):kind='预填问句'
            self.add(k,when(day,clock),side,zh,src,original,kind,state)

def collect(snapshot):
    """Return local evidence by exact CRM key, oldest first. Missing data stays missing."""
    archive=Archive(snapshot)
    archive.early()
    archive.handovers()
    archive.invitations()
    archive.progress()
    for rows in archive.rows.values():
        rows.sort(key=lambda e:e['at'])
    return archive.rows
