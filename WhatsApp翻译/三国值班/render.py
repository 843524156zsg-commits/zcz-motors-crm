#!/usr/bin/python3
"""Build an internal Chinese sales report. Usage: render.py source.json report.pdf"""
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import pypdf
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

W,H=A4
LEFT,RIGHT=40,W-40
WIDTH=RIGHT-LEFT
LIMIT=H-62
BODY='Chinese'
BOLD='Emphasis'
NUM='Display'
font_root=Path(os.environ.get('CRM_FONT_DIR','/System/Library/Fonts'))
for name,src,idx in [(BODY,'STHeiti Light.ttc',1),(BOLD,'STHeiti Medium.ttc',1),(NUM,'Avenir Next.ttc',2)]:
    font_path=Path(os.environ.get('CRM_FONT_'+name.upper(),font_root/src))
    pdfmetrics.registerFont(TTFont(name,str(font_path),subfontIndex=idx if font_path.suffix.lower()=='.ttc' else 0))
INK='#122F42'
BODYCOLOR='#213C4B'
TEAL='#007462'
FAINT='#58707E'
LIGHT='#D5E2E5'
def clean(s):
    s=str(s).strip().replace('\t',' ').replace('\r','')
    # Keep the exact symbol in the chat log, but describe it in the printed report.
    s=re.sub('🌴\ufe0f?', '（棕榈树）', s)
    s=re.sub(r'\+\d(?:[ .()\-]*\d){7,14}|(?<!\d)\d{9,15}(?!\d)',lambda m: '尾号'+re.sub(r'\D','',m[0])[-4:],s)
    return re.sub(r'[\u200b-\u200f\u202a-\u202e\u2066-\u2069]','',s)
def width(s,font,size):
    return pdfmetrics.stringWidth(s,font,size)
def fitted(s,font,preferred,room,small=8):
    size=min(preferred,(room-.1)/max(.001,width(s,font,1)))
    if size<small or '\n' in s: raise ValueError('请缩短标题、时段或指标')
    return size
def wrap(s,font,size,maxwidth):
    result=[]
    for para in s.split('\n'):
        rest=para.strip()
        while rest:
            lo,hi=0,len(rest)
            while lo<hi:
                mid=(lo+hi+1)//2
                if width(rest[:mid],font,size)<=maxwidth: lo=mid
                else: hi=mid-1
            cut=lo or 1
            if cut<len(rest):
                if rest[cut] in '，。；、？！：）”》」】.,)%':
                    cut=max(1,cut-1)
                if rest[cut-1] in '（“《「【(': cut=max(1,cut-1)
                part=re.search('[0-9A-Za-zА-Яа-яЁёҮүӨө][0-9A-Za-zА-Яа-яЁёҮүӨө,./:%+-]*$',rest[:cut])
                if part and part.start()>cut*.55 and re.match('[0-9A-Za-zА-Яа-яЁёҮүӨө,./:%+-]',rest[cut]):
                    cut=part.start()
            result.append(rest[:cut].rstrip())
            rest=rest[cut:].lstrip()
    return result or ['']
def add(cmd,*args):
    pages[-1].append((cmd,args))
def line(x,y,x2,y2,color=LIGHT,thickness=.6):add('line',x,y,x2,y2,color,thickness)
def box(x,y,w,h,color):add('box',x,y,w,h,color)
def txt(x,y,s,font=BODY,size=10.5,color=BODYCOLOR,right=False):
    if right:x-=width(s,font,size)
    if x<0 or x+width(s,font,size)>W+.01 or y<0 or y>H: raise ValueError('内容超出页面')
    add('text',x,y,s,font,size,color)
def page():
    pages.append([])
    add('mark',LEFT,29)
    txt(LEFT+30,40,'ZCZ MOTORS',NUM,12.8,INK)
    line(LEFT+121,29,LEFT+121,42,LIGHT,1)
    txt(LEFT+132,39.5,'汽车出口业务',BOLD,9.5,TEAL)
    txt(RIGHT,40,period,NUM if period.isascii() else BOLD,fitted(period,NUM if period.isascii() else BOLD,10.8,WIDTH-210),INK,True)
    line(LEFT,55,RIGHT,55,TEAL,1.35)
    if len(pages)==1:
        txt(LEFT,90,title,BOLD,fitted(title,BOLD,23,WIDTH,15),INK)
        y=110
        for s in wrap(subtitle,BODY,10,WIDTH):
            txt(LEFT,y,s,BODY,10,FAINT)
            y+=15
        summarylines=wrap(summary,BOLD,11.3,WIDTH-31)
        h=18+len(summarylines)*17
        box(LEFT,y,WIDTH,h,'#EDF6F4')
        box(LEFT,y,3,h,TEAL)
        for i,s in enumerate(summarylines):txt(LEFT+15,y+21+17*i,s,BOLD,11.3,INK)
        y+=h+12
        if y>LIMIT-135:raise ValueError('请精简摘要，将详细事项移到明细')
        box(LEFT,y,WIDTH,65,INK)
        for i,(key,value) in enumerate(metrics):
            x=LEFT+WIDTH*i/4
            if i: line(x,y+13,x,y+52,'#365568',.75)
            txt(x+14,y+20,key,BOLD,fitted(key,BOLD,9.5,WIDTH/4-24),'#AEDDD7')
            font=NUM if value.isascii() else BOLD
            txt(x+14,y+49,value,font,fitted(value,font,21,WIDTH/4-24),'#FFFFFF')
        return y+65
    txt(LEFT,81,title,BOLD,fitted(title,BOLD,15,WIDTH-65,10),INK)
    txt(RIGHT,80,'续页',BODY,10,FAINT,True)
    return 89
