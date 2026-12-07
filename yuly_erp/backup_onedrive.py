"""Backup integral da instalação Windows, usando a API de backup do SQLite."""
import argparse
import json
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'YulyRiosERP-Demo'
CONFIG = DATA / 'onedrive-backup.json'

def backup(data, project, root):
    if not root.is_dir():
        raise ValueError('A pasta sincronizada está indisponível.')
    source = data / 'erp-demo.sqlite3'
    settings = data / 'acesso-local.json'
    if not source.is_file() or not settings.is_file():
        raise ValueError('Abra o ERP neste Windows antes do primeiro backup.')
    destination = root / 'Yuly Rios ERP' / 'Backups'
    destination.mkdir(parents=True, exist_ok=True)
    final = destination / f'Yuly-{date.today().isoformat()}.zip'
    with tempfile.TemporaryDirectory() as scratch:
        snapshot = Path(scratch) / source.name
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as live, closing(sqlite3.connect(snapshot)) as copy:
            live.backup(copy)
            if copy.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Falha na verificação do banco de dados.')
        fd, name = tempfile.mkstemp(dir=destination, suffix='.partial')
        os.close(fd)
        partial = Path(name)
        try:
            with zipfile.ZipFile(partial,'w',zipfile.ZIP_DEFLATED) as archive:
                for entry in (project/'arquivos-backup.txt').read_text(encoding='utf-8').splitlines():
                    archive.write(project/entry, 'yuly_erp/'+entry)
                archive.write(snapshot,'dados/'+source.name)
                archive.write(settings,'dados/'+settings.name)
            with zipfile.ZipFile(partial) as archive:
                if archive.testzip():
                    raise ValueError('Falha na verificação do ZIP.')
            partial.replace(final)
        finally:
            partial.unlink(missing_ok=True)
    return final

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--configurar',action='store_true')
    args=parser.parse_args()
    if args.configurar:
        roots=list(dict.fromkeys(Path(value) for key in ('OneDrive','OneDriveConsumer','OneDriveCommercial')
                                 if (value:=os.environ.get(key)) and Path(value).is_dir()))
        if not roots:
            raise ValueError('Abra e conecte o OneDrive do Windows, depois tente novamente.')
        for i,folder in enumerate(roots,1):
            print(i,folder)
        num=int(input('Escolha a pasta privada do OneDrive pelo número: '))
        if not 1<=num<=len(roots):
            raise ValueError('Pasta inválida.')
        root=roots[num-1]
    else:
        root=Path(json.loads(CONFIG.read_text(encoding='utf-8'))['root'])
    result=backup(DATA,PROJECT,root)
    if args.configurar:
        CONFIG.write_text(json.dumps({'root':str(root)}),encoding='utf-8')
    print('Backup verificado e gravado:',result)

if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,sqlite3.Error,zipfile.BadZipFile) as error:
        raise SystemExit(f'Backup não concluído: {error}')
