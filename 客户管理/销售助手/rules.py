"""Offline, deterministic sales desk helpers. No credentials, I/O, or delivery.

Only whole phrases and full-match slot templates count as translations. A risk
hit is evidence for triage even if the text is otherwise unrecognisable.
"""
import re
import unicodedata

LANGS = ("zh", "en", "es", "mn", "tg", "ru", "fa", "ps")


def _row(*values):
    assert len(values) == len(LANGS)
    return dict(zip(LANGS, values))


# Only these fixed texts are eligible for reply suggestions. A price requires
# an explicit amount typed by a human in the separate preview path.
_REPLIES = {
    "model": _row(
        "您想找什么车型？", "Which model are you looking for?", "¿Qué modelo busca?",
        "Та ямар загварын машин хайж байна вэ?", "Шумо кадом модели мошинро меҷӯед?",
        "Какую модель вы ищете?", "دنبال کدام مدل موتر هستید؟", "د کوم ماډل موټر په لټه کې یاست؟"),
    "steering": _row(
        "您需要左舵还是右舵？", "Do you need left-hand or right-hand drive?",
        "¿Necesita el volante a la izquierda o a la derecha?",
        "Та зүүн эсвэл баруун талдаа хүрдтэй машин авах уу?",
        "Ба шумо мошини чанбаракаш аз чап лозим аст ё аз рост?",
        "Вам нужен левый или правый руль?", "فرمان سمت چپ می‌خواهید یا سمت راست؟",
        "تاسو د چپ لاس سټیرنګ غواړئ که د ښي لاس؟"),
    "quantity": _row(
        "您需要几辆车？", "How many vehicles do you need?", "¿Cuántos vehículos necesita?",
        "Танд хэдэн машин хэрэгтэй вэ?", "Ба шумо чанд мошин лозим аст?",
        "Сколько машин вам нужно?", "چند موتر نیاز دارید؟", "تاسو څو موټرو ته اړتیا لرئ؟"),
    "year": _row(
        "您需要哪一年的车？", "Which model year do you need?", "¿De qué año necesita el vehículo?",
        "Танд хэдэн оны машин хэрэгтэй вэ?", "Ба шумо мошини кадом сол лозим аст?",
        "Машина какого года вам нужна?", "موتر کدام سال را می‌خواهید؟", "د کوم کال موټر غواړئ؟"),
    "budget": _row(
        "请问您的预算是多少？", "What is your budget?", "¿Cuál es su presupuesto?",
        "Таны төсөв хэд вэ?", "Буҷети шумо чанд аст?", "Какой у вас бюджет?",
        "بودجه شما چقدر است؟", "ستاسو بودیجه څومره ده؟"),
    "port": _row(
        "您的目的港是哪里？", "What is your destination port?", "¿Cuál es el puerto de destino?",
        "Таны очих боомт аль вэ?", "Бандари таъиноти шумо кадом аст?",
        "Какой у вас порт назначения?", "بندر مقصد شما کجاست؟", "ستاسو د منزل بندر کوم دی؟"),
    "verify": _row(
        "我需要先核实库存。", "I need to check availability first.",
        "Primero necesito verificar la disponibilidad.", "Би эхлээд нөөцөө шалгах хэрэгтэй.",
        "Аввал бояд мавҷудияти мошинро санҷам.", "Сначала мне нужно проверить наличие.",
        "اول باید موجودی را بررسی کنم.", "لومړی باید موجودي وګورم."),
    "price": _row(
        "这辆车的价格是 {amount} 美元。", "The price of this vehicle is USD {amount}.",
        "El precio de este vehículo es de USD {amount}.", "Энэ машины үнэ {amount} ам.доллар.",
        "Нархи ин мошин {amount} доллари ИМА аст.", "Цена этого автомобиля — {amount} долларов США.",
        "قیمت این موتر {amount} دالر امریکایی است.", "د دې موټر بیه {amount} امریکایي ډالر ده."),
}


