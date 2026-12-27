"""中文原话 → 客户语言。只用固定句对和已安装的本机引擎。

无账号、网络、持久化、发送或语言猜测。调用者从本次会话核实 lang。
通常用 macOS 英俄翻译。其他语言按既有设置 ZCZ_LOCAL_MADLAD=1 启用。
机器回译不是独立的人工复核。不能确定时交还原经办人，绝不发源文兜底。
"""
import re
import unicodedata

if __package__:
    from .销售助手 import local_extra, local_translate, rules, motor_language
else:
    from 销售助手 import local_extra, local_translate, rules, motor_language


_LANGS = ('en', 'ru', 'mn', 'tg', 'fa', 'ps')
_ERROR = '译文未通过原意核对，请人工确认。'
_HAN = re.compile(r'[\u3400-\u9fff\U00020000-\U000323af]')
_UNSAFE = re.compile(r'[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u200b\u200e\u200f'
                     r'\u2028-\u202e\u2066-\u2069\ufeff<>]')
_NUMBER = re.compile(r'[-+−]?\d+(?:[,.:٫٬/]\d+)*%?')
_ASK = re.compile(r'[?？؟]+')
_AMOUNT = re.compile(r'这辆车的价格是 *([0-9]{1,12}(?:\.[0-9]{1,2})?|'
                     r'[0-9]{1,3}(?:,[0-9]{3}){1,3}(?:\.[0-9]{1,2})?) *美元。?')
_PLAIN = re.compile(r'[+-]?[0-9]+(?:[.,: /-][0-9]+)*%?')
_SEATS = re.compile(r'14 *座 *[，,]? *(?:含|包括)(?:司机|驾驶员)[。.]?')
_DRIVE = re.compile(r'(?<![A-Za-z0-9])(4|6|8|10)\s*[×xX*]\s*(2|4|6|8)(?![A-Za-z0-9])')
# Fixed full sentences, never a substring replacement, inferred price or greeting.
_PAIRS = (
    ('这是消息同步测试，请不用回复。',
     'This is a message sync test. No reply is needed.',
     'Это тест синхронизации сообщений. Отвечать не нужно.',
     'Энэ бол мессежийн синхрончлолын туршилт. Хариу бичих шаардлагагүй.',
     'Ин санҷиши ҳамоҳангсозии паёмҳост. Ҷавоб додан лозим нест.',
     'این یک آزمایش همگام‌سازی پیام‌ها است. نیازی به پاسخ نیست.',
     'دا د پیغامونو د همغږۍ ازموینه ده. ځواب ته اړتیا نشته.'),
    ('这是车辆的照片。',
     'This is a photo of the vehicle.', 'Это фотография автомобиля.',
     'Энэ бол машины зураг.', 'Ин акси мошин аст.',
     'این عکس موتر است.', 'دا د موټر عکس دی.'),
    ('这是车辆的视频。',
     'This is a video of the vehicle.', 'Это видео автомобиля.',
     'Энэ бол машины бичлэг.', 'Ин видеои мошин аст.',
     'این ویدیوی موتر است.', 'دا د موټر ویډیو ده.'),
    ('请问您需要什么颜色？',
     'What color do you need?', 'Какой цвет вам нужен?',
     'Танд ямар өнгө хэрэгтэй вэ?', 'Ба шумо кадом ранг лозим аст?',
     'چه رنگی نیاز دارید؟', 'تاسو کوم رنګ ته اړتیا لرئ؟'),
    ('您好！', 'Hello!', 'Здравствуйте!', 'Сайн байна уу!', 'Салом!', 'سلام!', 'سلام!'),
    ('哈喽哈喽', 'Hello, hello.', 'Привет, привет.', 'Сайн уу, сайн уу.', 'Салом, салом.', 'سلام، سلام.', 'سلام، سلام.'),
    ('谢谢。', 'Thank you.', 'Спасибо.', 'Баярлалаа.', 'Ташаккур.', 'تشکر.', 'مننه.'),
    ('价格不含运费。',
     'Shipping is not included in the price.', 'Доставка не входит в цену.',
     'Үнэд тээврийн зардал ороогүй.', 'Хароҷоти ҳамлу нақл ба нарх дохил нест.',
     'هزینهٔ حمل‌ونقل شامل قیمت نیست.', 'د لېږد لګښت په بیه کې شامل نه دی.'),
)
_FIXED = {row['zh']: {k: row[k] for k in _LANGS} for key, row in rules._REPLIES.items()
          if key in ('model', 'steering', 'quantity', 'year', 'budget', 'port', 'verify')}
