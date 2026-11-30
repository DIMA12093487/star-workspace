"""Open Star Parser; start its local server only when needed."""
import ctypes
import datetime
import json
import msvcrt
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.request
import webbrowser

ROOT=Path(__file__).resolve().parent
RUNTIME=ROOT/'.runtime'
PYTHON=Path('C:/Users/coolf/AppData/Local/hermes/hermes-agent/venv/Scripts/pythonw.exe')
URL='http://127.0.0.1:8766/'

def server_ready():
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL,timeout=1) as response:
            return response.status==200 and b'Star Parser' in response.read(65536)
    except (OSError,ValueError):return False

def port_open():
    try:
        with socket.create_connection(('127.0.0.1',8766),timeout=.5):return True
    except OSError:return False

def start_server():
    if not PYTHON.is_file():raise RuntimeError('Не найден Python парсера: '+str(PYTHON))
    env=os.environ.copy();env.pop('PYTHONPATH',None)
    env.update(PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME/'desktop-server.log').open('ab') as log:
        return subprocess.Popen([str(PYTHON),str(ROOT/'server.py'),'--port','8766','--data-dir',str(RUNTIME)],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,close_fds=True,creationflags=subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP)

def ensure_server():
    if server_ready():return False
    if port_open():raise RuntimeError('Порт 8766 занят, но парсер не отвечает. Другие процессы не остановлены.')
    child=start_server();deadline=time.monotonic()+30
    while time.monotonic()<deadline:
        if server_ready():return True
        if child.poll() is not None:raise RuntimeError('Сервер не запустился. Подробности: '+str(RUNTIME/'desktop-server.log'))
        time.sleep(.2)
    raise RuntimeError('Парсер не ответил за 30 секунд. Подробности: '+str(RUNTIME/'desktop-server.log'))

def main():
    try:
        RUNTIME.mkdir(exist_ok=True)
        with (RUNTIME/'desktop-launcher.lock').open('a+b') as lock:
            lock.seek(0)
            if not lock.read(1):lock.write(b'0');lock.flush()
            deadline=time.monotonic()+35
            while True:
                try:
                    lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1);break
                except OSError:
                    if time.monotonic()>deadline:raise RuntimeError('Предыдущий запуск ещё выполняется. Попробуй через несколько секунд.')
                    time.sleep(.2)
            started=ensure_server()
            opened=webbrowser.open(URL,new=2)
            (RUNTIME/'desktop-launcher-last.json').write_text(json.dumps({'at':datetime.datetime.now().astimezone().isoformat(),'server_started':started,'server_ready':True,'browser_open_requested':bool(opened),'url':URL},ensure_ascii=False,indent=1),encoding='utf-8')
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None,str(exc),'Star Parser — ошибка запуска',0x10)
        raise SystemExit(1)

if __name__=='__main__':main()
