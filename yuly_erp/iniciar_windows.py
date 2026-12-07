"""Start the fictitious ERP demonstration on this computer."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import ipaddress
import subprocess
import sys
import threading
import venv
import webbrowser

PROJECT = Path(__file__).resolve().parent
PORT = 5050


def prepare_environment():
    if sys.version_info < (3, 12):
        raise RuntimeError('Instale Python 3.12 ou superior e execute INICIAR_ERP.bat novamente.')
    environment = PROJECT / '.venv'
    interpreter = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not interpreter.exists():
        print('Preparando o ambiente do ERP. Aguarde...', flush=True)
        venv.EnvBuilder(with_pip=True).create(environment)
    if Path(sys.prefix).resolve() != environment.resolve():
        completed = subprocess.run([str(interpreter), str(Path(__file__).resolve()), '--prepared'])
        return completed.returncode
    if any(importlib.util.find_spec(name) is None for name in ('flask','PIL','pillow_heif')):
        print('Instalando os componentes. Esta etapa precisa de internet.', flush=True)
        subprocess.run(
            [str(interpreter), '-m', 'pip', 'install', '-r', str(PROJECT / 'requirements-windows.txt')],
            check=True,
        )
    run_demo()
    return 0


def load_settings(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'acesso-local.json'
    if path.exists():
        settings = json.loads(path.read_text(encoding='utf-8'))
        if len(settings.get('secret_key', '')) < 32 or len(settings.get('password', '')) < 12:
            raise RuntimeError('Configuracao local invalida. Preserve seus dados e solicite ajuda.')
        return settings
    settings = {'secret_key': secrets.token_urlsafe(48), 'password': secrets.token_urlsafe(15)}
    # Exclusive creation keeps an existing local login intact.
    with path.open('x', encoding='utf-8') as output:
        json.dump(settings, output)
    return settings


def update_local_login(connection):
    from werkzeug.security import generate_password_hash

    with connection:
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('CREATE TABLE IF NOT EXISTS local_updates (name TEXT PRIMARY KEY)')
        marker = 'windows-login-yuly-v1'
        if connection.execute('SELECT 1 FROM local_updates WHERE name=?', (marker,)).fetchone():
            return
        account = connection.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if account is None:
            raise RuntimeError('Conta administrativa local não encontrada.')
        connection.execute('UPDATE users SET username=?,password_hash=? WHERE id=?',
                           ('Yuly', generate_password_hash('YulyRios'), account[0]))
        connection.execute('DELETE FROM login_attempts')
        connection.execute('INSERT INTO local_updates VALUES (?)', (marker,))


def run_demo():
    local_data = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'YulyRiosERP-Demo'
    settings = load_settings(local_data)
    os.environ.update(
        SECRET_KEY=hashlib.sha256(('windows-login-yuly-v1:' + settings['secret_key']).encode()).hexdigest(),
        ERP_ADMIN_USER='admin',
        ERP_ADMIN_PASSWORD=settings['password'],
        ERP_DB=str(local_data / 'erp-demo.sqlite3'),
        ERP_COOKIE_SECURE='0',
        ERP_DEMO='1',
    )
    from app import app, db, init, seed_demo
    from werkzeug.serving import make_server

    init()
    connection = db()
    try:
        update_local_login(connection)
    finally:
        connection.close()
    seed_demo()
    host='127.0.0.1'
    if os.environ.get('YULY_WIFI')=='1':
        networks=[ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]
        addresses=sorted({entry[4][0] for entry in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET)
                          if any(ipaddress.ip_address(entry[4][0]) in network for network in networks)})
        if not addresses:
            raise RuntimeError('Conecte o computador ao Wi-Fi privado e tente novamente.')
        if len(addresses)>1:
            for index,ip in enumerate(addresses,1):
                print(f'{index}. {ip}')
            choice=input('Escolha o numero do endereco da rede do iPhone: ')
            if not choice.isdigit() or not 1<=int(choice)<=len(addresses):
                raise ValueError('Endereco invalido.')
            host=addresses[int(choice)-1]
        else:
            host=addresses[0]
    server = make_server(host, PORT, app, threaded=True)
    address = f'http://{host}:{PORT}'
    print('Endereco para abrir no navegador:',address,flush=True)
    print('Usuario: Yuly', flush=True)
    print('Senha: YulyRios', flush=True)
    print(f'Dados salvos em: {local_data}', flush=True)
    print('Use somente dados ficticios. Mantenha esta janela aberta.', flush=True)
    print('Para encerrar, pressione Ctrl+C nesta janela.\n', flush=True)
    if os.environ.get('YULY_NO_BROWSER') != '1':
        timer = threading.Timer(1, webbrowser.open, args=(address,))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nERP encerrado. Os dados foram preservados.')
    finally:
        server.server_close()


if __name__ == '__main__':
    try:
        raise SystemExit(prepare_environment())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f'\nNao foi possivel iniciar o ERP: {error}', file=sys.stderr)
        print('Copie a mensagem ou envie uma captura para receber orientacao.', file=sys.stderr)
        raise SystemExit(1)