_FIXED.update({zh: dict(zip(_LANGS, values)) for zh, *values in _PAIRS})

_NEG = {
    'zh': r'不(?!错|少)|没|无|未|请勿|切勿|别再|禁止|拒绝|除外|另付',
    'en': r"\b(?:no|not|never|without|cannot|exclud\w*|except)\b|n['’]t\b",
    'ru': r'\b(?:не|нет|нельзя|без|никогда|кроме)\b',
    'mn': r'гүй\b|\b(?:биш|үгүй|битгий|алга)\b',
    'tg': r'\b(?:нест\w*|наме\w*|надор\w*|бе|накун\w*|не)\b',
    'fa': r'نیست|ندار|نمی|بدون|نکن|نفرست|نه\b',
    'ps': r'\b(?:نه|نشته|پرته|مه)\b',
}
_IF = {'zh': '如果|除非|假如|只要|若|的话', 'en': r'\b(?:if|unless|provided)\b',
       'ru': r'\bесли\b', 'tg': r'\bагар\b', 'mn': r'\b(?:хэрэв|бол|хэрвээ)\b',
       'fa': r'\bاگر\b', 'ps': r'\bکه\b'}
# Shared alphabets cannot identify a language on their own. For free-form
# output, require positive lexical evidence in addition to the return pass.
_EVIDENCE = {
    'en': (r'\b(?:what|where|when|how|which|why|can|could|will|would|do|does|did|is|are|was|were|'
           r'this|that|these|those|you|your|we|our|my|please|thanks?|the|with|without|not|'
           r'vehicles?|cars?|trucks?|price|shipping|delivery|seats?|driver|drive|payload|customs|'
           r'photos?|videos?|tomorrow|today|good|morning|afternoon|evening|sorry|ok|okay|'
           r'included|available|sold|reserved|yes|no|hello|hi)\b'),
    'ru': r'\b(?:я|вы|ва[мшс]|мне|это\w*|како\w*|машин\w*|автомобил\w*|мож\w*|есть|хотите|мы|где|сколько)\b|[щы]',
    'tg': r'[ҷҳӣӯқғ]|\b(?:ман|мошин\w*|шумо|кадом|аст|ин|мо|нарх)\b',
    'mn': r'[өҮүӨ]|\b(?:та|би|танд|энэ|ямар|хэд|байна|вэ|уу|бид)\b',
    'fa': r'می|[چژ]|(?:شما|چه|است|این|دارید|نیست|موتر|ماشین)',
    'ps': r'[ټډړږښڅځڼېۍ]|\b(?:تاسو|زه|دی|ده|دغه|څه)\b',
}
_CURRENCY = (
    (r'美元|美金|USD', r'\bUSD\b|US\$'),
    (r'人民币|CNY', r'\bCNY\b'),
    (r'蒙图|图格里克|MNT', r'\bMNT\b'),
    (r'纽币|纽元|NZD', r'\bNZD\b'),
)
_TERMS = (
    (r'自卸|翻斗', r'\bdump(?:er)?\b|\btipper\b|самосвал|өөрөө буулгагч|худфуроваранда|کمپرسی|دمپ تراک|ډمپر'),
    (r'载重|载荷', r'\bpayload\b|load capacity|грузоподъ[её]мност|даац|борбардор|бор мебардорад|ظرفیت بار|وزن بار|بار وړل|د بار وزن'),
    (r'吨', r'\btons?\b|\btonnes?\b|тонн|\bт\b|\bتن\b|\bټن\b'),
    (r'公里|千米|km\b', r'kilomet(?:er|re)s?\b|km\b|километр\w*|км\b|کیلومتر|کیلومټره?'),
    (r'英里', r'miles?\b|миль|мили\b|مایل'),
    (r'公斤|千克|kg\b', r'kilograms?\b|kg\b|килограмм\w*|кг\b|کیلوگرام|کیلوگرم'),
    (r'运费|运输费', r'freight|shipping|delivery fee|доставк|перевозк|ҳамлу нақл|тээвр|тээвэр|کرایه|حمل|لېږد'),
    (r'清关|关税', r'customs|тамож|гумрук|гаал|گمرک|ګمرک'),
    (r'付款|付钱|支付', r'\b(?:pay(?:ment(s)?|s|ing|able)?|paid)\b|оплат\w*|плат[иё]\w*|пардохт|төл\w*|پرداخت|تادیه'),
    (r'扎门乌德', r'zam(?:yn|in)[ -](?:uud|ud)|замын[ -]үүд|замын[ -]ууд|زامین اود'),
    (r'乌兰巴托|乌市', r'ulaanbaatar|ulan bator|улаанбатар|улан[ -]батор|اولان باتور'),
)
_STEERING = {
    'en': (r'left[ -]hand drive|\bLHD\b', r'right[ -]hand drive|\bRHD\b'),
    'ru': (r'лев\w* рул|руль слева', r'прав\w* рул|руль справа'),
    'mn': (r'(?:зөв|зүүн талдаа)(?: жолооны)? (?:хүрд|руль)', r'(?:буруу|баруун талдаа)(?: жолооны)? (?:хүрд|руль)'),
    'tg': (r'чанбарак\w* (?:аз |дар тарафи )?чап', r'чанбарак\w* (?:аз |дар тарафи )?рост'),
    'fa': (r'(?:فرمان|اشترینگ)[: ]+(?:سمت )?چپ', r'(?:فرمان|اشترینگ)[: ]+(?:سمت )?راست'),
    'ps': (r'(?:چپ|کیڼ) لاس', r'ښي لاس'),
}


