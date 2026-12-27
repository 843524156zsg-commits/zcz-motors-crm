#!/usr/bin/python3
"""只读核对历史索引或登记实况。复联已停用，禁止自动联系老客户。"""
import argparse
import csv
from collections import Counter
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
NZ, UTC = ZoneInfo("Pacific/Auckland"), timezone.utc
MARKS = ROOT / "复联记录.jsonl"
START = "2026-12-19"
ZONES = {"976": ZoneInfo("Asia/Ulaanbaatar"), "992": ZoneInfo("Asia/Dushanbe"),
         "93": ZoneInfo("Asia/Kabul")}
MARKETS = {"蒙古": "976", "塔吉克斯坦": "992", "阿富汗": "93"}
LOCK = {}
# Private overrides are not distributed. Explicit protections can be loaded
# in the optional "block" column of the local baseline.
OLD_KEYS, PRIORITY = set(), set()
KABUL_OWNERS = ("核喀布尔", "等接车地")


def kabul_step(rows):
    """原名单、阿富汗豪沃和表内下一步都对应，才衔接接车地核对。"""
    if len(rows) != 1:
        return None, "重号待核" if rows else "待核"
    vehicle, phase, match, owner = rows[0]
    if "阿富汗" not in vehicle or not re.search("豪沃|HOWO",vehicle,re.I):
        return None, "待核"
    if "旧价停跟" in owner:
        return None, "旧价"
    if re.search("关闭|停止|暂停|暂缓|拒收|停联|求职|人工|接手|冲突|等 Frank",phase+match+owner):
        return None, "表内暂停"
    if owner not in KABUL_OWNERS or phase=="待核":
        return None, "待核"
    return owner, None


def guidance(r):
    return "仅核回执，勿补发" if r["state"]=="s" else "仅供人工核查"

def saturday(r):
    return r.get("sat","")


def stamp(s):
    t = datetime.fromisoformat(s)
    return (t if t.tzinfo else t.replace(tzinfo=NZ)).astimezone(UTC)


def row(key, latest=None, state="?", source="列表"):
    return dict(key=key, code=key.split("-")[0], latest=latest, state=state,
                source=source, tier="普通", block=None, review=None, picked=None,
                base=bool(latest), reason="", retry=None, incoming=None, sent=None)


def message_event(event, key):
    """单条实发以原文时间为准。回执核对时间仍保留在原始日志。"""
    pairs = event.get('dialog')
    if (not event.get('confirmed_at') or not event.get('sent') or event.get('incoming')
            or not isinstance(pairs,list) or len(pairs)!=1 or not isinstance(pairs[0],dict)):
        return event
    line = pairs[0]
    if (line.get('key')!=key or line.get('side')!='out' or line.get('state') not in ('已发送','已送达','已读')
            or not all(isinstance(line.get(k),str) and line[k].strip() for k in ('zh','original','at'))
            or len(line['at'])<16):
        return event
    try:
        sent, confirmed = stamp(line['at']), stamp(event['confirmed_at'])
    except (TypeError,ValueError,OverflowError):
        return event
    if sent < confirmed and (confirmed-sent).total_seconds() < 3600:
        return dict(event,confirmed_at=sent.astimezone(NZ).isoformat(timespec="seconds"))
    return event


