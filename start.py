import subprocess
import sys
import os
import webbrowser
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def install_deps():
    req = os.path.join(BASE_DIR, 'requirements.txt')
    try:
        import flask
    except ImportError:
        print('[*] Installing dependencies...')
        subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-r', req, '--quiet'])
        print('[*] Done.')

def open_browser():
    time.sleep(1.5)
    webbrowser.open('http://127.0.0.1:5000')

if __name__ == '__main__':
    install_deps()
    os.makedirs(os.path.join(BASE_DIR, 'data'), exist_ok=True)
    os.makedirs(os.path.join(BASE_DIR, 'logs'), exist_ok=True)
    os.makedirs(os.path.join(BASE_DIR, 'letter'), exist_ok=True)
    os.makedirs(os.path.join(BASE_DIR, 'recipients'), exist_ok=True)

    print()
    print('  +--------------------------------------------+')
    print('  |         NayferSender v1.1.0                 |')
    print('  |         http://127.0.0.1:5000              |')
    print('  +--------------------------------------------+')
    print()
    print('  Press Ctrl+C to stop the server.')
    print()

    threading.Thread(target=open_browser, daemon=True).start()

    from app import app
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