def _require(ok):
    if not ok:
        raise ValueError(_ERROR)


def _literal(zh, lang):
    if zh in _FIXED:
        return _FIXED[zh][lang]
    if _SEATS.fullmatch(zh):
        return motor_language.EXAMPLES[lang][2]
    amount = _AMOUNT.fullmatch(zh)
    if amount:
        return rules._REPLIES['price'][lang].format(amount=amount[1])
    return None


def _model(zh, lang):
    if lang in ('en', 'ru'):
        result = local_translate.translate(zh, lang)
        _require(result['status'] == 'ready')
        reverse = local_translate.to_chinese(result['text'], lang)
        _require(reverse['status'] == 'ready')
        return result['text'], reverse['text']
    result = local_extra.translate(zh, lang)
    _require(result['status'] == 'ready')
    return result['text'], result['back']


def _compare(text):
    # Retain quantities, named places, negatives and clause order. The
    # two word orders below mean the same thing only for a full colour query.
    result = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).replace('您', '你')
    if result in ('这辆车是什么颜色的?', '这辆车的颜色是什么?'):
        return '这辆车是什么颜色?'
    return result.rstrip('。.')


def _machine_checks(zh, lang, foreign, back):
    _require(type(back) is str and 0 < len(back) <= 3000 and not _UNSAFE.search(back))
    _require(_compare(zh) == _compare(back))
    canonical = unicodedata.normalize('NFKC', foreign).replace('ي', 'ی').replace('ك', 'ک')
    _require(re.search(_EVIDENCE[lang], canonical, re.I))
    if lang == 'en':
        _require(not re.search(r'[\u0400-\u052f\u0600-\u06ff]', foreign))
    elif lang in ('mn', 'tg', 'ru'):
        _require(not re.search(r'[\u0600-\u06ff]', foreign))
        wrong_letters = {'ru': '[ҷҳӣӯқғөү]', 'mn': '[ҷҳӣӯқғ]', 'tg': '[өүщы]'}
        _require(not re.search(wrong_letters[lang], canonical, re.I))
    else:
        _require(not re.search(r'[\u0400-\u052f]', foreign))
        if lang == 'fa':
            _require(not re.search(r'[ټډړږښڅځڼېۍ]', canonical))
    _require(_DRIVE.findall(zh) == _DRIVE.findall(canonical))
    # Do not treat the separator in e.g. 6x4 as an English model name.
    foreign_names = _DRIVE.sub(' ', foreign)
    source_names = _DRIVE.sub(' ', zh)
    if lang != 'en':
        _require(set(re.findall(r'[A-Za-z]+', foreign_names)) <=
                 set(re.findall(r'[A-Za-z]+', source_names)) | {'USD', 'CNY', 'NZD', 'MNT'})
    for terms in (_NEG, _IF):
        # At the beginning of a Mongolian identification, "Энэ бол" means
        # "this is". Do not count that specific use of бол as a condition.
        target = (re.sub(r'^Энэ\s+бол\s+', '', canonical, flags=re.I)
                  if lang == 'mn' and terms is _IF and zh.startswith('这是') else canonical)
        _require(len(re.findall(terms['zh'], zh, re.I)) == len(re.findall(terms[lang], target, re.I)))
    for source, target in _CURRENCY:
        _require(len(re.findall(source, zh, re.I)) == len(re.findall(target, foreign, re.I)))
    for source, target in _TERMS:
        _require(bool(re.search(source, zh, re.I)) == bool(re.search(target, canonical, re.I)))
    if re.search(r'\d\s*(?:个)?座', zh):
        _require(re.search(motor_language.SEAT[lang], canonical, re.I))
        _require(bool(re.search(r'司机|驾驶员', zh)) ==
                 bool(re.search(motor_language.DRIVER[lang], canonical, re.I)))
    for source, target in zip((r'左舵|左驾|方向盘在左', r'右舵|右驾|方向盘在右'), _STEERING[lang]):
        _require(bool(re.search(source, zh)) == bool(re.search(target, canonical, re.I)))
    # A matching count of negatives does not identify which cost is excluded.
    # Hold mixed positive and negative cost clauses for the original operator.
    if re.search(_NEG['zh'], zh) and re.search('运费|运输费', zh) and re.search('清关|关税', zh):
        raise ValueError(_ERROR)
    # Avoid currency guesses or implicit unit conversions. Fixed phrases above
    # handle the approved price template including inflected currency names.
    _require(not re.search(r'(?<!US)\$|[¥€₮£]|dollar|доллар|دالر|ډالر|دلار|yuan|юан', foreign, re.I))
    _require(not re.search(r'(?<![a-z])(?:AI|assistant|chatgpt|robot)(?![a-z])', foreign, re.I)
             or re.search(r'AI|助手|机器人|人工智能', zh, re.I))
    for name in re.findall(r'[A-Za-z][A-Za-z0-9-]*', source_names):
        _require(re.search(r'(?<![A-Za-z0-9])' + re.escape(name) + r'(?![A-Za-z0-9])', foreign_names))


def translate(text, lang):
    """Return only the verified text. Any uncertainty raises a redacted ValueError."""
    try:
        _require(type(text) is str and type(lang) is str and lang in _LANGS
                 and 0 < len(text) <= 2400 and text.strip() and not _UNSAFE.search(text))
        zh = text.strip()
        if _PLAIN.fullmatch(zh):
            return zh
        _require(_HAN.search(zh))
        foreign = motor_language.trial(zh,"zh-CN",lang) or _literal(zh, lang)
        fixed = foreign is not None
        if not fixed:
            foreign, back = _model(zh, lang)
        _require(type(foreign) is str and 0 < len(foreign) <= 3000
                 and foreign.strip() == foreign and not _UNSAFE.search(foreign)
                 and not _HAN.search(foreign) and any(ch.isalpha() for ch in foreign))
        _require(_NUMBER.findall(zh) == _NUMBER.findall(foreign))
        _require(len(_ASK.findall(zh)) == len(_ASK.findall(foreign)))
        if not fixed:
            _require(not motor_language.changes(zh, back))
            _machine_checks(zh, lang, foreign, back)
        return foreign
    except Exception:
        pass
    raise ValueError(_ERROR)