def load():
    entries = {}
    old_rows = {}
    table_locks = {}
    baseline = ROOT / "复联基线.tsv"
    if baseline.is_file():
        with baseline.open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                key = r["key"]
                if key in entries:
                    raise ValueError("重复索引 "+key)
                entries[key] = row(key, r["latest_nz"], r["state"],"历史补录" if r["origin"]=="history" else "列表")
                entries[key]["sat"]=r["sat_candidate_nz"]
                if r["latest_nz"][:10] < START:
                    entries[key]["block"]="起点前"
                if r.get("block"):
                    table_locks[key]=r["block"]
                if r.get("tier")=="重点":
                    entries[key]["tier"]="重点"
    table=ROOT.parent/"跟进表.md"
    for line in (table.read_text(encoding="utf-8-sig").splitlines() if table.is_file() else []):
        if not re.match(r"^\| (?:阿富汗)?\d{4}[A-Z]? \|", line):
            continue
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 12:
            continue
        _, tail, vehicle, phase, match, owner = cells[:6]
        if tail.startswith("阿富汗"):
            tail = tail[len("阿富汗"):]
            if "阿富汗" not in vehicle:
                continue
        region = next((c for s,c in (("阿富汗","93"),("蒙古","976"),("塔吉克","992")) if s in vehicle), None)
        if region=="93" and "93-"+tail in OLD_KEYS:
            old_rows.setdefault("93-"+tail, []).append((vehicle,phase,match,owner))
            continue
        targets = [k for k in entries if k.split("-")[1]==tail]
        if region and region+"-"+tail not in targets:
            continue
        if region:
            targets = [region+"-"+tail]
        if len(targets) != 1:
            continue
        key = targets[0]
        r = entries[key]
        if "旧价停跟" in owner:
            table_locks[key] = "旧价"
        elif phase == "关闭" or match=="停止" or re.search("暂停|暂缓|Frank 接手|人工处理|等 Frank",owner):
            r["block"] = "表内暂停"
        elif owner.startswith(("我方","等外部","等配件资料")):
            r["block"] = "等资料"
        if phase in ("核算","办理","已收定") and match!="冲突":
            r["tier"] = "重点"
    for key in OLD_KEYS & entries.keys():
        step, protection = kabul_step(old_rows.get(key, []))
        if protection:
            table_locks[key] = protection
            continue
        if key in LOCK:
            continue
        r = entries[key]
        r["kabul"] = step
        r["tier"] = "重点" if key in PRIORITY else "普通"
    # 仅合并值班日志中真实收发。核回执、预排和检查本身不延后联系时间。
    ops = []
    for p in sorted((ROOT/"日志").glob("????????/????????T????Z.json")):
        log = json.loads(p.read_text())
        for event in log["events"]:
            code = MARKETS.get(event["market"])
            if not code:
                continue
            tail = event["id"]
            key = code+"-"+tail
            if key not in entries:
                existing = [k for k in entries if k.startswith(key)]
                if existing:
                    for k in existing:
                        entries[k]["block"]="重号待核"
                    continue
                if event.get("incoming") or event.get("sent"):
                    entries[key] = row(key)
                else:
                    continue
            event=message_event(event,key)
            ops.append((stamp(event.get("confirmed_at",log["checked"])),"shift",key,event))
    if MARKS.exists():
        for line in MARKS.read_text().splitlines():
            op = json.loads(line)
            ops.append((stamp(op["recorded"]),op["action"],op["key"],op))
    for when,action,key,op in sorted(ops,key=lambda a:a[0]):
        r = entries.setdefault(key,row(key))
        if action == "shift":
            if (op.get("escalated") or op["state"] in ("待决定","暂停","待核","待核发送","待复听","仅翻译","已定时","待发")):
                r["block"] = "待核"
            if op.get("sent") or op.get("incoming"):
                state = {"已发送":"s","已读":"r","已送达":"d","已人工处理":"s"}.get(op["state"],"?") if op.get("sent") else "i"
                current=op.get("confirmed_at",when.astimezone(NZ).isoformat(timespec="minutes"))
                r.update(latest=current,state=state,source="核实" if op.get("confirmed_at") else "登记",
                         review=None,picked=None,retry=None,reason="")
                if op.get("sent"):
                    r["sent"]=current
                if op.get("incoming"):
                    r["incoming"]=current
            elif op["state"] in ("已读","已送达") and r["state"]=="s":
                r.update(state="r" if op["state"]=="已读" else "d")
        elif action in ("refresh","add"):
            r.update(latest=op["at"],state=op["state"],source="核实",review=None,picked=None,retry=None,reason="")
            if op["state"] in "drs":
                r["sent"]=op["at"]
            elif op["state"]=="i":
                r["incoming"]=op["at"]
        elif action in ("high","regular"):
            r["tier"] = "重点" if action=="high" else "普通"
        elif action == "reviewed":
            r["review"] = when
            r["reason"] = op.get("reason","")
            r["retry"] = stamp(op["retry"]) if op.get("retry") else None
            r["picked"] = None
        elif action == "picked":
            r["picked"] = when
        elif action == "resume":
            r["block"] = None
        else:
            r["block"] = {"manual":"人工","hold":"暂停","stop":"停联"}[action]
    for k,reason in table_locks.items():
        if k in entries and not entries[k]["block"]:
            entries[k]["block"] = reason
    for k in entries.keys() & LOCK.keys():
        entries[k]["block"] = LOCK[k]
    return entries


