import os
import sys
import json
import time
import random
import signal
import subprocess
import threading
import urllib.request
from datetime import datetime
from flask import Flask, render_template, request, jsonify, Response

CURRENT_VERSION = '1.1.0'

if getattr(sys, 'frozen', False):
    BASE_DIR = os.environ.get('NAYFERSENDER_BASE', os.path.dirname(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

from sender import (
    load_config, save_config, feat, load_smtps, load_letter,
    process_spintax, validate_emails, load_progress, save_progress, clear_progress,
    connect_smtp, build_message, send_one, get_delay, html_to_plain,
    DomainThrottler, log_result, replace_placeholders, EMAIL_RE,
)

if getattr(sys, 'frozen', False):
    _bundle = sys._MEIPASS
    app = Flask(__name__, template_folder=os.path.join(_bundle, 'templates'),
                static_folder=os.path.join(_bundle, 'static'))
else:
    app = Flask(__name__)

DATA_DIR = os.path.join(BASE_DIR, 'data')
LETTER_DIR = os.path.join(BASE_DIR, 'letter')
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
RECIPIENTS_DIR = os.path.join(BASE_DIR, 'recipients')
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(LETTER_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)
os.makedirs(RECIPIENTS_DIR, exist_ok=True)

campaign_state = {
    'running': False,
    'stop': False,
    'sent': 0,
    'failed': 0,
    'total': 0,
    'start_time': 0,
    'logs': [],
    'done': False,
}
campaign_lock = threading.Lock()


def get_stats():
    history = load_history()
    total_sent = sum(h.get('sent', 0) for h in history)
    total_failed = sum(h.get('failed', 0) for h in history)
    rate = 0
    if total_sent + total_failed > 0:
        rate = round(total_sent / (total_sent + total_failed) * 100, 1)
    smtps = load_smtps()
    recipients = load_all_recipients()
    return {
        'total_sent': total_sent,
        'total_failed': total_failed,
        'success_rate': rate,
        'smtp_count': len(smtps),
        'recipient_count': len(recipients),
    }


def load_history():
    path = os.path.join(DATA_DIR, 'history.json')
    if not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_history(history):
    path = os.path.join(DATA_DIR, 'history.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(history, f, indent=2)


def load_all_recipients():
    all_emails = []
    if os.path.exists(os.path.join(BASE_DIR, 'recipients.txt')):
        with open(os.path.join(BASE_DIR, 'recipients.txt'), 'r', encoding='utf-8') as f:
            all_emails.extend([l.strip() for l in f if l.strip() and not l.strip().startswith('#')])
    for fname in os.listdir(RECIPIENTS_DIR):
        if fname.endswith('.txt'):
            with open(os.path.join(RECIPIENTS_DIR, fname), 'r', encoding='utf-8') as f:
                all_emails.extend([l.strip() for l in f if l.strip() and not l.strip().startswith('#')])
    return all_emails


def get_recipient_lists():
    lists = []
    path = os.path.join(BASE_DIR, 'recipients.txt')
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            emails = [l.strip() for l in f if l.strip() and not l.strip().startswith('#')]
        lists.append({'name': 'recipients.txt', 'count': len(emails)})
    for fname in sorted(os.listdir(RECIPIENTS_DIR)):
        if fname.endswith('.txt'):
            with open(os.path.join(RECIPIENTS_DIR, fname), 'r', encoding='utf-8') as f:
                emails = [l.strip() for l in f if l.strip() and not l.strip().startswith('#')]
            lists.append({'name': fname, 'count': len(emails)})
    return lists


def get_template_list():
    templates = []
    for fname in sorted(os.listdir(LETTER_DIR)):
        if fname.endswith('.html') or fname.endswith('.txt'):
            fpath = os.path.join(LETTER_DIR, fname)
            size = os.path.getsize(fpath)
            if size > 1024:
                size_str = f'{size / 1024:.1f} KB'
            else:
                size_str = f'{size} B'
            templates.append({'name': fname, 'size': size_str})
    return templates


def get_recent_logs(n=20):
    today = datetime.now().strftime('%Y-%m-%d')
    path = os.path.join(LOGS_DIR, f'{today}.log')
    if not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    return [l.strip() for l in lines[-n:]]


def save_smtps(smtps):
    lines = []
    for s in smtps:
        lines.append(f'{s["host"]}|{s["port"]}|{s["user"]}|{s["pass"]}|{s["from"]}')
    with open(os.path.join(BASE_DIR, 'smtps.txt'), 'w', encoding='utf-8') as f:
        f.write('# Format: host|port|user|pass|from_email\n')
        f.write('\n'.join(lines) + '\n')


def load_recipients_file(name):
    if name == 'recipients.txt':
        path = os.path.join(BASE_DIR, 'recipients.txt')
    else:
        path = os.path.join(RECIPIENTS_DIR, name)
    if not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return [l.strip() for l in f if l.strip() and not l.strip().startswith('#')]


def save_recipients_file(name, emails):
    if name == 'recipients.txt':
        path = os.path.join(BASE_DIR, 'recipients.txt')
    else:
        path = os.path.join(RECIPIENTS_DIR, name)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(emails) + '\n')


# ─── Routes ───

@app.route('/')
def dashboard():
    config = load_config()
    smtps = load_smtps()
    stats = get_stats()
    status = 'sending' if campaign_state['running'] else 'idle'
    return render_template('dashboard.html',
        page='dashboard', config=config, smtps=smtps, stats=stats,
        campaign_status=status, recent_logs=get_recent_logs())


@app.route('/guide')
def guide_page():
    return render_template('guide.html', page='guide')

@app.route('/contact')
def contact_page():
    return render_template('contact.html', page='contact')


@app.route('/smtp')
def smtp_page():
    smtps = load_smtps()
    return render_template('smtp.html', page='smtp', smtps=smtps)


@app.route('/campaigns')
def campaigns_page():
    config = load_config()
    smtps = load_smtps()
    templates = [t['name'] for t in get_template_list()]
    recipient_lists = [r['name'] for r in get_recipient_lists()]
    history = load_history()[-20:]
    history.reverse()
    return render_template('campaigns.html',
        page='campaigns', config=config, smtps=smtps,
        templates=templates, recipient_lists=recipient_lists, history=history)


@app.route('/templates')
def templates_page():
    templates = get_template_list()
    subjects_path = os.path.join(BASE_DIR, 'subjects.txt')
    subjects = ''
    if os.path.exists(subjects_path):
        with open(subjects_path, 'r', encoding='utf-8') as f:
            subjects = f.read()
    return render_template('templates.html',
        page='templates', templates=templates, subjects=subjects)


@app.route('/recipients')
def recipients_page():
    lists = get_recipient_lists()
    all_emails = load_all_recipients()
    domains = set()
    for e in all_emails:
        if '@' in e:
            domains.add(e.split('@')[1].lower())
    return render_template('recipients.html',
        page='recipients', lists=lists, total=len(all_emails), domains=len(domains))


@app.route('/settings')
def settings_page():
    config = load_config()
    return render_template('settings.html', page='settings', config=config)


# ─── SMTP API ───

SMTP_STATUS_FILE = os.path.join(DATA_DIR, 'smtp_status.json')


def load_smtp_statuses():
    if os.path.exists(SMTP_STATUS_FILE):
        try:
            with open(SMTP_STATUS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (json.JSONDecodeError, ValueError):
            return {}
    return {}


def save_smtp_statuses(statuses):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SMTP_STATUS_FILE, 'w', encoding='utf-8') as f:
        json.dump(statuses, f)


def smtp_key(s):
    return f'{s["host"]}|{s["port"]}|{s["user"]}'


@app.route('/api/smtp/statuses')
def api_smtp_statuses():
    return jsonify(load_smtp_statuses())


@app.route('/api/smtp/test/<int:idx>')
def api_smtp_test(idx):
    smtps = load_smtps()
    if idx >= len(smtps):
        return jsonify({'ok': False, 'error': 'Invalid index'})
    s = smtps[idx]
    try:
        srv = connect_smtp(s)
        srv.quit()
        statuses = load_smtp_statuses()
        statuses[smtp_key(s)] = {'ok': True, 'msg': 'Connected'}
        save_smtp_statuses(statuses)
        return jsonify({'ok': True})
    except Exception as e:
        statuses = load_smtp_statuses()
        statuses[smtp_key(s)] = {'ok': False, 'msg': str(e)}
        save_smtp_statuses(statuses)
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/smtp/delete-dead', methods=['POST'])
def api_smtp_delete_dead():
    smtps = load_smtps()
    statuses = load_smtp_statuses()
    alive = []
    removed = 0
    for s in smtps:
        st = statuses.get(smtp_key(s))
        if st and not st['ok']:
            removed += 1
        else:
            alive.append(s)
    save_smtps(alive)
    return jsonify({'ok': True, 'removed': removed})


@app.route('/api/smtp/add', methods=['POST'])
def api_smtp_add():
    smtps = load_smtps()
    host = request.form.get('host', '').strip()
    port = request.form.get('port', '587').strip()
    user = request.form.get('user', '').strip()
    passwd = request.form.get('pass', '').strip()
    from_email = request.form.get('from_email', '').strip() or user
    if not host or not user or not passwd:
        return jsonify({'ok': False, 'error': 'Missing fields'})
    smtps.append({
        'host': host, 'port': int(port), 'user': user,
        'pass': passwd, 'from': from_email
    })
    save_smtps(smtps)
    return jsonify({'ok': True})


@app.route('/api/smtp/edit/<int:idx>', methods=['POST'])
def api_smtp_edit(idx):
    smtps = load_smtps()
    if idx >= len(smtps):
        return jsonify({'ok': False, 'error': 'Invalid index'})
    host = request.form.get('host', '').strip()
    port = request.form.get('port', '587').strip()
    user = request.form.get('user', '').strip()
    passwd = request.form.get('pass', '').strip()
    from_email = request.form.get('from_email', '').strip() or user
    if not host or not user or not passwd:
        return jsonify({'ok': False, 'error': 'Missing fields'})
    smtps[idx] = {
        'host': host, 'port': int(port), 'user': user,
        'pass': passwd, 'from': from_email
    }
    save_smtps(smtps)
    return jsonify({'ok': True})


@app.route('/api/smtp/delete/<int:idx>', methods=['POST'])
def api_smtp_delete(idx):
    smtps = load_smtps()
    if idx >= len(smtps):
        return jsonify({'ok': False, 'error': 'Invalid index'})
    smtps.pop(idx)
    save_smtps(smtps)
    return jsonify({'ok': True})


SMTP_PORTS = {25, 465, 587, 2525, 2526, 26}


def parse_smtp_line(line):
    line = line.strip()
    if not line or line.startswith('#'):
        return None
    if 'http://' in line.lower() or 'https://' in line.lower():
        return None

    parts = [p.strip() for p in line.split('|')]
    if len(parts) < 4:
        return None

    port_idx = None
    for i, p in enumerate(parts):
        if p.isdigit() and int(p) in SMTP_PORTS:
            port_idx = i
            break
    if port_idx is None:
        for i, p in enumerate(parts):
            if p.isdigit():
                port_idx = i
                break
    if port_idx is None:
        return None

    host_idx = None
    for offset in [port_idx - 1, port_idx + 1]:
        if 0 <= offset < len(parts):
            c = parts[offset]
            if '.' in c and '@' not in c and '#' not in c:
                host_idx = offset
                break
    if host_idx is None and port_idx > 0:
        c = parts[port_idx - 1]
        if '#' not in c and '@' in c and '.' in c.split('@')[-1]:
            parts[port_idx - 1] = c.split('@')[-1]
            host_idx = port_idx - 1
    if host_idx is None:
        return None

    rest = [(i, parts[i]) for i in range(len(parts)) if i != port_idx and i != host_idx]
    emails = [(i, p) for i, p in rest if '@' in p and '.' in p.split('@')[-1]]
    non_emails = [(i, p) for i, p in rest if not ('@' in p and '.' in p.split('@')[-1])]

    host = parts[host_idx]
    port = int(parts[port_idx])

    if len(rest) == 3:
        if len(emails) == 2 and len(non_emails) == 1:
            password = non_emails[0][1]
            if emails[0][0] < host_idx:
                from_email, user = emails[0][1], emails[1][1]
            elif emails[1][0] > max(host_idx, port_idx):
                user, from_email = emails[0][1], emails[1][1]
            else:
                user, from_email = emails[0][1], emails[1][1]
        elif len(emails) == 1:
            email_i, email_v = emails[0]
            pw_vals = [p for _, p in non_emails]
            if email_i < host_idx:
                from_email = email_v
                user = pw_vals[0] if pw_vals else email_v
                password = pw_vals[1] if len(pw_vals) > 1 else ''
            elif email_i > max(host_idx, port_idx):
                vals = [p for _, p in rest if (_, p) != (email_i, email_v)]
                if email_i == len(parts) - 1:
                    from_email = email_v
                    user = vals[0] if vals else email_v
                    password = vals[1] if len(vals) > 1 else ''
                else:
                    user = email_v
                    from_email = user
                    password = pw_vals[-1] if pw_vals else ''
            else:
                user = email_v
                from_email = user
                password = pw_vals[-1] if pw_vals else ''
        else:
            vals = [p for _, p in rest]
            user, password, from_email = vals[0], vals[1], vals[2] if len(vals) > 2 else vals[0]
    elif len(rest) == 2:
        vals = [p for _, p in rest]
        user, password = vals[0], vals[1]
        from_email = user
    else:
        return None

    if not host or not user or not password:
        return None
    if not from_email or '@' not in from_email:
        from_email = user if '@' in user else ''
    if not from_email:
        return None

    return {'host': host, 'port': port, 'user': user, 'pass': password, 'from': from_email}


@app.route('/api/smtp/import', methods=['POST'])
def api_smtp_import():
    bulk = request.form.get('bulk', '')
    smtps = load_smtps()
    added = 0
    skipped = 0
    for line in bulk.strip().split('\n'):
        result = parse_smtp_line(line)
        if result:
            smtps.append(result)
            added += 1
        elif line.strip() and not line.strip().startswith('#'):
            skipped += 1
    save_smtps(smtps)
    return jsonify({'ok': True, 'added': added, 'skipped': skipped})


# ─── Template API ───

@app.route('/api/template/<name>')
def api_template_get(name):
    path = os.path.join(LETTER_DIR, name)
    if not os.path.exists(path):
        return jsonify({'ok': False, 'error': 'Not found'})
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    return jsonify({'ok': True, 'content': content})


@app.route('/api/template/<name>', methods=['POST'])
def api_template_save(name):
    path = os.path.join(LETTER_DIR, name)
    content = request.form.get('content', '')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    return jsonify({'ok': True})


@app.route('/api/template/<name>/delete', methods=['POST'])
def api_template_delete(name):
    path = os.path.join(LETTER_DIR, name)
    if os.path.exists(path):
        os.remove(path)
    return jsonify({'ok': True})


@app.route('/api/template/new', methods=['POST'])
def api_template_new():
    filename = request.form.get('filename', '').strip()
    if not filename:
        return jsonify({'ok': False, 'error': 'No filename'})
    if not filename.endswith('.html') and not filename.endswith('.txt'):
        filename += '.html'
    path = os.path.join(LETTER_DIR, filename)
    if os.path.exists(path):
        return jsonify({'ok': False, 'error': 'File already exists'})
    with open(path, 'w', encoding='utf-8') as f:
        f.write('<!DOCTYPE html>\n<html>\n<head><meta charset="utf-8"></head>\n<body>\n  <p>Your email content here</p>\n</body>\n</html>\n')
    return jsonify({'ok': True})


@app.route('/api/subjects', methods=['POST'])
def api_subjects_save():
    content = request.form.get('subjects', '')
    with open(os.path.join(BASE_DIR, 'subjects.txt'), 'w', encoding='utf-8') as f:
        f.write(content)
    return jsonify({'ok': True})


# ─── Recipients API ───

@app.route('/api/recipients/<name>')
def api_recipients_get(name):
    emails = load_recipients_file(name)
    return jsonify({'ok': True, 'emails': emails})


@app.route('/api/recipients/<name>', methods=['POST'])
def api_recipients_save(name):
    raw = request.form.get('emails', '')
    emails = [e.strip() for e in raw.split('\n') if e.strip()]
    save_recipients_file(name, emails)
    return jsonify({'ok': True, 'count': len(emails)})


@app.route('/api/recipients/<name>/delete', methods=['POST'])
def api_recipients_delete(name):
    if name == 'recipients.txt':
        path = os.path.join(BASE_DIR, 'recipients.txt')
    else:
        path = os.path.join(RECIPIENTS_DIR, name)
    if os.path.exists(path):
        os.remove(path)
    return jsonify({'ok': True})


@app.route('/api/recipients/new', methods=['POST'])
def api_recipients_new():
    name = request.form.get('name', '').strip()
    emails_raw = request.form.get('emails', '')
    if not name:
        return jsonify({'ok': False, 'error': 'No name'})
    if not name.endswith('.txt'):
        name += '.txt'
    path = os.path.join(RECIPIENTS_DIR, name)
    if os.path.exists(path):
        return jsonify({'ok': False, 'error': 'File already exists'})
    emails = [e.strip() for e in emails_raw.split('\n') if e.strip()]
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(emails) + '\n')
    return jsonify({'ok': True})


# ─── Settings API ───

@app.route('/api/settings', methods=['POST'])
def api_settings_save():
    config = load_config()
    config['fromName'] = request.form.get('fromName', config.get('fromName', ''))
    config['delayBetweenEmails'] = float(request.form.get('delayBetweenEmails', config.get('delayBetweenEmails', 5)))
    config['delayRandom'] = float(request.form.get('delayRandom', config.get('delayRandom', 3)))
    config['smtpRotation'] = request.form.get('smtpRotation', config.get('smtpRotation', 'round-robin'))
    config['shuffleRecipients'] = 'shuffleRecipients' in request.form
    config['testMode'] = 'testMode' in request.form

    config['spintax'] = {'enabled': 'spintax' in request.form}
    config['resume'] = {'enabled': 'resume' in request.form}
    config['smtpHealthCheck'] = {'enabled': 'smtpHealthCheck' in request.form}
    config['emailValidation'] = {'enabled': 'emailValidation' in request.form}
    config['encodingRotation'] = {'enabled': 'encodingRotation' in request.form}

    config['domainThrottle'] = {
        'enabled': 'domainThrottle' in request.form,
        'maxPerDomain': int(request.form.get('domainThrottle_max', 50)),
        'perMinutes': int(request.form.get('domainThrottle_minutes', 60)),
    }
    config['fromNameRotation'] = {
        'enabled': 'fromNameRotation' in request.form,
        'names': [n.strip() for n in request.form.get('fromNameRotation_names', '').split(',') if n.strip()],
    }
    config['replyTo'] = {
        'enabled': 'replyTo' in request.form,
        'email': request.form.get('replyTo_email', ''),
    }
    config['attachments'] = {
        'enabled': 'attachments_enabled' in request.form,
        'folder': request.form.get('attachments_folder', 'attachments'),
    }
    config['multiThread'] = {
        'enabled': 'multiThread' in request.form,
        'threads': int(request.form.get('multiThread_threads', 3)),
    }

    save_config(config)
    return jsonify({'ok': True})


# ─── Campaign API ───

def campaign_add_log(msg):
    with campaign_lock:
        campaign_state['logs'].append(msg)
        if len(campaign_state['logs']) > 500:
            campaign_state['logs'] = campaign_state['logs'][-300:]


def campaign_worker(config, smtps, recipients, letter, subjects):
    with campaign_lock:
        campaign_state['running'] = True
        campaign_state['stop'] = False
        campaign_state['sent'] = 0
        campaign_state['failed'] = 0
        campaign_state['total'] = len(recipients)
        campaign_state['start_time'] = time.time()
        campaign_state['logs'] = []
        campaign_state['done'] = False

    throttler = None
    if feat(config, 'domainThrottle'):
        dt = config['domainThrottle']
        throttler = DomainThrottler(dt.get('maxPerDomain', 50), dt.get('perMinutes', 60))

    progress_set = set()
    if feat(config, 'resume'):
        progress_set = load_progress()
        original = len(recipients)
        recipients = [r for r in recipients if r not in progress_set]
        skipped = original - len(recipients)
        if skipped > 0:
            campaign_add_log(f'[INFO] Resume: skipped {skipped} already sent')
        with campaign_lock:
            campaign_state['total'] = len(recipients)

    smtp_index = 0
    connections = {}

    for i, to in enumerate(recipients):
        with campaign_lock:
            if campaign_state['stop']:
                campaign_add_log('[INFO] Campaign stopped by user')
                break

        smtp = smtps[smtp_index % len(smtps)]
        subject = random.choice(subjects)

        if throttler and not throttler.can_send(to):
            wait = throttler.wait_time(to)
            campaign_add_log(f'[INFO] Throttle wait {wait:.0f}s for {to.split("@")[1]}')
            time.sleep(wait)

        if smtp['user'] not in connections:
            try:
                connections[smtp['user']] = connect_smtp(smtp)
                campaign_add_log(f'[INFO] Connected to {smtp["host"]}:{smtp["port"]}')
            except Exception as e:
                with campaign_lock:
                    campaign_state['failed'] += 1
                campaign_add_log(f'[FAIL] {to} - Connect error: {e}')
                log_result(to, 'FAIL', smtp['user'], f'Connect: {e}')
                smtp_index += 1
                continue

        try:
            send_one(connections[smtp['user']], smtp, to, subject, letter, config)
            with campaign_lock:
                campaign_state['sent'] += 1
            progress_set.add(to)
            if throttler:
                throttler.record(to)
            campaign_add_log(f'[SENT] {to} via {smtp["host"]}')
            log_result(to, 'SENT', smtp['user'], subject)
        except Exception as e:
            try:
                connections[smtp['user']] = connect_smtp(smtp)
                send_one(connections[smtp['user']], smtp, to, subject, letter, config)
                with campaign_lock:
                    campaign_state['sent'] += 1
                progress_set.add(to)
                if throttler:
                    throttler.record(to)
                campaign_add_log(f'[SENT] {to} via {smtp["host"]} (reconnected)')
                log_result(to, 'SENT', smtp['user'], subject)
            except Exception as e2:
                with campaign_lock:
                    campaign_state['failed'] += 1
                campaign_add_log(f'[FAIL] {to} - {e2}')
                log_result(to, 'FAIL', smtp['user'], str(e2))

        if config.get('smtpRotation') == 'round-robin':
            smtp_index += 1
        else:
            smtp_index = random.randint(0, len(smtps) - 1)

        if feat(config, 'resume') and (campaign_state['sent'] + campaign_state['failed']) % 10 == 0:
            save_progress(progress_set)

        if i < len(recipients) - 1:
            delay = get_delay(config)
            time.sleep(delay)

    for conn in connections.values():
        try:
            conn.quit()
        except Exception:
            pass

    if feat(config, 'resume'):
        save_progress(progress_set)

    history = load_history()
    elapsed = time.time() - campaign_state['start_time']
    rate = f'{campaign_state["sent"] / elapsed:.1f}/sec' if elapsed > 0 else '0/sec'
    history.append({
        'date': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'template': letter.get('file', '?'),
        'sent': campaign_state['sent'],
        'failed': campaign_state['failed'],
        'rate': rate,
        'status': 'completed' if not campaign_state['stop'] else 'stopped',
    })
    save_history(history)

    with campaign_lock:
        campaign_state['running'] = False
        campaign_state['done'] = True
    campaign_add_log(f'[INFO] Done! Sent: {campaign_state["sent"]} | Failed: {campaign_state["failed"]}')


@app.route('/api/campaign/start', methods=['POST'])
def api_campaign_start():
    if campaign_state['running']:
        return jsonify({'ok': False, 'error': 'Campaign already running'})

    config = load_config()
    smtps = load_smtps()
    if not smtps:
        return jsonify({'ok': False, 'error': 'No SMTPs configured'})

    template_name = request.form.get('template', '')
    recipient_list = request.form.get('recipient_list', 'recipients.txt')

    override_delay = request.form.get('delay')
    if override_delay:
        config['delayBetweenEmails'] = float(override_delay)
    override_random = request.form.get('delay_random')
    if override_random:
        config['delayRandom'] = float(override_random)
    override_rotation = request.form.get('rotation')
    if override_rotation:
        config['smtpRotation'] = override_rotation

    smtp_mode = request.form.get('smtp_mode', 'all')
    if smtp_mode != 'all':
        idx = int(smtp_mode)
        if idx < len(smtps):
            smtps = [smtps[idx]]

    recipients = load_recipients_file(recipient_list)
    if not recipients:
        return jsonify({'ok': False, 'error': 'No recipients in list'})

    if feat(config, 'emailValidation'):
        valid, invalid = validate_emails(recipients)
        recipients = valid

    if config.get('shuffleRecipients'):
        random.shuffle(recipients)

    subjects_lines = []
    subjects_path = os.path.join(BASE_DIR, 'subjects.txt')
    if os.path.exists(subjects_path):
        with open(subjects_path, 'r', encoding='utf-8') as f:
            subjects_lines = [l.strip() for l in f if l.strip() and not l.strip().startswith('#')]
    if not subjects_lines:
        return jsonify({'ok': False, 'error': 'No subjects defined'})

    if template_name:
        path = os.path.join(LETTER_DIR, template_name)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read()
            letter = {
                'content': content,
                'is_html': template_name.endswith('.html'),
                'file': template_name,
            }
        else:
            return jsonify({'ok': False, 'error': 'Template not found'})
    else:
        letter = load_letter()
        if not letter:
            return jsonify({'ok': False, 'error': 'No letter templates found'})

    if feat(config, 'smtpHealthCheck'):
        healthy = []
        for s in smtps:
            try:
                srv = connect_smtp(s)
                srv.quit()
                healthy.append(s)
            except Exception:
                pass
        if not healthy:
            return jsonify({'ok': False, 'error': 'No healthy SMTPs'})
        smtps = healthy

    t = threading.Thread(target=campaign_worker, args=(config, smtps, recipients, letter, subjects_lines), daemon=True)
    t.start()
    return jsonify({'ok': True, 'total': len(recipients)})


@app.route('/api/campaign/test', methods=['POST'])
def api_campaign_test():
    test_email = request.form.get('test_email', '').strip()
    if not test_email or not EMAIL_RE.match(test_email):
        return jsonify({'ok': False, 'error': 'Invalid email'})

    config = load_config()
    smtps = load_smtps()
    if not smtps:
        return jsonify({'ok': False, 'error': 'No SMTPs'})

    template_name = request.form.get('template', '')
    if template_name:
        path = os.path.join(LETTER_DIR, template_name)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read()
            letter = {'content': content, 'is_html': template_name.endswith('.html'), 'file': template_name}
        else:
            return jsonify({'ok': False, 'error': 'Template not found'})
    else:
        letter = load_letter()
        if not letter:
            return jsonify({'ok': False, 'error': 'No templates'})

    subjects_path = os.path.join(BASE_DIR, 'subjects.txt')
    subjects = []
    if os.path.exists(subjects_path):
        with open(subjects_path, 'r', encoding='utf-8') as f:
            subjects = [l.strip() for l in f if l.strip() and not l.strip().startswith('#')]
    subject = random.choice(subjects) if subjects else 'Test Email'

    smtp = smtps[0]
    try:
        srv = connect_smtp(smtp)
        send_one(srv, smtp, test_email, subject, letter, config)
        srv.quit()
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/campaign/stop', methods=['POST'])
def api_campaign_stop():
    with campaign_lock:
        campaign_state['stop'] = True
    return jsonify({'ok': True})


@app.route('/api/campaign/progress')
def api_campaign_progress():
    def generate():
        while True:
            with campaign_lock:
                elapsed = time.time() - campaign_state['start_time'] if campaign_state['start_time'] > 0 else 1
                rate = campaign_state['sent'] / elapsed if elapsed > 0 else 0
                logs = list(campaign_state['logs'])
                campaign_state['logs'] = []
                data = {
                    'sent': campaign_state['sent'],
                    'failed': campaign_state['failed'],
                    'total': campaign_state['total'],
                    'rate': round(rate, 2),
                    'done': campaign_state['done'],
                }
            for log in logs:
                data['log'] = log
                yield f'data: {json.dumps(data)}\n\n'
                data.pop('log', None)
            if not logs:
                yield f'data: {json.dumps(data)}\n\n'
            if data['done']:
                break
            time.sleep(1)

    return Response(generate(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


# ─── Logs ───

@app.route('/logs')
def page_logs():
    log_dir = os.path.join(BASE_DIR, 'logs')
    dates = []
    if os.path.isdir(log_dir):
        for f in sorted(os.listdir(log_dir), reverse=True):
            if f.endswith('.log') and f[0].isdigit():
                dates.append(f.replace('.log', ''))
    lines = []
    if dates:
        path = os.path.join(log_dir, f'{dates[0]}.log')
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as fh:
                lines = [l.rstrip() for l in fh if l.strip()]
    return render_template('logs.html', page='logs', dates=dates, lines=lines)


@app.route('/api/logs')
def api_logs():
    log_dir = os.path.join(BASE_DIR, 'logs')
    date = request.args.get('date', '')
    filt = request.args.get('filter', 'all')
    lines = []
    if date:
        path = os.path.join(log_dir, f'{date}.log')
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as fh:
                for l in fh:
                    l = l.rstrip()
                    if not l:
                        continue
                    if filt == 'sent' and 'SENT' not in l:
                        continue
                    if filt == 'fail' and 'FAIL' not in l:
                        continue
                    lines.append(l)
    return jsonify({'lines': lines})


@app.route('/api/logs/clear', methods=['POST'])
def api_logs_clear():
    log_dir = os.path.join(BASE_DIR, 'logs')
    if os.path.isdir(log_dir):
        for f in os.listdir(log_dir):
            if f.endswith('.log'):
                os.remove(os.path.join(log_dir, f))
    return jsonify({'ok': True})


# ─── Update Checker ───

_update_cache = {'version': None, 'url': None, 'checked': 0}

@app.route('/api/update-check')
def api_update_check():
    now = time.time()
    frozen = getattr(sys, 'frozen', False)
    if _update_cache['version'] and now - _update_cache['checked'] < 3600:
        return jsonify({
            'current': CURRENT_VERSION,
            'latest': _update_cache['version'],
            'update_available': _update_cache['version'] != CURRENT_VERSION,
            'url': _update_cache['url'],
            'frozen': frozen,
        })
    try:
        headers = {'Accept': 'application/vnd.github.v3+json', 'User-Agent': 'NayferSender'}
        try:
            import subprocess
            token = subprocess.check_output(['gh', 'auth', 'token'], stderr=subprocess.DEVNULL, timeout=3).decode().strip()
            if token:
                headers['Authorization'] = f'token {token}'
        except Exception:
            pass
        req = urllib.request.Request(
            'https://api.github.com/repos/cha-afk/NayferSender/releases/latest',
            headers=headers
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
        latest = data.get('tag_name', '').lstrip('v')
        url = data.get('html_url', 'https://github.com/cha-afk/NayferSender/releases')
        _update_cache.update(version=latest, url=url, checked=now)
        return jsonify({
            'current': CURRENT_VERSION,
            'latest': latest,
            'update_available': latest != CURRENT_VERSION,
            'url': url,
            'frozen': frozen,
        })
    except Exception:
        return jsonify({
            'current': CURRENT_VERSION,
            'latest': None,
            'update_available': False,
            'url': None,
            'frozen': frozen,
        })


@app.route('/api/update/apply', methods=['POST'])
def api_update_apply():
    if not getattr(sys, 'frozen', False):
        return jsonify({'ok': False, 'error': 'Auto-update only works with the .exe build. Pull the latest code instead.'})

    try:
        headers = {'Accept': 'application/vnd.github.v3+json', 'User-Agent': 'NayferSender'}
        try:
            token = subprocess.check_output(['gh', 'auth', 'token'], stderr=subprocess.DEVNULL, timeout=3).decode().strip()
            if token:
                headers['Authorization'] = f'token {token}'
        except Exception:
            pass

        req = urllib.request.Request(
            'https://api.github.com/repos/cha-afk/NayferSender/releases/latest',
            headers=headers
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())

        asset_url = None
        for asset in data.get('assets', []):
            if asset['name'].lower().endswith('.exe'):
                asset_url = asset['browser_download_url']
                break

        if not asset_url:
            return jsonify({'ok': False, 'error': 'No .exe found in the latest release.'})

        exe_path = sys.executable
        exe_dir = os.path.dirname(exe_path)
        exe_name = os.path.basename(exe_path)
        new_exe = os.path.join(exe_dir, 'NayferSender_update.exe')
        bat_path = os.path.join(exe_dir, '_update.bat')

        req = urllib.request.Request(asset_url, headers={'User-Agent': 'NayferSender'})
        with urllib.request.urlopen(req, timeout=120) as resp:
            with open(new_exe, 'wb') as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)

        with open(bat_path, 'w') as f:
            f.write('@echo off\n')
            f.write('echo Updating NayferSender...\n')
            f.write('timeout /t 3 /nobreak >nul\n')
            f.write(f'del "{exe_path}"\n')
            f.write(f'move "{new_exe}" "{exe_path}"\n')
            f.write(f'start "" "{exe_path}"\n')
            f.write(f'del "%~f0"\n')

        subprocess.Popen(
            ['cmd', '/c', bat_path],
            creationflags=0x00000008 | 0x00000200,
            close_fds=True
        )

        threading.Thread(target=lambda: (time.sleep(1), os._exit(0)), daemon=True).start()

        return jsonify({'ok': True, 'msg': 'Updating... the app will restart automatically.'})

    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True, threaded=True)