def heading(n,s,y,continued):
    name=s+('（续）' if continued else '')
    txt(LEFT,y+27,'%02d'%n,NUM,12.5,TEAL)
    txt(LEFT+26,y+27,name,BOLD,fitted(name,BOLD,13.6,WIDTH-28),INK)
    line(LEFT,y+37,RIGHT,y+37,'#93AFB6',.85)
    return y+37
def footer(i,total):
    line(LEFT,H-44,RIGHT,H-44,'#B5C8CF')
    txt(LEFT,H-26,'ZCZ MOTORS',NUM,8.5,TEAL)
    txt(LEFT+70,H-26,'内部使用   /   客户信息仅限授权人员查阅',BODY,8.5,FAINT)
    txt(RIGHT,H-26,f'{i:02d}  /  {total:02d}',NUM,9.5,INK,True)
def section(idx,section,y):
    head=clean(section['heading'])
    if section.get('newPage') and idx>1:y=page()
    rows=section['rows']
    if not head or not rows:raise ValueError('请提供小标题及明细')
    for row,(key,body) in enumerate(rows):
        key,body=clean(key),clean(body)
        left=wrap(key,BOLD,10.3,100)
        font=BODY
        if re.search('[А-Яа-яЁёҮүӨө]',body):
            font='Cyrillic'
            if font not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(font,str(os.environ.get('CRM_FONT_CYRILLIC',font_root/'Supplemental/Arial Unicode.ttf'))))
        right=wrap(body,font,10.5,WIDTH-115)
        length=max(len(left),len(right))
        if y+min(length*16+14,310)+(37 if row==0 else 0)>LIMIT:
            y=page()
            y=heading(idx,head,y,row!=0)
        elif row==0:
            y=heading(idx,head,y,False)
        start=0
        while start<length:
            fits=int((LIMIT-y-14)//16)
            if fits<1:raise ValueError('请精简概述')
            count=min(length-start,fits)
            if start+count==length-1 and count>2:count-=1
            for j in range(count):
                k=start+j
                if k<len(left):txt(LEFT+1,y+18+16*j,left[k],BOLD,10.3,TEAL)
                elif start and j==0:txt(LEFT+1,y+18,'接上页',BODY,9.3,FAINT)
                if k<len(right):txt(LEFT+115,y+18+16*j,right[k],font)
            y+=count*16+14
            line(LEFT,y,RIGHT,y)
            start+=count
            if start<length:y=heading(idx,head,page(),True)
    return y
def draw(path):
    c=Canvas(str(path),pagesize=A4,pageCompression=1,invariant=1)
    c.setTitle(title+' | '+period)
    c.setAuthor('ZCZ Motors')
    for i,ops in enumerate(pages,1):
        for cmd,args in ops:
            if cmd=='box':
                x,y,w,h,color=args
                c.setFillColor(HexColor(color))
                c.rect(x,H-y-h,w,h,stroke=0,fill=1)
            elif cmd=='line':
                x,y,x2,y2,color,w=args
                c.setStrokeColor(HexColor(color));c.setLineWidth(w)
                c.line(x,H-y,x2,H-y2)
            elif cmd=='mark':
                x,y=args
                for j,paint in enumerate([TEAL,'#00A58A',INK]):
                    a=x+j*7
                    p=c.beginPath()
                    p.moveTo(a,H-y-12);p.lineTo(a+4,H-y);p.lineTo(a+9,H-y);p.lineTo(a+5,H-y-12);p.close()
                    c.setFillColor(HexColor(paint));c.drawPath(p,stroke=0,fill=1)
            elif cmd=='text':
                x,y,s,f,size,col=args
                missing={char for char in s if ord(char) not in pdfmetrics.getFont(f).face.charWidths}
                if missing:raise ValueError(f'请将不支持的字符改成中文或普通标点 {missing!r}')
                c.setFillColor(HexColor(col));c.setFont(f,size);c.drawString(x,H-y,s)
        c.showPage()
    c.save()
    read=pypdf.PdfReader(str(path))
    if len(read.pages)!=len(pages):raise ValueError('页数异常')
    for pg in read.pages:
        check=pg.extract_text()
        if not all(s in check for s in (title,'内部使用')):raise ValueError('PDF 正文自检未通过')
if __name__=='__main__':
    if len(sys.argv)!=3:sys.exit('请提供输入 JSON 和输出 PDF 路径')
    source,path=map(Path,sys.argv[1:])
    if path.suffix.lower()!='.pdf' or path.resolve()==source.resolve():sys.exit('请指定独立 PDF 输出路径')
    data=json.loads(source.read_text(encoding='utf-8-sig'))
    title,period,subtitle,summary=[clean(data[key]) for key in ('title','period','subtitle','summary')]
    metrics=[(clean(k),clean(v)) for k,v in data['metrics']]
    if len(metrics)!=4:raise ValueError('需恰好四项数据')
    pages=[]
    y=page()
    for j,s in enumerate(data['sections'],1):y=section(j,s,y)
    for i,page_ops in enumerate(pages):
        foot_ops=[]
        pages.append(foot_ops)
        footer(i+1,len(pages)-1)
        pages.pop()
        page_ops.extend(foot_ops)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        result=Path(tmp)/'report.pdf'
        draw(result)
        result.chmod(0o600)
        os.replace(result,path)
    print(f'{path}  共 {len(pages)} 页')
