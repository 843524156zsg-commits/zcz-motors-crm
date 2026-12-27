"""首询车型只接受逐客核实的完整代号，不按尾号、市场或后续意向推测。"""
VERIFIED = {}
EVIDENCE = {}


def reviewed_ads():
    """只读值班在本机核实的首触凭据，按完整客户编号使用，不把新兴趣写成首询。"""
    import crm
    from contextlib import closing
    if not crm.DB.is_file():
        return {}
    with closing(crm.readonly()) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='aq_first_ads'").fetchone():
            return {}
        return {k:(model,source) for k,model,source in conn.execute('SELECT client,model,source FROM aq_first_ads')}


def fields(key, checked=None):
    model = VERIFIED.get(key)
    evidence = EVIDENCE
    if not model:
        verified=(reviewed_ads() if checked is None else checked).get(key)
        if verified:
            return dict(firstAdModel=verified[0],firstAdVerified=True,firstAdSource=verified[1])
    return dict(firstAdModel=model or '待核', firstAdVerified=bool(model),
                firstAdSource=evidence.get(key,'档案已核 · 首询广告、关联预填或早期归档') if model else '待核')


def assistant_scope(key):
    ad = fields(key)
    return dict(ad, model=ad['firstAdModel'],
                modelRule='只处理首次广告车型，未核先查原会话。不可用后续意向替代首询车型。')
