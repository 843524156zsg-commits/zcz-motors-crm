"""从本地资料生成只读工作台与中文行动清单。"""
import crm, json, os, re, tempfile
from pathlib import Path
base=crm.ROOT
page=(base/'看板.html').read_text()
import handoff
model=handoff.workspace(crm.without_numbers(crm.full_snapshot()))
def hide_phone(text):
    return re.sub(r'\+(?:992|976|93|966|971|7|92|64)(?:[ ().-]*[0-9]){8,11}(?![0-9])',
                  lambda m:'…'+re.sub('[^0-9]','',m[0])[-4:],text)
bundle=json.dumps(model,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
bundle=hide_phone(bundle)
assert page.count('/*SNAPSHOT*/null')==1

def write(path,data):
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:f.write(data)
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)

out=base/'客户跟进清单.html'
write(out,page.replace('/*SNAPSHOT*/null',bundle))
def safe(x):
    return re.sub(r'([\\\[\]\*|<>])',r'\\\1',hide_phone(str(x))).replace('\n',' ')

mobile='https://crm.example.invalid'
rows=model['rows']
def focus(r):return r['category'] in ('reply','supply','progress')
def sortby(r):return (r['call']!='催拨',r['priority'],r['rank'],r['key'])
lines=['# ZCZ Motors · 客户行动清单','',model['generated'][:16].replace('T',' ')+' 奥克兰时间 · 本机台账快照 · 仅限内部','',
       f'共 {len(rows)} 份档案，{sum(map(focus,rows))} 人有待办。点编号登录手机私有版查看双语资料。通话状态与待办可能重合。','',
       '## 通话安排','']
for r in sorted(rows,key=sortby):
    if r['call'] in ('催拨','等约','已约','未接') and r['category']!='stop':
        lines += [f"- **{r['call']}** · [{r['key']}]({crm.BASE}/#client={r['key']}) · {safe(r['need'])}  {safe(r['next'])}"]
for key,title in [('reply','客户在等我们回答'),('supply','已回复，需补资料或报价'),('progress','可以并行推进'),('phone','需要核对手机')]:
    wanted=[r for r in rows if (r['kind'] in ('正文未同步','核我方发送') if key=='phone' else r['category']==key)]
    lines += ['',f'## {title} · {len(wanted)} 人','','| 客户 | 车型 | 客户在等什么 | 谁来做、下一步 |','|---|---|---|---|']
    for r in sorted(wanted,key=sortby):
        lines.append(f"| [{r['market']} {r['tail']}]({crm.BASE}/#client={r['key']}) | {safe(r['model'])} | {safe(r['need'])} | **{safe(r['owner'])}**　{safe(r['next'])} |")
lines += ['','## 对话归档','']
def translations(row):
    return [m for m in row['dialog'] if m['side'] in ('in','out') and m['zh']
            and re.search('译文|听译|翻译',m['kind'])
            and not re.search('待译|摘要|待补|核查|记录|备注|回执|手记|广告正文',m['kind'])
            and not re.search('草稿|待发|待核发送|未发|发送待核|发送中|发送失败|定时|未确认|撤销|排队|处理中',m['kind']+m.get('state',''))
            and not re.search('^(?:仅留原话|未附译文|尚无译文|暂无译文|原文未加载|只见贴图|消息未加载|正文待补|草稿|拟回复|建议回复|未发出|尚未发送|未发送|仅预览|待发送|发送失败)',m['zh'])
            and (m.get('original') or not re.search(r'^(?:\d+\s*秒语音[，,]?|语音(?:催找|质疑)|两次索要|1949 询价)',m['zh']))]

def dialog_status(row):
    entries=translations(row)
    if not entries:
        return '仅摘要或跟进' if row['dialog'] else '仅索引'
    direct=[m for m in entries if m['kind'] in ('对照译文','语音听译','来信译文')]
    directions={m['side'] for m in direct}
    if not direct:return '仅摘录或预填'
    if 'in' not in directions:return '待补客户原话'
    if 'out' not in directions:return '待核我方回复'
    return '已有双方译文'

stats={r['key']:dialog_status(r) for r in rows}
with_zh=sum(bool(translations(r)) for r in rows)
both=sum(t=='已有双方译文' for t in stats.values())
lines.append(f"共 {with_zh} 份有译文或摘录翻译，其中 {both} 份含双方逐条译文。按归档资料统计，无法据此确定聊天是否齐全。")
todo=['# 客户对话补录清单','',model['generated'][:16].replace('T',' ')+' 奥克兰时间 · 仅供核对原会话，不是发信名单。',
      f'共 {len(rows)} 份，{len(rows)-with_zh} 份暂无译文，另有 {with_zh-both} 份可优先核对缺失方向或摘录。缺少我方原文不代表客户未获回复。',
      '本表仅列已经回复首接的客户。人工、停联、暂停、市场不明及手机占位等按现有规则处理，不凭尾号猜测。']
for status in ('仅摘要或跟进','仅索引','待补客户原话','待核我方回复','仅摘录或预填'):
    group=sorted((r for r in rows if stats[r['key']]==status),key=lambda r:r['latest'],reverse=True)
    todo+=['',f'## {status} · {len(group)} 份','','| 客户 | 车型 | 最近记录 | 核对提示 |','|---|---|---|---|']
    for r in group:
        guard=r['locked'] or r['guard'] or r['kind']
        todo.append(f"| [{r['key']}]({mobile}/#client={r['key']}) | {safe(r['model'])} | {safe(r['latest'].replace('T',' '))} | {safe(guard)} |")
write(base/'对话补录清单.md','\n'.join(todo)+'\n')
with_orig=sum(any(m['original'] for m in r['dialog']) for r in rows)
missing=[r['key'] for r in rows if not r['dialog']]
lines.append(f'{with_orig} 份含原文或摘录，{len(rows)-with_orig-len(missing)} 份仅有译文、摘要或处理记录，{len(missing)} 份未找到可归属的记录。条目中包括跟进和回执，不能等同于原始聊天条数。')
if missing:lines.append('仅有索引的客户为 '+'、'.join(missing)+'。')
lines.insert(2,f'[打开手机只读版]({mobile}/)　·　[在 Mac 上编辑]({crm.BASE}/)')
lines=[line.replace(crm.BASE+'/#client=',mobile+'/#client=') for line in lines]
write(base/'当前客户待办.md' ,'\n'.join(lines)+'\n')
print('快照',out.stat().st_size,'字节',len(rows),'条')
