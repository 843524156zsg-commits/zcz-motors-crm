from pathlib import Path
src=Path(__file__).resolve().parent
page=(src/'shell.html').read_text()
for name in ['style.css','insights.css','desk.css','assistant.css','latest.css','personal.css','personal.js','latest.js','markets.js','insights.js','whatsapp.js','desk.js','assistant.js','app.js']:
    assert page.count('/*'+name+'*/')==1
    page=page.replace('/*'+name+'*/',(src/name).read_text())
assert page.count('/*SNAPSHOT*/null')==1
out=src.parent/'看板.html'
tmp=out.with_suffix('.new')
tmp.write_text(page)
tmp.chmod(0o600)
tmp.replace(out)
print('已构建',len(page))