def classify(r, now):
    if r["block"]:
        return r["block"]
    return "仅核回执" if r["state"] == "s" else "人工跟进"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",nargs="?",default="status",choices=["mark","status"])
    parser.add_argument("key",nargs="?")
    parser.add_argument("action",nargs="?",choices="stop manual hold resume reviewed refresh high regular add".split())
    parser.add_argument("--at",help="核实过的上次实际互动，奥克兰时间 YYYY-MM-DDTHH:MM")
    parser.add_argument("--state",choices=list("rdsi?"),default="?")
    parser.add_argument("--limit",type=int,default=12)
    parser.add_argument("--country",choices=["992","976","93","7","966","971"])
    parser.add_argument("--all",action="store_true",help="列出所有状态，含保护项目")
    parser.add_argument("--take",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--saturday",action="store_true",help="只看周六留有记录的候选，重号待核")
    parser.add_argument("--detail",action="store_true")
    parser.add_argument("--reason",choices="待原文 待回执 待资料 待确认 待回复 暂缓 非询盘".split())
    parser.add_argument("--retry",help="下次复核的奥克兰时间 YYYY-MM-DDTHH:MM")
    cfg=parser.parse_args()
    now=datetime.now(UTC)
    if cfg.take:
        parser.error("复联已停用。老客户和后续来信由真人处理，禁止自动领查或联络。")
    if cfg.mode=="mark":
        os.umask(0o077)
        journal=MARKS.open("a")
        fcntl.flock(journal,fcntl.LOCK_EX)
    entries=load()
    if cfg.mode=="mark":
        if cfg.action=="add":
            if not cfg.key or not re.fullmatch(r"(?:93|992|976|7|966|971)-[0-9]{4}[A-Z]?",cfg.key) or cfg.key in entries:
                parser.error("仅接受新的匿名代号")
        elif not cfg.action or cfg.key not in entries:
            parser.error("核对代号和操作")
        if cfg.action=="resume" and (cfg.key in LOCK or entries[cfg.key]["block"]=="旧价"
                                     or (cfg.key in OLD_KEYS and not entries[cfg.key].get("kabul"))):
            parser.error("指定保护对象，请先核对 Frank 明确改变该个案的指示")
        if cfg.action in ("refresh","add") and (not cfg.at or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d",cfg.at) or stamp(cfg.at)>now):
            parser.error("refresh 必须提供非未来的实际日期和时分")
        if cfg.action=="add" and cfg.at[:10]<START:
            parser.error("早于本次起点")
        if cfg.retry and (cfg.action!="reviewed" or stamp(cfg.retry)<=now):
            parser.error("reviewed 可指定未来复核时间")
        op=dict(recorded=now.isoformat(),key=cfg.key,action=cfg.action,
                at=cfg.at if cfg.action in ("refresh","add") else None,state=cfg.state,
                retry=cfg.retry,reason=cfg.reason or "")
        journal.write(json.dumps(op,ensure_ascii=False)+"\n")
        journal.close()
        print("追加记录",cfg.key,cfg.action)
        return
    counts=Counter()
    todo=[]
    for k,r in entries.items():
        if cfg.country and cfg.country!=r["code"]:
            continue
        if cfg.saturday and not saturday(r):
            continue
        reason=classify(r,now)
        counts[reason]+=1
        if cfg.all:
            todo.append((r,reason))
    print("会话索引",sum(counts.values()),"｜", "  ".join(k+str(v) for k,v in counts.items()))
    print("自动复联已停用。仅供人工核对，时刻为奥克兰当地，日期缺时分应查原会话。")
    def order(pair):
        r=pair[0]
        if cfg.saturday and cfg.all:
            return saturday(r),r["key"]
        prior=r["review"] or r["picked"]
        zone=ZONES.get(r["code"])
        closing=zone and now.astimezone(zone).strftime("%H:%M")>="17:30"
        return (bool(prior),prior or now,not closing,r["tier"]!="重点",
                not saturday(r),saturday(r),r["latest"] or "",r["key"])
    todo.sort(key=order)
    for r,reason in todo[:max(cfg.limit,0)]:
        print(r["key"],r["tier"],reason,r["latest"],r["source"],r["state"],
              "周六线索" if saturday(r) else "",r["reason"],guidance(r))
        if cfg.detail:
            print("  最近登记收/发",r["incoming"] or "—",r["sent"] or "—","已核/下次",
                  *(t.astimezone(NZ).isoformat(timespec="minutes") if t else "—" for t in (r["review"],r["retry"])))


if __name__=="__main__":
    main()
