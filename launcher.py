import os
import sys
import webbrowser
import threading
import time

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

os.environ['NAYFERSENDER_BASE'] = BASE_DIR

for d in ('data', 'logs', 'letter', 'recipients'):
    os.makedirs(os.path.join(BASE_DIR, d), exist_ok=True)

def open_browser():
    time.sleep(1.5)
    webbrowser.open('http://127.0.0.1:5000')

if __name__ == '__main__':
    print()
    print('  +--------------------------------------------+')
    print('  |         NayferSender v1.0.0                 |')
    print('  |         http://127.0.0.1:5000              |')
    print('  +--------------------------------------------+')
    print()
    print('  Press Ctrl+C to stop the server.')
    print()

    threading.Thread(target=open_browser, daemon=True).start()

    from app import app
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
