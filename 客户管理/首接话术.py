"""仅生成新客单次首接的开头和结尾。个人交办永远不调用。"""
# 客户已提供车型时直接问还缺的部分。结尾承诺真人对接，不要求填完表。
TEMPLATES = {
'zh': ('您好，我是 ZCZ Motors 的 AI 助手。','您把这些信息发来后，我们就会安排销售同事直接跟您对接。','我会把您提供的信息转给销售同事，由同事直接跟您对接。'),
'mn': ('Сайн байна уу? Би ZCZ Motors-ийн хиймэл оюунт туслах байна.', 'Та энэ мэдээллийг явуулбал манай борлуулалтын ажилтан тантай шууд холбогдоно.', 'Таны өгсөн мэдээллийг борлуулалтын ажилтандаа дамжуулъя. Манай ажилтан тантай шууд холбогдоно.'),
'tg': ('Салом! Ман ёвари зеҳни сунъии ZCZ Motors ҳастам.', 'Вақте ки ин маълумотро фиристед, мутахассиси фурӯши мо бевосита бо шумо тамос мегирад.', 'Маълумоти шуморо ба мутахассиси фурӯш месупорам. Ӯ бевосита бо шумо тамос мегирад.'),
'ru': ('Здравствуйте! Я ИИ-помощник ZCZ Motors.', 'Как только вы пришлёте эти данные, к разговору подключится наш менеджер по продажам.', 'Передам ваши данные менеджеру по продажам, и он продолжит разговор с вами.'),
'fa': ('سلام، من دستیار هوش مصنوعی ZCZ Motors هستم.', 'وقتی این معلومات را بفرستید، یکی از همکاران بخش فروش ما مستقیماً با شما در تماس می‌شود.', 'معلومات شما را به همکارم در بخش فروش می‌سپارم تا مستقیماً با شما در تماس شود.'),
'ps': ('سلام، زه د ZCZ Motors د مصنوعي ځیرکتیا مرستیال یم.', 'کله چې دا معلومات راولېږئ، زموږ د پلور یو همکار به له تاسو سره مستقیمه اړیکه ونیسي.', 'ستاسو معلومات به د پلور همکار ته وسپارم چې له تاسو سره مستقیمه اړیکه ونیسي.'),
'en': ('Hi, I’m the AI assistant at ZCZ Motors.', 'Once you share those details, one of our sales team will take over the chat and help you directly.', 'I’ll pass those details to a member of our sales team, who’ll take over the chat.'),
}
def compose(language,body,complete=False):
    if language not in TEMPLATES or not isinstance(body,str) or not body.strip() or len(body)>400:
        raise ValueError('请核实客户实际使用的语言和简短正文。')
    if 'ZCZ Motors' in body or complete and any(c in body for c in '?？؟'):
        raise ValueError('正文无需重复开场，提问时请使用询问信息的结尾。')
    from assistant_queue import _preview_offer
    if _preview_offer('',body,'none'):
        raise ValueError('首接不含报价，请转人工核价。')
    opening,more,ready=TEMPLATES[language]
    return ('\n'.join([opening,body.strip(),ready if complete else more]))