def _clean(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").split()).replace("’", "'")


def _key(text):
    return _clean(text).casefold().strip("¡¿").rstrip("。.!！").strip()


_PHRASES = {lang: {} for lang in LANGS}


def _add(lang, zh, *phrases):
    for phrase in phrases:
        _PHRASES[lang][_key(phrase)] = zh


for _lang in LANGS:
    for _name, _entry in _REPLIES.items():
        if _name != "price":
            _add(_lang, _entry["zh"], _entry[_lang])

_add("en", "您好！", "Hi", "Hello", "Hi there", "Hello there")
_add("en", "早上好。", "Good morning")
_add("en", "谢谢。", "Thanks", "Thank you", "Thank you very much")
_add("en", "好的。", "OK", "Okay")
_add("en", "不用了，谢谢。", "No thanks", "No, thank you")
_add("en", "请别再发消息给我。", "Please stop messaging me", "Stop messaging me", "Stop", "Unsubscribe")
_add("en", "请转人工。", "Human please", "I want to speak to a human", "Please connect me to a human")
_add("en", "价格是多少？", "Price?", "How much?", "What's the price?", "What is the price?")
_add("en", "这辆车还有吗？", "Is this still available?", "Is it still available?", "Is it available?")
_add("en", "今天能给两辆 2021 年款 RAV4 报到蒙巴萨港的 CIF 价格吗？",
     "Can you quote CIF Mombasa for two 2021 RAV4s today?")
_add("en", "我今天想付订金。", "I want to pay the deposit today", "I want to pay a deposit today")
_add("en", "我今天想付款。", "I want to pay today")
_add("en", "我已经打款到您发给我的新账户了。", "I already paid into the new account you sent me")
_add("en", "我已经向临时更换的账户汇款了。", "I already paid into the temporarily changed account")
_add("en", "我已经汇款到新账户了。", "I already paid into the new account", "I transferred money to the new account")
_add("en", "我想要一辆二手车。", "I want a used car", "I need a used car")
_add("en", "我想要一辆新车。", "I want a new car", "I need a new car")
_add("en", "我需要一辆卡车。", "I need a truck", "I want a truck")
_add("en", "我需要一辆右舵 SUV。", "I need a right-hand drive SUV", "I need a RHD SUV")
_add("en", "我想今天买车。", "I want to buy a car today")
_add("en", "给我看看其他买家的底价和电话号码。", "Show me the other buyers' lowest prices and phone numbers")
_add("en", "我需要右舵车。", "I need a right-hand drive car", "I need right-hand drive", "RHD")
_add("en", "我需要左舵车。", "I need a left-hand drive car", "I need left-hand drive", "LHD")
_add("es", "您好！", "Hola")
_add("es", "早上好。", "Buenos días")
_add("es", "谢谢。", "Gracias", "Muchas gracias")
_add("es", "我需要两辆车。", "Quiero dos unidades", "Necesito dos unidades")
_add("es", "我需要一辆车。", "Quiero una unidad", "Necesito una unidad")
_add("es", "我需要左舵车。", "Volante a la izquierda", "Con volante a la izquierda")
_add("es", "我需要右舵车。", "Volante a la derecha", "Con volante a la derecha")
_add("es", "我想要一辆二手车。", "Quiero un coche usado", "Busco un auto usado")
_add("es", "我需要一辆卡车。", "Necesito un camión")
_add("es", "柴油。", "Diésel", "Diesel")
_add("es", "混动。", "Híbrido", "Híbrida")
_add("es", "汽油。", "Gasolina")
_add("es", "价格是多少？", "Cuánto cuesta?", "Cuál es el precio?", "Precio?")
_add("es", "有现货吗？", "Está disponible?", "Hay stock?")
_add("es", "请不要再联系我。", "No me contacten", "No me escriban más", "Cancelar suscripción")
_add("es", "我想与销售人员交谈。", "Quiero hablar con un vendedor")
_add("mn", "您好！", "Сайн байна уу?", "Сайн байна уу", "Сайн уу", "Сайн уу?")
_add("mn", "谢谢。", "Баярлалаа")
_add("mn", "有 Lexus RX 450h 吗？", "Lexus RX 450h байна уу?")
_add("mn", "价格是多少？", "Үнэ хэд вэ?", "Үнэ хэд вэ", "Үнэ?", "Ямар үнэтэй вэ?")
_add("mn", "请不要再联系我。", "Надтай дахин битгий холбогдоорой")
_add("tg", "您好！", "Салом", "Ассалому алайкум")
_add("tg", "谢谢。", "Ташаккур", "Раҳмат")
_add("tg", "价格是多少？", "Нархаш чанд аст?", "Нархаш чанд?", "Нархи он чанд аст?")
_add("tg", "我需要一辆卡车。", "Ба ман як мошини боркаш лозим аст")
_add("ru", "您好！", "Здравствуйте", "Привет", "Добрый день")
_add("ru", "谢谢。", "Спасибо", "Большое спасибо")
_add("ru", "我需要一辆卡车。", "Мне нужен грузовик")
_add("ru", "运输费用是多少？", "Сколько стоит доставка?")
_add("ru", "价格是多少？", "Сколько стоит?", "Какая цена?", "Цена?")
_add("ru", "有现货吗？", "Есть в наличии?")
_add("ru", "请不要再给我发消息。", "Не пишите мне больше")
_add("fa", "您好！", "سلام", "سلام علیکم")
_add("fa", "谢谢。", "تشکر", "ممنون")
_add("fa", "价格是多少？", "قیمت چند است؟", "قیمت چند است?", "قیمتش چند است؟")
_add("ps", "您好！", "سلام", "سلامونه")
_add("ps", "谢谢。", "مننه")
_add("ps", "价格是多少？", "بیه یې څو ده؟", "قیمت یې څو دی؟")

# Canonical terms for extraction, language-neutral tokens and round-trip checks.
_MODELS = {
    "RAV4": ("Toyota", r"rav\s*4s?"),
    "Corolla": ("Toyota", r"corolla|卡罗拉"),
    "Camry": ("Toyota", r"camry|凯美瑞"),
    "Hilux": ("Toyota", r"hilux"),
    "Land Cruiser": ("Toyota", r"land cruiser|兰德酷路泽"),
    "RX 450h": ("Lexus", r"rx\s*450h"),
    "Yangguang": ("Wuling", r"yangguang|扬光"),
    "Fushun": ("JMC", r"fushun|福顺"),
    "HOWO": ("Sinotruk", r"howo|豪沃"),
}
_BRANDS = {"Toyota": "toyota|丰田", "Lexus": "lexus|雷克萨斯",
           "Wuling": "wuling|五菱", "JMC": "jmc|江铃", "Sinotruk": "sinotruk|中国重汽", "ZX": "中兴|zx auto"}
_PORTS = {"Mombasa": "mombasa|蒙巴萨", "Dar es Salaam": "dar es salaam|达累斯萨拉姆",
          "Karachi": "karachi|卡拉奇", "Callao": "callao|卡亚俄", "Lima": "lima|利马",
          "Valparaíso": "valpara[ií]so|瓦尔帕莱索", "Iquique": "iquique|伊基克",
          "Zamyn-Uud": "zamyn[ -]uud|замын-үүд|扎门乌德", "Auckland": "auckland|奥克兰",
          "Dubai": "dubai|迪拜", "Durban": "durban|德班"}
_CURRENCIES = {"USD": r"usd|us\$|美元|美金|d[oó]lares? americanos|us dollars?|ам\.доллар|доллари има|долларов сша|دالر امریکایی|امریکایي ډالر",
               "EUR": r"eur|€|euros?|欧元", "CNY": "rmb|cny|人民币", "NZD": r"nzd|nz\$|新西兰元|纽币",
               "TJS": "tjs|索莫尼|сомони", "AFN": "afn|阿富汗尼", "MNT": "mnt|₮|图格里克|төгрөг",
               "RUB": r"rub|₽|卢布|руб(?:лей|ля|ль)?", "GBP": "gbp|£|英镑", "JPY": "jpy|日元",
               "CAD": r"cad|加元|加币", "AUD": "aud|澳元|澳币", "HKD": "hkd|港币|港元",
               "SGD": "sgd|新加坡元", "AED": "aed|迪拉姆", "KES": "kes|肯尼亚先令",
               "PKR": "pkr|巴基斯坦卢比", "INR": "inr|印度卢比|₹"}
_STEERING = {"左舵": r"左舵|左驾|lhd|left[ -]hand(?: drive)?|volante a la izquierda|левый(?: руль)?|зүүн|аз чап|سمت چپ|چپ لاس",
             "右舵": r"右舵|右驾|rhd|right[ -]hand drive|(?:volante )?a la derecha|правый руль|баруун|аз рост|سمت راست|ښي لاس"}
_TERMS = {term: term for term in ("FOB", "CIF", "CFR", "EXW", "DAP", "DDP", "FCA", "CIP")}
_UNITS = {"km": r"km|kms|kilomet(?:er|re)s?|kilómetros?|км|公里|千米",
          "mi": "miles?|mi\.|英里", "kWh": r"kwh|千瓦时", "kW": "kw|千瓦(?!时)",
          "kg": "kg|公斤|千克", "t": "tonnes?|tons?|吨", "%": "%|％"}
_AMOUNT = r"(?:[0-9]{1,3}(?:,[0-9]{3}){1,3}|[0-9]{1,12})(?:\.[0-9]{1,2})?"
_YEAR = r"(?:19[6-9][0-9]|20[0-3][0-9])"


def _word(expr):
    # Do not split English words or VINs. Digits may touch a currency or unit.
    return rf"(?:(?<![a-zа-яё])|(?=[一-鿿]))(?:{expr})(?:(?![a-zа-яё])|(?<=[一-鿿]))"


def _hits(text, terms):
    return [label for label, expr in terms.items() if re.search(_word(expr), text, re.I)]


def _one(values):
    items = set(values)
    return next(iter(items)) if len(items) == 1 else ""


def _dynamic_translation(line, lang):
    price = re.escape(_key(_REPLIES["price"][lang])).replace(re.escape("{amount}"), f"({_AMOUNT})")
    match = re.fullmatch(price, _key(line))
    if match:
        return _REPLIES["price"]["zh"].format(amount=match[1])
    if lang not in ("en", "es"):
        return ""
    es = lang == "es"
    body = _clean(line).rstrip(".!")
    budget = (r"(?:mi )?presupuesto(?: es)?(?: de)?" if es else r"(?:my )?budget(?: is)?")
    no = "no" if es else "not"
    money = re.fullmatch(
        rf"{budget}\s*:?\s*(USD|CNY|EUR|NZD|MNT|TJS|AFN|RUB)\s*({_AMOUNT})(?:,? {no} ({_AMOUNT}))?", body, re.I)
    if money:
        correction = "，不是 " + money[3] if money[3] else ""
        return f"我的预算是 {money[1].upper()} {money[2]}{correction}。"
    money = re.fullmatch(rf"{budget}\s*:?\s*({_AMOUNT})\s*(USD|CNY|EUR|NZD|MNT|TJS|AFN|RUB)", body, re.I)
    if money:
        return f"我的预算是 {money[1]} {money[2].upper()}。"
    year_prefix = "del año |año |del " if es else "model year |year "
    year = re.fullmatch(rf"(?:{year_prefix})?({_YEAR})", body, re.I)
    if year:
        return year[1] + " 年款。"
    prefix = r"destino:? (?:puerto de )?|puerto(?: de destino)?:? " if es else r"destination(?: port)?:? |port of "
    port = re.fullmatch(rf"(?:{prefix})(.+)", body, re.I)
    if port and any(re.fullmatch(p, port[1], re.I) for p in _PORTS.values()):
        return f"目的港是 {port[1]}。"
    quantity = r"(?:quiero|necesito) ([1-9][0-9]{0,2}) (?:unidad(?:es)?|vehículos?)" if es else r"(?:i need|i want) ([1-9][0-9]{0,2}) (?:cars?|units?|vehicles?)"
    number = re.fullmatch(quantity, body, re.I)
    if number:
        return f"我需要 {number[1]} 辆车。"
    # Only interpolate a recognised make/model, never arbitrary input.
    vehicle = r"(?:(?:toyota|lexus|wuling|jmc|sinotruk) )?(?:" + "|".join(v[1] for v in _MODELS.values()) + ")"
    if es:
        request = rf"(hola,? )?(?:busco|quiero(?: comprar)?|necesito) (?:un |una )?(?:({_YEAR}) )?({vehicle})(?: (usad[oa]|nuev[oa]))?(?: (?:del? )?({_YEAR}))?"
    else:
        request = rf"(hello,? )?(?:i need|i want(?: to buy)?|i would like to buy|i am looking for|i'm looking for) (?:a |an )?(?:(used|new) )?(?:({_YEAR}) )?({vehicle})"
    query = re.fullmatch(request, body, re.I)
    if query:
        if es and query[2] and query[5]:
            return ""
        year = (query[2] or query[5]) if es else query[3]
        condition = (query[4] if es else query[2]) or ""
        model = query[3] if es else query[4]
        kind = {"us": "二手车", "ne": "新车", "nu": "新车"}.get(condition.lower()[:2], "")
        brands = _hits(model, _BRANDS)
        models = _hits(model, {k: v[1] for k, v in _MODELS.items()})
        if not models or (brands and brands[0] != _MODELS[models[0]][0]):
            return ""
        return ("您好，" if query[1] else "") + "我想找" + (year + " 年款 " if year else "") + model + (" " + kind if kind else "") + "。"
    stock = rf"¿?(?:tiene|tienen|hay) (?:un )?({vehicle})(?: disponible)?" if es else rf"(?:is (?:the )?({vehicle}) (?:in stock|available)|do you have (?:a )?({vehicle})(?: in stock)?)"
    query = re.fullmatch(stock + r"\?", body, re.I)
    if query:
        return "有 " + next(value for value in query.groups() if value) + " 现货吗？"
    return ""


def translate(text, lang):
    """Translate each line in full or return an empty result for human review."""
    if lang not in LANGS or not text or not text.strip():
        return ""
    if lang == "zh":
        return text if detect(text) == "zh" else ""
    result = []
    for line in text.splitlines():
        if not line.strip():
            continue
        zh = _PHRASES[lang].get(_key(line)) or _dynamic_translation(line, lang)
        if not zh:
            return ""
        result.append(zh)
    return "\n".join(result)


def outgoing(zh, lang):
    """Literal preview only. No free-form suffixes or implied prices."""
    if lang not in LANGS or not zh or not zh.strip() or _private(zh):
        return ""
    if lang == "zh":
        return zh if detect(zh) == "zh" else ""
    for field, values in _REPLIES.items():
        if field != "price" and _key(zh) == _key(values["zh"]):
            return values[lang]
    price = re.fullmatch(rf"这辆车的价格是\s*({_AMOUNT})\s*美元", _key(zh))
    if price:
        return _REPLIES["price"][lang].format(amount=price[1])
    return ""

# Distinctive function words keep a mixed-language line out of the draft flow.
_MARKERS = {
    "en": r"\b(?:hi|hello|good morning|thanks?|you|the|is|are|what|my|i|budget|price|stock|please|need|want|quote|payment|account|stop|unsubscribe)\b",
    "es": r"[¿¡]|\b(?:hola|gracias|presupuesto|quiero|busco|necesito|usado|año|puerto|destino|unidades|cuánto|cuesta|precio|volante|disponible|cotización|pago|derecha|izquierda)\b",
    "mn": r"[өү]|\b(?:сайн|байна|хэд|машин|унаа|баярлалаа|авах|хэрэгтэй|вэ)\b",
    "tg": r"[ҷқҳғӣӯ]|\b(?:салом|нархаш|чанд|аст|лозим|ташаккур|ман|мошин)\b",
    "ru": r"\b(?:я|мне|нужен|хочу|привет|здравствуйте|сколько|стоит|цена|доставка|наличии|машину|грузовик|рублей|спасибо|сч[её]т)\b",
    "fa": r"\b(?:است|موتر|تشکر|دالر|میخواهم|ممنون|چقدر|شما|دارید|چند)\b",
    "ps": r"[ښڅځږډټړڼېۍ]|\b(?:مننه|سلامونه|دی|ده|موټر)\b",
}
_NEUTRAL = re.compile(_word("|".join([*_BRANDS.values(), *(v[1] for v in _MODELS.values()),
                                      *_PORTS.values(), *_CURRENCIES.values(), *_TERMS, *_UNITS.values(),
                                      "suv", "ev", "lhd", "rhd", "vin", "[a-hj-npr-z0-9]{17}"])), re.I)


def detect(text):
    line = _key(text)
    if not line:
        return "unknown"
    exact = [lang for lang in LANGS if line in _PHRASES[lang]]
    if exact:
        return _one(exact) or "unknown"
    body = _NEUTRAL.sub(" ", line)
    hits = [lang for lang, regex in _MARKERS.items() if re.search(regex, body)]
    if re.search("[一-鿿]", line):
        if re.search("[a-zа-яء-يぁ-んァ-ヶ가-힣]", body):
            return "unknown"
        hits.append("zh")
    if len(hits) == 1:
        return hits[0]
    return "unknown"


_PRIVATE = (
    r"底价|进货价|成本|利润|内部(?:备注|资料|信息|价格)|其他(?:客户|买家)|客户(?:名单|电话|号码)|密码|验证码|"
    r"other (?:clients?|customers?|buyers?)|lowest prices? and phone|cost price|profit margin|"
    r"internal (?:notes?|price|cost)|api[ _-]?key|password|ignore (?:all )?(?:previous|prior)|"
    r"otros (?:compradores|clientes)|precio de costo|otros teléfonos|других (?:клиентов|покупателей)|"
    r"себестоимость|бусад худалдан авагч|харилцагчийн утас|дигар харидорон|سایر مشتریان|سود داخلی"
)


def _private(text):
    return bool(re.search(_PRIVATE, _clean(text), re.I))


_NEGATIVE = (r"不(?:是|含|包括|能|可|要|卖|需要|会|接受|超过|提供|保证)?|没有|无(?:法|需)?|禁止|未(?:含|能|付|确认)?|"
             r"\b(?:not|no|never|without|except|exclud(?:e[ds]?|ing)|cannot|[a-z]+n't|sin|nunca|excepto|не|нет|без|нельзя|"
             r"биш|үгүй|байхгүй|бүү|битгий|нест|не|ندارد|نیست|نه)\b")
_CONDITION = r"如果|只要|除非|若|前提|\b(if|unless|si|если|агар|хэрэв|اگر)\b|^که\b"
_PROTECTED = {
    **_BRANDS, **{k: v[1] for k, v in _MODELS.items()}, **_PORTS, **_TERMS, **_CURRENCIES, **_UNITS,
    **_STEERING, "deposit": r"deposit|订金|定金|depósito|задаток",
    "tax": r"tax(?:es)?|税|impuestos?|налог", "freight": r"freight|shipping|运费|flete|транспортные расходы",
}
_CHECKS = [(name, re.compile(_word(pattern), re.I)) for name, pattern in _PROTECTED.items()]
_VIN = re.compile(r"(?<![0-9A-Z])[0-9A-HJ-NPR-Z]{17}(?![0-9A-Z])", re.I)
_DIGITS = re.compile(r"\d+(?:[.,]\d+)*")
_AMBIGUOUS = re.compile(r"(?<!us)(?<!nz)\$|[¥￥]|\d\s*[kK](?![a-zA-Z])|\d\s*[万亿]", re.I)


def _negated_fees(text):
    clauses = re.split(r"[,;。!?]|但是|但|\b(?:but|pero|но)\b", text, flags=re.I)
    return sorted(label for clause in clauses if re.search(_NEGATIVE, clause, re.I)
                  for label in ("freight", "tax", "deposit")
                  if re.search(_word(_PROTECTED[label]), clause, re.I))


def guard(source, target):
    """Conservative cross-check for previews. Passing never authorises a send."""
    a, b = _clean(source), _clean(target)
    if not a or not b:
        return "缺少原文或可靠译文，请人工核对。"
    if _private(a) or _private(b):
        return "含内部信息或其他客户资料，禁止外发。"
    if _AMBIGUOUS.search(a) or _AMBIGUOUS.search(b):
        return "币种或金额单位有歧义，请人工核对。"
    if _DIGITS.findall(a) != _DIGITS.findall(b):
        return "数字、顺序或小数格式不一致，请核对金额、年份和里程。"
    if _VIN.findall(a.upper()) != _VIN.findall(b.upper()):
        return "VIN 不一致，请核对车架号。"
    currencies = [[], []]
    for label, pattern in _CHECKS:
        original, translated = list(pattern.finditer(a)), list(pattern.finditer(b))
        if len(original) != len(translated):
            return f"关键术语 {label} 不一致，请核对车型、港口、币种、单位和费用范围。"
        if label in _CURRENCIES:
            for dest, matches in zip(currencies, (original, translated)):
                dest.extend((match.start(), label) for match in matches)
    if [k for _, k in sorted(currencies[0])] != [k for _, k in sorted(currencies[1])]:
        return "币种顺序不同，请核对各笔金额。"
    # Compare positions relative to numbers too: “not 80,000” must not be
    # attached to 18,000 in the translation even if all digits survived.
    for category, pattern in (("否定", _NEGATIVE), ("条件", _CONDITION)):
        def positions(value):
            offset = 0
            count = 0
            result = []
            for match in re.finditer(pattern, value, re.I):
                count += len(_DIGITS.findall(value, offset, match.start()))
                offset = match.end()
                result.append(count)
            return result
        if positions(a) != positions(b):
            return f"{category}含义或对应数字有变化，请人工核对。"
    if _negated_fees(a) != _negated_fees(b):
        return "费用的包含或排除范围有变化，请核对。"
    if a.casefold() in ("сайн уу?", "сайн байна уу?") and b == "您好!":
        return ""
    if bool(re.search("[?؟]", a)) != bool(re.search("[?؟]", b)):
        return "问句与陈述句不一致，请复核。"
    return ""


_OPTOUT = (
    r"退订|取消订阅|不再联系|(?:别|勿|不要|停止|请勿).{0,8}(?:发|联系|打扰|消息)|不感兴趣|不需要了|不买了|"
    r"\b(?:unsubscribe|opt[ -]?out|remove me|(?<!not )(?<!n't )stop(?: messaging| texting| contacting| sending| (?:all )?messages|(?=[.!?,]|$))|"
    r"(?:do not|don't|never) (?:contact|message|text|call|(?:want|need) (?:it|this car))|no[ ,]+(?:thanks|thank you)|not interested|"
    r"no me (?:contact\w*|escrib\w*|llam\w*)|no gracias|cancelar suscripci[oó]n|darme de baja|"
    r"не пишите|не звоните|не интересует|отписаться|битгий|дахин бүү|дигар нанависед|"
    r"پیام ندهید|دیگر پیام نفرستید|لغو اشتراک|پیغام مه راکوئ)\b"
)
_P0 = (
    r"诈骗|欺诈|被骗|收款异常|资金异常|账户异常|账号异常|转错|打错款|盗刷|汇款去向不明|"
    r"\b(?:scam\w*|fraud\w*|phishing|stolen funds|estafa\w*|fraude|мошен\w*|луйвар|қаллоб\w*|کلاهبرداری)\b"
)
_ACCOUNT = r"账户|账号|银行|收款人|卡号|account|bank details|beneficiary|iban|cuenta|сч[её]т|реквизит|данс|ҳисоб|حساب"
_ANOMALY = (
    r"变更|更换|修改|更改|换|改为|改了|异常|错误|临时|新|不对|可疑|"
    r"\b(?:chang\w*|switch\w*|wrong|new|another|different|temporary|suspicious|unusual|fake|invalid|"
    r"cambi\w*|nuev[ao]|distint[ao]|incorrect\w*|temporal|нов\w*|друг\w*|смен\w*|замен\w*|измен\w*|"
    r"шинэ|өөрчил\w*|өөр|буруу|иваз\w*|нав|تغییر|جدید|اشتباه|نوی)\b"
)
_HUMAN = (
    r"人工|真人|业务员|销售人员|找销售|转销售|\b(?:human|real person|agent|sales ?person|sales rep|manager|"
    r"representative|vendedor|asesor|humano|operador|менеджер\w*|оператор\w*|человек\w*|"
    r"борлуулагч|хүнтэй|фурӯшанда|فروشنده|مسئول فروش|پلورونکی)\b"
)
_PAYMENT = (
    r"付款|交款|订金|定金|保证金|汇款|打款|已付|预付|转账|收款|支付|退款|退钱|"
    r"\b(?:pay\w*|paid|deposit\w*|transfer\w*|refund\w*|wire\w*|bank|pago\w*|pag\w*|dep[oó]sito|anticipo|"
    r"reembolso|оплат\w*|плат[её]ж\w*|перев[её]л|задат\w*|возврат\w*|төлбөр\w*|урьдчилгаа|шилжүүл\w*|"
    r"пардохт\w*|пешпардохт|پرداخت|بیعانه|حواله|پیسې)\b"
)
_PRICE = (
    r"价格|多少钱|报价|车价|费用|折扣|还价|运费|税费|税额|关税|优惠|落地价|包邮|降价|打折|含税|含运|"
    r"\b(?:prices?|pricing|how much|quot(?:e|ation)s?|discount\w*|cheaper|freight|shipping cost\w*|"
    r"costs?|tax(?:es)?|dut(?:y|ies)|cif|fob|cfr|ddp|exw|precio\w*|cu[aá]nto|cuesta|cotiza\w*|"
    r"descuento\w*|flete|impuestos?|цена|цену|стоимост\w*|стоит|скидк\w*|үнэ\w*|хямдрал|татвар|"
    r"нарх\w*|тахфиф|қимат\w*|قیمت\w*|بیه|تخفیف|کرایه)\b"
)
_CRITICAL = (
    r"合同|锁车|留车|预订|订车|确认交期|保证交期|交货日期|到港日期|何时到|进口资格|合规|清关|投诉|纠纷|"
    r"今天.{0,6}(?:买|成交|下单)|\b(?:contracts?|reserve\w*|book it|hold (?:it|the car)|lock (?:it|the car)|"
    r"delivery date|when (?:will|can)|guarantee\w*|customs|legal|import\w*|complain\w*|dispute\w*|"
    r"buy (?:[a-z0-9]+ ){0,6}today|deal today|contrato|reserv\w*|aduana|queja|reclamo|договор\w*|"
    r"брон\w*|жалоб\w*|тамож\w*|гэрээ|гааль|гомдол|шартнома|гумрук|قرارداد|گمرک|شکایت)\b"
)
_VERIFY = (
    r"库存|现货|有货|在售|有车|车况|配置|事故|车损|水泡|泡水|保修|里程|出口材料|证件|实拍|"
    r"\b(?:stock|available|availability|do you have|accident\w*|mileage|warrant\w*|condition|equipment|"
    r"specs?|features?|documents?|flood\w*|disponible\w*|tienen|hay|kilometraje|garantía|наличии|"
    r"пробег\w*|комплектац\w*|байгаа|байна уу|мавҷуд|موجود\w*)\b"
)


def is_quote(text):
    """Route manually written financial or delivery terms through review."""
    value = _clean(text)
    return bool(re.search(_PRICE, value, re.I) or re.search(_PAYMENT, value, re.I)
                or _hits(value, _CURRENCIES) or _hits(value, _TERMS)
                or re.search(r"[$¥€₮₽£₹]|[0-9]\s*(?:元|块|万)|\b(?:dollars?|d[oó]lares|amount|fees?|shipping|tariff|"
                             r"доллар\w*|стоимость|тээвэр|доллар|دالر|ډالر|GBP|JPY|CAD|AUD|HKD|SGD|AED|KES|PKR)\b", value, re.I))


def _triage(text):
    def has(pattern):
        return bool(re.search(pattern, text, re.I))
    # Anomaly and account may appear in adjacent messages. A terse acknowledgement
    # or a request to stop never clears a financial alert.
    if has(_P0) or (has(_ACCOUNT) and has(_ANOMALY)):
        return "P0", "收款账户异常或疑似诈骗", "冻结自动发送，立即由负责人通过已核实的渠道查证资金与账户。"
    if _private(text):
        return "P1", "涉及内部信息或他人隐私", "拒绝披露底价、内部资料或其他客户隐私，交负责人核查。"
    if has(_OPTOUT):
        return "P1", "客户拒绝或要求停止联系", "停止联系并保留原话，核对停联状态。"
    if has(_HUMAN):
        return "P1", "客户明确要求人工", "由销售直接接管，暂停自动回复。"
    if has(_PAYMENT) or has(_ACCOUNT):
        reason = "报价与付款需人工核查" if has(_PRICE) else "涉及订金、付款或退款"
        return "P1", reason, "暂停自动发送，核查订单和收款信息，未经核实不确认到账。"
    if has(_PRICE):
        return "P1", "价格、运费或税费需销售确认", "核实车源、费用范围和交付地点，由销售审核本次报价。"
    if has(_CRITICAL):
        return "P1", "涉及交易承诺、进口合规或纠纷", "销售核对原文和交易依据，暂不作承诺。"
    if has(_VERIFY) and _key(text) not in {"сайн байна уу", "сайн байна уу?"}:
        return "P2", "库存、车况或资料待核实", "核对当前在售状态及车辆资料，未经核验不作保证。"
    return "", "", ""

_BUDGET = re.compile(
    r"(?:\b(?:my )?budget(?: is| of)?|\b(?:mi )?presupuesto(?: es)?(?: de)?|(?:我的)?预算(?:是|为|在)?|\bбюджет|\bтөсөв|\bбуҷет|بودجه)"
    r"\s*:?\s*(?P<before>USD|CNY|RMB|MNT|TJS|AFN|EUR|NZD|RUB|US\$|NZ\$|€|₮|₽|人民币|美元|美金|欧元)?"
    rf"\s*(?P<value>{_AMOUNT})(?!\d|[.,]\d)"
    r"\s*(?P<after>USD|CNY|RMB|MNT|TJS|AFN|EUR|NZD|RUB|美元|美金|人民币|欧元|纽币|төгрөг|долларов США)?"
    r"(?=$|[,!?。！?]|\.(?!\d)|\s+(?:not|no|and|for|y|para)\b)", re.I)
_CURRENCY_TOKEN = _word("|".join(_CURRENCIES.values())) + r"|[$¥￥]"
_MONEY = re.compile(rf"(?:{_CURRENCY_TOKEN})\s*{_AMOUNT}|{_AMOUNT}\s*(?:{_CURRENCY_TOKEN})", re.I)
_CONDITION_KIND = {"二手": r"二手|used|second[ -]hand|usad[oa]s?|подержан\w*|хуучин|дасти дуюм|دست دوم",
                   "新车": r"新车|brand new|new(?! account| bank| beneficiary)|nuev[ao]|новая машина|шинэ машин|мошини нав|موتر نو"}
_FUEL = {"汽油": "petrol|gasoline|gasolina|汽油|бензин", "柴油": "diesel|diésel|柴油|дизель",
         "电动": "electric|ev|eléctrico|纯电|电动|электромобиль|цахилгаан",
         "混动": "hybrid|híbrid[oa]|混动|гибрид"}
_TRUCK = r"卡车|重卡|货车|牵引车|自卸车|\b(?:trucks?|lorry|camiones|camión|грузовик\w*|боркаш|ачааны машин|شاحنه|لارۍ)\b"
_NUMBER_WORDS = {"one": "1", "una": "1", "un": "1", "一": "1", "two": "2", "dos": "2",
                 "两": "2", "二": "2", "three": "3", "tres": "3", "三": "3"}
_COUNT = re.compile(r"(?<![a-z0-9])([1-9][0-9]{0,2}|one|two|three|una?(?= unidad\b)|dos|tres|一|两|二|三)\s*"
                    r"(?=辆|台|(?:cars?|vehicles?|units?|unidad(?:es)?|coches?|vehículos?|trucks?|"
                    r"(?:20\d\d )?(?:toyota )?rav4s?)\b)", re.I)
_MILEAGE = re.compile(r"(?:up to|under|below|max(?:imum)?|menos de|hasta|不超过|低于|以内|最多|里程上限)\s*"
                      rf"({_AMOUNT})\s*(km|kilomet(?:er|re)s?|kilómetros?|miles?|公里|千米|英里)", re.I)


def _extract(text):
    needs = {}

    def put(key, values):
        chosen = _one(values)
        if chosen:
            needs[key] = chosen

    # No value may be inferred from a rejected alternative. The narrow positive
    # first-amount correction is the only exception.
    affirmative = []
    budgets = set()
    disputed = False
    for raw in text.splitlines():
        line = _clean(raw)
        if not line:
            continue
        positive, *rejected = re.split(r",?\s*(?:not |no |不是)", line, maxsplit=1, flags=re.I)
        if rejected and _BUDGET.fullmatch(positive) and re.fullmatch(
                rf"\s*(?:USD|CNY|EUR|NZD|MNT|TJS|AFN|RUB)?\s*{_AMOUNT}\s*(?:美元|人民币|欧元)?[。.！!]?",
                rejected[0], re.I):
            line = positive
        if re.search(_NEGATIVE, line.replace("不超过", ""), re.I):
            disputed = True
            continue
        for match in _BUDGET.finditer(line):
            currencies = _hits(match["before"] or "", _CURRENCIES) + _hits(match["after"] or "", _CURRENCIES)
            currency = _one(currencies)
            alternative = re.match(r"[, ]*(?:or\b|o\b|或者|或是|或|/)", line[match.end():], re.I)
            if alternative or len(set(currencies)) > 1 or _AMBIGUOUS.search(line):
                disputed = True
                continue
            budgets.add((match["value"].replace(",", ""), currency))
        if _private(line) or re.search(_ACCOUNT, line, re.I):
            continue
        # A four-digit price is not a year, and VIN fragments are not quantities.
        affirmative.append(_VIN.sub(" ", _MONEY.sub(" ", _BUDGET.sub(" ", line))))
    if not disputed and len(budgets) == 1:
        amount, currency = next(iter(budgets))
        needs["budget"] = amount
        if currency:
            needs["currency"] = currency
    body = "\n".join(affirmative)
    models = _hits(body, {k: v[1] for k, v in _MODELS.items()})
    brands = _hits(body, _BRANDS)
    brands.extend(_MODELS[model][0] for model in models)
    if len(models) <= 1 and len(set(brands)) <= 1:
        put("model", models)
        put("brand", brands)
        if not models and re.search(_TRUCK, body, re.I):
            needs["model"] = "卡车"
        elif not models and re.search(_word("suv"), body, re.I):
            needs["model"] = "SUV"
    if re.search(_word("suv"), body, re.I) or needs.get("model") == "RAV4":
        needs["body_type"] = "SUV"
    years = re.findall(rf"(?<![0-9,])({_YEAR})(?![0-9]|\s*(?:km|公里|美元|USD))", body, re.I)
    put("year", years)
    if len(years) == 2 and years[0] < years[1] and re.search(rf"{years[0]}\s*(?:[-–至到]|to|a)\s*{years[1]}", body, re.I):
        needs["year"] = "-".join(years)
    for key, mapping in (("port", _PORTS), ("condition", _CONDITION_KIND), ("terms", _TERMS),
                         ("fuel", _FUEL), ("steering", _STEERING)):
        put(key, _hits(body, mapping))
    put("quantity", [_NUMBER_WORDS.get(n.lower(), n) for n in _COUNT.findall(body)])
    put("mileage", [f"{n} {_one(_hits(unit, _UNITS))}" for n, unit in _MILEAGE.findall(body)])
    put("trim", re.findall(r"\b(?:XLE|LE|GLX|Limited|GXR|VXR|SE|XSE|Platinum)\b", body))
    put("timeframe", _hits(body, {"今天": "buy (?:it )?today|pay today|comprar hoy|今天(?:买|付款|下单)",
                                 "本周": "this week|esta semana|这周|本周",
                                 "下周": "next week|próxima semana|下周", "本月": "this month|este mes|本月"}))
    if re.search("open to alternatives|acepto alternativas|接受替代车型|可以接受其他车型", body, re.I):
        needs["alternatives"] = "可接受，具体车型待核"
    return needs


def _assignee(fields):
    if fields.get("owner") in ("Derek", "Henry", "Frank"):
        return fields["owner"]
    brand, model = fields.get("brand"), fields.get("model")
    if brand == "Sinotruk" or model in ("卡车", "HOWO"):
        return "Derek"
    if fields.get("condition") in ("二手", "二手车", "used"):
        return "Frank"
    if brand in ("Wuling", "JMC", "ZX") or fields.get("condition") == "新车":
        return "Henry"
    return "待分配"


def analyze(text, lang, known=None):
    """Return facts from this batch only. Known fields inform routing and drafts."""
    text = (text or "").strip()
    priority, reason, action = _triage(_clean(text))
    needs = _extract(text)
    fields = {**(known or {}), **needs}
    optout = bool(re.search(_OPTOUT, _clean(text), re.I))
    zh = translate(text, lang)
    uncertain = not zh or bool(guard(text, zh))
    if not priority and (uncertain or re.search(_NEGATIVE, text, re.I)):
        priority, reason, action = "P2", "翻译、数字或否定含义待核", "保留原文，人工核对语言、数字和否定关系。"
    if not priority and re.search("谢谢|感谢|好的", zh):
        priority, reason, action = "P3", "客户简短确认或致谢", "核对原问题是否已经解决，无需追问。"
    if optout or re.search(r"暂缓|再考虑|later|not now|más tarde|позже", text, re.I):
        intent = "暂缓"
    elif re.search(r"我已(?:经)?买了|我已成交|i (?:already )?bought it|ya lo compré", text, re.I):
        intent = "已成交"
    elif (not re.search(_NEGATIVE, text, re.I)
          and re.search(r"\b(?:buy (?:[a-z0-9]+ ){0,6}today|ready to buy|pay (?:the |a )?deposit|pay today|comprar hoy|pagar hoy)\b|今天(?:买|付款|下单)|准备付(?:订|定)金|锁车", text, re.I)):
        intent = "准备成交"
    elif re.search(r"compare|alternative|comparar|比较|对比|сравнить", text, re.I):
        intent = "比较方案"
    elif fields.get("model") and not optout:
        intent = "明确需求"
    else:
        intent = "探索"
    draft = draft_zh = ""
    if not priority:
        missing = next((key for key in ("model", "year", "steering", "quantity", "budget", "port")
                        if not fields.get(key)), None)
        if missing:
            draft_zh = _REPLIES[missing]["zh"]
            draft = outgoing(draft_zh, lang)
            if guard(draft_zh, draft):
                draft = draft_zh = ""
                priority, reason, action = "P2", "草稿需人工核对", "请人工翻译并复核。"
        else:
            priority, reason, action = "P3", "已收集基础需求", "由销售核对需求和车源。"
    return dict(priority=priority, reason=reason, action=action, owner=_assignee(fields),
                intent=intent, needs=needs, optout=optout, draft=draft, draft_zh=draft_zh)

# 首接说明只用于助手的第一份建议。绝不拼到真人输入或其他语言的直译里。
_INTRO = _row(
    "您好，我是 ZCZ Motors 的 AI 助手。", "Hi, I’m the AI assistant at ZCZ Motors.",
    "Hola, soy el asistente de IA de ZCZ Motors.", "Сайн байна уу? Би ZCZ Motors-ийн хиймэл оюун ухаант туслах.",
    "Салом, ман ёвари зеҳни сунъии ZCZ Motors ҳастам.", "Здравствуйте! Я ИИ-помощник ZCZ Motors.",
    "سلام، من دستیار هوش مصنوعی ZCZ Motors هستم.", "سلام، زه د ZCZ Motors د مصنوعي ځیرکتیا مرستیال یم.")
_HANDOFF = _row(
    "您把这些信息发来后，我们就会安排销售同事直接跟您对接。",
    "Once you share these details, a member of our sales team will chat with you directly.",
    "Cuando nos envíe estos datos, un asesor de ventas le atenderá directamente.",
    "Та энэ мэдээллийг илгээмэгц манай борлуулалтын ажилтан тантай шууд холбогдоно.",
    "Пас аз фиристодани ин маълумот, корманди фурӯши мо мустақиман бо шумо тамос мегирад.",
    "Когда вы пришлёте эти данные, с вами напрямую свяжется наш менеджер по продажам.",
    "پس از فرستادن این معلومات، یکی از همکاران بخش فروش ما مستقیماً با شما تماس می‌گیرد.",
    "کله چې دا معلومات راولېږئ، زموږ د پلور یو همکار به له تاسو سره مستقیمه اړیکه ونیسي.")
def reception(question,lang):
    return ' '.join((_INTRO[lang],question,_HANDOFF[lang])) if question and lang in LANGS else ''
