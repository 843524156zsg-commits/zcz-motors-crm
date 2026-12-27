"""Sales replies only. No credentials, web calls, persistence, sending or price decisions."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import unicodedata

if __name__=='__main__' and sys.flags.isolated:
    sys.path.insert(0,str(Path(__file__).resolve().parent))

if __package__:
    from . import direct_language as dl
else:
    import direct_language as dl

_UNCLEAR = '无法从最近的客户原话确认语言，请核对。'
_LETTERS = {
    'mn': r'\b(?:та|би|бид|надад|танай|танд|манай|авах|зарах|хямд|байвал|ямар|хэдэн|хэд|тийм|тиймээ|үгүй|зөв|загвар|авна|болно|хэрэгтэй|сайн|байна|вэ|уу|бэ|баярлалаа|сонирхож|болох|хайж|авмаар|төгрөг|үнэ|үнэтэй|хүрдтэй|сая)\b|(?<=\d)сая\b',
    'ru': r'\b(?:привет|здравствуйте|машина|машину|мне|нужна?|нужен|хорошо|есть|хочу|хотите|можно|сколько|стоит|цена|цены|какой|какая|доставка|грузовик|пожалуйста|пришлите|отправьте|спасибо|сроки|да|нет|нужно|стоят|вы|это)\b',
    'tg': r'\b(?:ман|нархаш|чанд|салом|аст|ҳаст|хуб|шумо|чандпул|мешавад|мехоҳам|нархи|лозим|мошин|мошини|ташаккур)\b',
    'fa': r'\b(?:شما|چند|موتر|موتری|قیمتش|تشکر|دارید|چقدر|چطور|است|میخواهم|قیمتش|ممنون|نیست|می‌شود|چیه|می‌خواهم)\b',
    'ps': r'\b(?:زه|مننه|سلامونه|موټر|څه|څومره|تاسو|ته|لرم|دی|بیه|غواړم)\b|[ټډړږښڅځڼېۍ]',
}
_MARKERS = {k: re.compile(v, re.I) for k,v in _LETTERS.items()}
_SKIPPED = re.compile('自动问候|自动欢迎|自动回复|回执|核查|内部|草稿|摘要|备注|广告正文|系统通知|邀约记录')
_NEUTRAL = re.compile(r'(?:ok(?:ay)?|k|视频|照片|图片|语音消息|语音|附件|文件|音频|photo|video|image|👍|👌|سلام|салом алейкум)[.!。！ ]*', re.I)
# Genuine model names, IDs, amounts and attachments do not switch languages.
_CODES = re.compile(r'(?<!\w)(?:USD|CNY|MNT|TJS|AFN|NZD|km|kg|LHD|RHD|SUV|VIN|EV|HOWO|ZCZ|JMC|BYD|LEXUS|TOYOTA|ISUZU|FORD|BMW|WULING|TANK|[a-zA-Z0-9]+\d[a-zA-Z0-9]*)(?!\w)', re.I)


def _identify(original):
    body = unicodedata.normalize('NFC', original.strip()).casefold()
    if re.fullmatch(r'(?:sain (?:baina|bnu)(?: uu)?|une (?:ni )?hed (?:ve|be)|heden tugrug (?:ve|be))[?.! ]*',body):
        return 'mn'
    if not body or _NEUTRAL.fullmatch(body):
        return None
    body = re.sub(r'https?://\S+', ' ', body)
    body = _CODES.sub(' ', body)
    if not any(ch.isalpha() for ch in body):
        return None
    if len(body) > 4096 or dl._UNSAFE.search(body):
        raise ValueError(_UNCLEAR)
    signals = {lang for lang, pattern in _MARKERS.items() if pattern.search(body)}
    base = dl.rules.detect(body)
    if base != 'unknown':
        signals.add(base)
    # Cyrillic машин is also a Russian genitive. Never select Mongolian solely from it.
    if base == 'mn' and not re.search('[өү]', body) and not _MARKERS['mn'].search(body):
        signals.discard('mn')
    # A definite English request mixed with another language is ambiguous.
    if re.search(r'\b(?:you|how much|what|which|please|would|could|want|need|my|i am|can i|thank you)\b',body):
        signals.add('en')
    if len(signals) != 1:
        raise ValueError(_UNCLEAR)
    lang = next(iter(signals))
    if lang not in dl._LANGS or dl._HAN.search(body):
        raise ValueError(_UNCLEAR)
    # Do not infer a language from shared script or a loanword in a foreign sentence.
    if lang in ('fa','ps'):
        other = r'[\u0400-\u052f]' + (r'|[ټډړږښڅځڼېۍ]' if lang == 'fa' else '')
    elif lang in ('ru','mn','tg'):
        other = r'[\u0600-\u06ff]' + {'ru':r'|[ҷҳӣӯқғөү]', 'mn':r'|[ҷҳӣӯқғ]', 'tg':r'|[өүщы]'}[lang]
    else:
        other = r'[\u0400-\u052f\u0600-\u06ff]'
    if re.search(other, body):
        raise ValueError(_UNCLEAR)
    return lang


def detect(row):
    """Use only inbound originals in the ordered dialog, never the number, ad or operator."""
    if not isinstance(row,dict) or not isinstance(row.get('dialog'),(list,tuple)):
        raise ValueError(_UNCLEAR)
    for entry in reversed(row['dialog']):
        if not isinstance(entry,dict):
            raise ValueError(_UNCLEAR)
        if entry.get('side')!='in' or _SKIPPED.search(str(entry.get('kind') or '')):
            continue
        text=entry.get('original')
        if text is None or text=='':
            if re.search('图片|视频|照片|媒体', str(entry.get('kind') or '')):
                continue
            raise ValueError(_UNCLEAR)
        if not isinstance(text,str):
            raise ValueError(_UNCLEAR)
        found=_identify(text)
        if found:
            return found
    raise ValueError(_UNCLEAR)


def translate(text,lang):
    """Return only the requested wording. Fail closed if the local model cannot verify it."""
    if type(text)!=str or type(lang)!=str or lang not in dl._LANGS or not 0<len(text)<=2400 or dl._UNSAFE.search(text):
        raise ValueError(dl._ERROR)
    zh=text.strip()
    if not zh or dl.rules._private(zh):
        raise ValueError(dl._ERROR)
    fixed=_fixed(zh,lang)
    if fixed:
        return fixed
    # Only a literal opening present in the input can prefix a translated sentence.
    opening=re.fullmatch(r'(大哥[，, ]?[您你]好|你好|您好|好的|谢谢|我明白了)(?:[，,。！!]\s*|\s+)(.+)',zh)
    if opening:
        left,right=(_fixed(part,lang) for part in opening.groups())
        if left and right:
            return left+' '+right
    # Join only fully matched independent sentences and keep their order.
    parts = re.split(r'(?<=[。！？?])\s*|\n+',zh)
    if 1<len(parts)<=12:
        translated = [_fixed(part.strip(),lang) for part in parts if part.strip()]
        if translated and all(translated):
            return ' '.join(translated)
    return _bounded_model(zh,lang)


def _fixed(zh,lang):
    if not zh:
        return None
    if dl._PLAIN.fullmatch(zh) or dl._literal(zh,lang):
        return dl.translate(zh,lang)
    if lang=='mn':
        phrase = _mongolian(zh)
        if phrase:
            return phrase
    for words,forms in _LINES:
        if zh in words:
            return forms[lang]
    for standard in dl._FIXED:
        if zh==standard or (standard.endswith(('。','！','？')) and zh==standard[:-1]):
            return dl.translate(standard,lang)
    return None


def _line(words,en,ru,mn,tg,fa,ps):
    return set(words.split('|')),dict(en=en,ru=ru,mn=mn,tg=tg,fa=fa,ps=ps)


_LINES=(
    _line('你好|您好|你好。|您好。|你好！|你好!|您好!','Hello.','Здравствуйте.','Сайн байна уу.','Салом.','سلام.','سلام.'),
    _line('好的|好的。','Okay.','Хорошо.','За.','Хуб.','بسیار خوب.','سمه ده.'),
    _line('我明白了|我明白了。','I understand.','Понимаю.','Ойлголоо.','Фаҳмидам.','فهمیدم.','پوه شوم.'),
    _line('请稍等|请稍等。','Please wait a moment.','Подождите, пожалуйста.','Түр хүлээнэ үү.','Лутфан, каме интизор шавед.','لطفاً کمی صبر کنید.','مهرباني وکړئ لږ صبر وکړئ.'),
    _line('您喜欢什么车型？|你喜欢什么车型？|您喜欢什么车型|你喜欢什么车型','Which model do you like?','Какая модель вам нравится?','Танд ямар загварын машин таалагддаг вэ?','Кадом модели мошин ба шумо маъқул аст?','کدام مدل موتر را دوست دارید؟','کوم ماډل موټر مو خوښېږي؟'),
    _line('您想要轿车还是SUV？|你想要轿车还是SUV？|你想要轿车还是SUV|您想要轿车还是SUV','Would you like a sedan or an SUV?','Вам нужен седан или SUV?','Та седан авах уу, эсвэл SUV авах уу?','Ба шумо седан лозим аст ё SUV?','موتر سدان می‌خواهید یا SUV؟','سېډان موټر غواړئ که SUV؟'),
    _line('您需要四驱吗？|你需要四驱吗？|您需要四驱吗|你需要四驱吗','Do you need four-wheel drive?','Вам нужен полный привод?','Танд дөрвөн дугуй хөтлөгчтэй машин хэрэгтэй юу?','Ба шумо мошини дорои гардонандаи ҳамаи чор чарх лозим аст?','موتر با سیستم محرک چهار چرخ می‌خواهید؟','تاسو داسې موټر غواړئ چې څلور واړه څرخونه یې محرک وي؟'),
    _line('您想要新车还是二手车？|你想要新车还是二手车？|您想要新车还是二手车|你想要新车还是二手车','Would you like a new or used car?','Вам нужна новая машина или подержанная?','Та шинэ машин авах уу, эсвэл хуучин машин авах уу?','Мошини нав мехоҳед ё истифодашуда?','موتر نو می‌خواهید یا دست دوم؟','نوی موټر غواړئ که کارول شوی؟'),
)

# All alternatives match the *entire* sentence. No additional sales questions,
# inferred currency or promises. An explicit question must stay a question.
_MN = (
    (r'(?:请问)?(?:您|你)是想要轿车还是 ?SUV[？?]?', 'Та седан авах уу, эсвэл SUV авах уу?'),
    (r'(?:请问)?(?:您|你)(?:需要|想要)什么样的车[？?]?', 'Та ямар төрлийн машин хүсэж байна вэ?'),
    (r'(?:请问)?(?:您|你)(?:想要|需要)什么品牌的车[？?]?', 'Та ямар брэндийн машин хүсэж байна вэ?'),
    (r'(?:请问)?(?:您|你)(?:想要|需要)哪个品牌的车[？?]?', 'Та аль брэндийн машин хүсэж байна вэ?'),
    (r'(?:请问)?(?:您|你)(?:想要|需要)两驱还是四驱[？?]?', 'Та хоёр дугуй хөтлөгчтэйг авах уу, эсвэл дөрвөн дугуй хөтлөгчтэйг авах уу?'),
    (r'(?:请问)?(?:您|你)(?:对|对于)年份有什么要求[？?]?', 'Машины онд ямар шаардлага тавьж байна вэ?'),
    (r'(?:请问)?(?:您|你)对年份有要求吗[？?]?', 'Машины онд тавих шаардлага бий юу?'),
    (r'(?:您|你)觉得这辆车怎么样[？?]?', 'Энэ машин танд ямар санагдаж байна вэ?'),
    (r'这辆车(?:您|你)喜欢吗[？?]?', 'Энэ машин танд таалагдаж байна уу?'),
    (r'(?:您|你)喜欢这辆车吗[？?]?', 'Энэ машин танд таалагдаж байна уу?'),
    (r'请把(?:您|你)喜欢的车型发给我[。.]?', 'Танд таалагддаг машины загварыг надад явуулна уу.'),
    (r'(?:请问)?(?:您|你)?(?:能|可以)把(?:您|你)喜欢的车型发给我吗[？?]?', 'Танд таалагддаг машины загварыг надад явуулж болох уу?'),
    (r'我帮(?:您|你)看看[。.]?', 'Би танд шалгаад өгье.'),
    (r'我帮(?:您|你)找找[。.]?', 'Би танд хайж өгье.'),
    (r'我帮(?:您|你)找一下[。.]?', 'Би танд хайж өгье.'),
    (r'我按(?:您|你)的预算帮(?:您|你)找车[。.]?', 'Би таны төсөвт тааруулж машин хайж өгье.'),
    (r'我会根据(?:您|你)的预算帮(?:您|你)找车[。.]?', 'Би таны төсөвт тааруулж машин хайж өгнө.'),
    (r'我帮(?:您|你)找(?:一下|找)?便宜一点的[。.]?', 'Би танд арай хямдыг хайж өгье.'),
    (r'我帮(?:您|你)找(?:一下|找)?便宜一点的车[。.]?', 'Би танд арай хямд машин хайж өгье.'),
    (r'(?:请问)?(?:您|你)(?:想要|需要)(?:什么|哪种)车型[？?]?', 'Та ямар загварын машин хүсэж байна вэ?'),
    (r'(?:请问)?(?:您|你)想找(?:什么|哪种)车型[？?]?', 'Та ямар загварын машин хайж байна вэ?'),
    (r'(?:请问)?(?:您|你)(?:想要|需要|想找)什么车[？?]?', 'Та ямар машин хүсэж байна вэ?'),
    (r'(?:请问)?(?:您|你)有喜欢的车型吗[？?]?', 'Танд таалагддаг загвар бий юу?'),
    (r'(?:请问)?(?:您|你)有具体的车型吗[？?]?', 'Танд тодорхой загвар бий юу?'),
    (r'(?:请问)?(?:您|你)(?:对|对于)车型有什么要求[？?]?', 'Машины загварт ямар шаардлага тавьж байна вэ?'),
    (r'(?:请问)?(?:您|你)(?:想要|需要|想买|想找)(?:哪一年)的车[？?]?', 'Та хэдэн оны машин авахыг хүсэж байна вэ?'),
    (r'(?:请问)?(?:您|你)(?:想要|需要|想买|想找)(?:哪年|哪一年的|哪年的)车[？?]?', 'Та хэдэн оны машин авахыг хүсэж байна вэ?'),
    (r'(?:请问)?(?:您|你)(?:的)?预算(?:是)?多少[？?]?', 'Таны төсөв хэд вэ?'),
    (r'(?:请问)?(?:您|你)(?:的)?预算大概(?:是)?多少[？?]?', 'Таны төсөв ойролцоогоор хэд вэ?'),
    (r'(?:请问)?(?:您|你)(?:的)?预算(?:里)?(?:包括|包含|含)运费吗[？?]?', 'Таны төсөвт тээврийн зардал багтсан уу?'),
    (r'(?:请问)?(?:您|你)喜欢轿车还是 ?SUV[？?]?', 'Танд седан эсвэл SUV хоёрын аль нь илүү таалагддаг вэ?'),
    (r'(?:请问)?(?:您|你)(?:想要|需要|想买|想找)轿车还是 ?SUV[？?]?', 'Та седан авах уу, эсвэл SUV авах уу?'),
    (r'(?:请问)?(?:您|你)想看(?:一下)?照片吗[？?]?', 'Та зураг үзэх үү?'),
    (r'(?:请问)?(?:您|你)需要照片吗[？?]?', 'Танд зураг хэрэгтэй юу?'),
    (r'(?:请问)?(?:您|你)有照片吗[？?]?', 'Танд зураг байна уу?'),
    (r'(?:请问)?(?:您|你)?(?:可以|能)发照片给我吗[？?]?', 'Надад зураг явуулж болох уу?'),
    (r'(?:请问)?(?:您|你)?(?:可以|能)发一张照片给我吗[？?]?', 'Надад нэг зураг явуулж болох уу?'),
    (r'(?:请问)?(?:您|你)?(?:可以|能)发给我照片吗[？?]?', 'Надад зураг явуулж болох уу?'),
    (r'(?:请问)?(?:您|你)?(?:可以|能)给我发(?:一下)?照片吗[？?]?', 'Надад зураг явуулж болох уу?'),
    (r'(?:请问)?(?:您|你)?(?:可以|能)给我发一张照片吗[？?]?', 'Надад нэг зураг явуулж болох уу?'),
    (r'请(?:您|你)?(?:给我发|发给我)(?:一下)?照片[。.]?', 'Надад зураг явуулна уу.'),
    (r'请(?:您|你)?把照片发给我[。.]?', 'Надад зураг явуулна уу.'),
    (r'请(?:您|你)?发(?:一下)?照片给我[。.]?', 'Надад зураг явуулна уу.'),
    (r'请(?:您|你)?给我发一张照片[。.]?', 'Надад нэг зураг явуулна уу.'),
    (r'请(?:您|你)?发一张照片给我[。.]?', 'Надад нэг зураг явуулна уу.'),
    (r'(?:您|你)能给我发(?:一下)?(?:您|你)喜欢的车的照片吗[？?]?', 'Танд таалагддаг машины зургийг надад явуулж болох уу?'),
    (r'我给(?:您|你)发(?:一下)?照片[。.]?', 'Би танд зураг явуулъя.'),
    (r'我给(?:您|你)发(?:一下)?视频[。.]?', 'Би танд бичлэг явуулъя.'),
    (r'这是实车照片[。.]?', 'Энэ бол тухайн машины бодит зураг.'),
    (r'这是这辆车的照片[。.]?', 'Энэ бол энэ машины зураг.'),
    (r'这是这辆车的视频[。.]?', 'Энэ бол энэ машины бичлэг.'),
    (r'这辆车是四驱的?[。.]?', 'Энэ машин дөрвөн дугуй хөтлөгчтэй.'),
    (r'我们只送到扎门乌德[。.]?', 'Бид зөвхөн Замын-Үүд хүртэл хүргэнэ.'),
    (r'我们可以送到扎门乌德[。.]?', 'Бид Замын-Үүд хүртэл хүргэж чадна.'),
    (r'这个价格包含到扎门乌德的运费[。.]?', 'Энэ үнэд Замын-Үүд хүртэлх тээврийн зардал багтсан.'),
    (r'(?:这个)?价格包含运费[。.]?', 'Үнэд тээврийн зардал багтсан.'),
    (r'(?:这个)?价格不(?:包含|包括|含)运费[。.]?', 'Үнэд тээврийн зардал ороогүй.'),
)
_MONEY = r'([0-9]{1,12}(?:\.[0-9]{1,2})?|[0-9]{1,3}(?:,[0-9]{3}){1,3}(?:\.[0-9]{1,2})?)'
_USD = r'\s*' + _MONEY + r'\s*(?:美元|美金|USD)'
_BUDGET = r'(?:请问)?(?:您|你)的预算是\s*' + _MONEY + r'\s*(万)?\s*(图格里克|蒙币|蒙图|MNT|美元|美金|USD)?吗[？?]?'
_QUOTES = (
    (r'(?:这辆车|这台车)(?:的)?(?:价格|报价)是'+_USD+r'[。.]?', 'Энэ машины үнэ {} ам.доллар.'),
    (r'(?:价格|车价)是'+_USD+r'[。.]?', 'Үнэ нь {} ам.доллар.'),
    (r'(?:这辆车|这台车)到扎门乌德的价格是'+_USD+r'[。.]?', 'Энэ машины Замын-Үүд хүртэлх үнэ {} ам.доллар.'),
    (r'到扎门乌德的价格是'+_USD+r'[。.]?', 'Замын-Үүд хүртэлх үнэ {} ам.доллар.'),
    (r'到扎门乌德的运费是'+_USD+r'[。.]?', 'Замын-Үүд хүртэлх тээврийн зардал {} ам.доллар.'),
    (r'运费是'+_USD+r'[。.]?', 'Тээврийн зардал {} ам.доллар.'),
    (r'服务费是'+_USD+r'[。.]?', 'Үйлчилгээний хураамж {} ам.доллар.'),
)


def _mongolian(zh):
    if re.fullmatch(r'大哥[，, ]?[您你]好[。！!]?',zh):
        return 'Сайн байна уу, ах аа!'
    budget=re.fullmatch(r'(?:按|以|用)?这个预算[，, ]*(可能|恐怕)?不太适合从中国进口(二手车|新车|卡车|二手卡车)[。.！!]?',zh)
    if budget:
        noun={'二手车':'хуучин машин','新车':'шинэ машин','卡车':'ачааны машин','二手卡车':'хуучин ачааны машин'}[budget[2]]
        return f'Ийм төсвөөр Хятадаас {noun} оруулж ирэх нь тийм ч тохиромжтой биш'+(' байж магадгүй.' if budget[1] else '.')
    for pattern,value in _MN:
        if re.fullmatch(pattern,zh):
            return value
    for pattern,template in _QUOTES:
        match=re.fullmatch(pattern,zh)
        if match:
            return template.format(match[1])
    match=re.fullmatch(_BUDGET,zh)
    if match:
        amount=match[1]
        if match[2]:
            # Exact only. Leave an unspecified currency unspecified.
            from decimal import Decimal
            magnitude=Decimal(amount.replace(',',''))*10000
            amount=(str(int(magnitude/1000000))+' сая' if magnitude>=1000000 and magnitude%1000000==0
                    else str(int(magnitude)))
        unit=' төгрөг' if match[3] in ('图格里克','蒙币','蒙图','MNT') else ' ам.доллар' if match[3] else ''
        return 'Таны төсөв '+amount+unit+' мөн үү?'
    return None


# Avoid long occupied queue slots and orphaned model processes. A child gets only
# input via stdin and the explicitly enabled local model option, no service keys.
_MODEL_SLOT=threading.BoundedSemaphore(1)
_MODEL_TIMEOUT=25


def _bounded_model(zh,lang):
    if not dl._HAN.search(zh) or not _MODEL_SLOT.acquire(blocking=False):
        raise ValueError(dl._ERROR)
    proc=None
    try:
        env={'PATH':'/usr/bin:/bin','HOME':str(Path.home()),'LANG':'en_US.UTF-8'}
        if dl.local_extra.enabled():
            env['ZCZ_LOCAL_MADLAD']='1'
        proc=subprocess.Popen([sys.executable,'-I','-B',str(Path(__file__).resolve()),'--local'],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              start_new_session=True,env=env,cwd=str(Path(__file__).resolve().parent))
        raw,_=proc.communicate(json.dumps([zh,lang]).encode(),timeout=_MODEL_TIMEOUT)
        if proc.returncode==0 and len(raw)<24000:
            text=json.loads(raw)
            if type(text)==str and text and not dl._HAN.search(text) and not dl._UNSAFE.search(text):
                return text
    except Exception:
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid,signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.wait()
    finally:
        _MODEL_SLOT.release()
    raise ValueError(dl._ERROR)


if __name__=='__main__' and sys.argv[1:]==['--local']:
    try:
        source,language=json.loads(sys.stdin.buffer.read(65536))
        sys.stdout.write(json.dumps(dl.translate(source,language)))
    except Exception:
        sys.exit(1)
