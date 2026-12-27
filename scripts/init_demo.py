"""从已审阅的空白文件初始化隔离工作区。重复执行不覆盖本机数据。"""
from pathlib import Path
root=Path(__file__).resolve().parents[1]
for sample in sorted((root/'config/fixtures').iterdir()):
    if sample.suffix not in ('.md','.json') or not sample.is_file() or sample.is_symlink():
        continue
    folder=root/('WhatsApp翻译' if sample.suffix=='.md' else '客户管理/资料')
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    dest=folder/sample.name
    try:
        with dest.open('xb') as out:
            out.write(sample.read_bytes())
        print('新建',dest.relative_to(root))
    except FileExistsError:
        print('保留',dest.relative_to(root))
