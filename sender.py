import os
import sys
import json
import time
import random
import smtplib
import ssl
import re
import threading
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from email.utils import formatdate, make_msgid
from datetime import datetime
from collections import defaultdict

if getattr(sys, 'frozen', False):
    BASE_DIR = os.environ.get('NAYFERSENDER_BASE', os.path.dirname(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROGRESS_FILE = os.path.join(BASE_DIR, 'logs', 'progress.json')
LOCK = threading.Lock()
STATS = {'sent': 0, 'failed': 0}


# ─── Config ───

DEFAULT_CONFIG = {
    "fromName": "Newsletter",
    "delayBetweenEmails": 5.0,
    "delayRandom": 3.0,
    "smtpRotation": "round-robin",
    "shuffleRecipients": False,
    "testMode": False,
    "testEmail": "",
    "spintax": {"enabled": True},
    "resume": {"enabled": True},
    "smtpHealthCheck": {"enabled": True},
    "emailValidation": {"enabled": True},
    "domainThrottle": {"enabled": False, "maxPerDomain": 50, "perMinutes": 60},
    "encodingRotation": {"enabled": True},
    "fromNameRotation": {"enabled": False, "names": ["Newsletter", "Updates", "Info"]},
    "replyTo": {"enabled": False, "email": ""},
    "attachments": {"enabled": False, "folder": ""},
    "multiThread": {"enabled": False, "threads": 1},
}

def load_config():
    path = os.path.join(BASE_DIR, 'config.json')
    if not os.path.exists(path):
        save_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)
    with open(path, 'r', encoding='utf-8') as f:
        saved = json.load(f)
    merged = dict(DEFAULT_CONFIG)
    merged.update(saved)
    for key, val in DEFAULT_CONFIG.items():
        if isinstance(val, dict) and key not in saved:
            merged[key] = dict(val)
    return merged


def save_config(config):
    with open(os.path.join(BASE_DIR, 'config.json'), 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2)


def feat(config, name):
    section = config.get(name, {})
    if isinstance(section, dict):
        return section.get('enabled', False)
    return False


# ─── Loaders ───

def load_lines(filename):
    path = os.path.join(BASE_DIR, filename)
    if not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return [l.strip() for l in f if l.strip() and not l.strip().startswith('#')]


def load_smtps():
    lines = load_lines('smtps.txt')
    smtps = []
    for line in lines:
        parts = line.split('|')
        if len(parts) < 4:
            print(f'  [!] Skipping invalid SMTP: {line}')
            continue
        from_email = parts[4].strip() if len(parts) >= 5 else parts[2].strip()
        smtps.append({
            'host': parts[0].strip(),
            'port': int(parts[1].strip()),
            'user': parts[2].strip(),
            'pass': parts[3].strip(),
            'from': from_email,
        })
    return smtps


def load_letter():
    letter_dir = os.path.join(BASE_DIR, 'letter')
    if not os.path.isdir(letter_dir):
        return None
    files = [f for f in os.listdir(letter_dir) if f.endswith('.html') or f.endswith('.txt')]
    if not files:
        return None
    picked = random.choice(files)
    with open(os.path.join(letter_dir, picked), 'r', encoding='utf-8') as f:
        content = f.read()
    is_html = picked.endswith('.html')
    return {'content': content, 'is_html': is_html, 'file': picked}


# ─── Spintax ───

def process_spintax(text):
    pattern = re.compile(r'\{([^{}]+)\}')
    while pattern.search(text):
        text = pattern.sub(lambda m: random.choice(m.group(1).split('|')), text)
    return text


# ─── Email Validation ───

EMAIL_RE = re.compile(r'^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$')

def validate_emails(recipients):
    valid = []
    invalid = []
    for email in recipients:
        if EMAIL_RE.match(email):
            valid.append(email)
        else:
            invalid.append(email)
    return valid, invalid


# ─── Resume / Progress ───

def load_progress():
    if not os.path.exists(PROGRESS_FILE):
        return set()
    with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return set(data.get('sent', []))


def save_progress(sent_set):
    os.makedirs(os.path.dirname(PROGRESS_FILE), exist_ok=True)
    with open(PROGRESS_FILE, 'w', encoding='utf-8') as f:
        json.dump({'sent': list(sent_set), 'updated': datetime.now().isoformat()}, f)


def clear_progress():
    if os.path.exists(PROGRESS_FILE):
        os.remove(PROGRESS_FILE)


# ─── Domain Throttle ───

class DomainThrottler:
    def __init__(self, max_per_domain, per_minutes):
        self.max = max_per_domain
        self.window = per_minutes * 60
        self.sends = defaultdict(list)

    def can_send(self, email):
        domain = email.split('@')[1].lower() if '@' in email else ''
        now = time.time()
        self.sends[domain] = [t for t in self.sends[domain] if now - t < self.window]
        return len(self.sends[domain]) < self.max

    def record(self, email):
        domain = email.split('@')[1].lower() if '@' in email else ''
        self.sends[domain].append(time.time())

    def wait_time(self, email):
        domain = email.split('@')[1].lower() if '@' in email else ''
        if not self.sends[domain]:
            return 0
        oldest = min(self.sends[domain])
        return max(0, self.window - (time.time() - oldest))


# ─── SMTP ───

def connect_smtp(smtp_info):
    host = smtp_info['host']
    port = smtp_info['port']
    from_email = smtp_info.get('from', smtp_info['user'])
    helo_domain = from_email.split('@')[-1] if '@' in from_email else host
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, local_hostname=helo_domain, context=ctx, timeout=15)
    else:
        server = smtplib.SMTP(host, port, local_hostname=helo_domain, timeout=15)
        server.ehlo(helo_domain)
        server.starttls(context=ctx)
        server.ehlo(helo_domain)
    server.login(smtp_info['user'], smtp_info['pass'])
    return server


def smtp_health_check(smtps):
    print('  [*] Testing SMTP connections...\n')
    healthy = []
    for s in smtps:
        try:
            srv = connect_smtp(s)
            srv.quit()
            print(f'    [OK] {s["host"]}:{s["port"]} ({s["from"]})')
            healthy.append(s)
        except Exception as e:
            print(f'    [FAIL] {s["host"]}:{s["port"]} - {e}')
    print()
    return healthy


# ─── HTML to plain ───

def html_to_plain(html):
    text = re.sub(r'<br\s*/?>', '\n', html, flags=re.IGNORECASE)
    text = re.sub(r'</p>', '\n\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</div>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</li>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


# ─── Placeholders ───

def replace_placeholders(text, variables):
    now = datetime.now()
    replacements = {
        '{to}': variables.get('to', ''),
        '{email}': variables.get('to', ''),
        '{subject}': variables.get('subject', ''),
        '{from}': variables.get('from_email', ''),
        '{fromname}': variables.get('from_name', ''),
        '{date}': now.strftime('%Y-%m-%d'),
        '{time}': now.strftime('%H:%M:%S'),
        '{random}': ''.join(random.choices('abcdefghijklmnopqrstuvwxyz0123456789', k=8)),
        '{uniqid}': f'{int(time.time()):x}{random.randint(1000, 9999)}',
    }
    for placeholder, value in replacements.items():
        text = text.replace(placeholder, value)
        text = text.replace(placeholder.upper(), value)
    return text


# ─── Logging ───

def log_result(email, status, smtp_user, detail):
    log_dir = os.path.join(BASE_DIR, 'logs')
    os.makedirs(log_dir, exist_ok=True)
    date_str = datetime.now().strftime('%Y-%m-%d')
    line = f'[{datetime.now().isoformat()}] {status} | {email} | {smtp_user} | {detail}\n'
    with LOCK:
        with open(os.path.join(log_dir, f'{date_str}.log'), 'a', encoding='utf-8') as f:
            f.write(line)
        with open(os.path.join(log_dir, f'{status.lower()}.log'), 'a', encoding='utf-8') as f:
            f.write(line)


# ─── Build & Send ───

def build_message(smtp_info, to, subject, letter, config):
    from_name = config.get('fromName', 'Newsletter')
    from_email = smtp_info.get('from', smtp_info['user'])
    domain = from_email.split('@')[1] if '@' in from_email else smtp_info['host']

    if feat(config, 'fromNameRotation'):
        names = config['fromNameRotation'].get('names', [from_name])
        if names:
            from_name = random.choice(names)

    variables = {
        'to': to,
        'subject': subject,
        'from_email': from_email,
        'from_name': from_name,
    }

    body = replace_placeholders(letter['content'], variables)
    subject_final = replace_placeholders(subject, variables)

    if feat(config, 'spintax'):
        body = process_spintax(body)
        subject_final = process_spintax(subject_final)

    use_base64 = False
    if feat(config, 'encodingRotation'):
        use_base64 = random.choice([True, False])

    has_attachments = False
    att_parts = []
    if feat(config, 'attachments'):
        att_folder = os.path.join(BASE_DIR, config['attachments'].get('folder', 'attachments'))
        if os.path.isdir(att_folder):
            for fname in os.listdir(att_folder):
                fpath = os.path.join(att_folder, fname)
                if os.path.isfile(fpath):
                    with open(fpath, 'rb') as af:
                        part = MIMEBase('application', 'octet-stream')
                        part.set_payload(af.read())
                    encoders.encode_base64(part)
                    part.add_header('Content-Disposition', f'attachment; filename="{fname}"')
                    att_parts.append(part)
            has_attachments = len(att_parts) > 0

    alt = MIMEMultipart('alternative')

    if letter['is_html']:
        plain_body = html_to_plain(body)
        charset = 'utf-8'
        if use_base64:
            plain_part = MIMEText(plain_body, 'plain', charset)
            plain_part.replace_header('Content-Transfer-Encoding', 'base64')
            html_part = MIMEText(body, 'html', charset)
            html_part.replace_header('Content-Transfer-Encoding', 'base64')
        else:
            plain_part = MIMEText(plain_body, 'plain', charset)
            html_part = MIMEText(body, 'html', charset)
        alt.attach(plain_part)
        alt.attach(html_part)
    else:
        if use_base64:
            part = MIMEText(body, 'plain', 'utf-8')
            part.replace_header('Content-Transfer-Encoding', 'base64')
        else:
            part = MIMEText(body, 'plain', 'utf-8')
        alt.attach(part)

    if has_attachments:
        msg = MIMEMultipart('mixed')
        msg.attach(alt)
        for ap in att_parts:
            msg.attach(ap)
    else:
        msg = alt

    msg['From'] = f'"{from_name}" <{from_email}>'
    msg['To'] = to
    msg['Subject'] = subject_final
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid(domain=domain)
    msg['List-Unsubscribe'] = f'<mailto:unsubscribe@{domain}?subject=unsubscribe>'

    if feat(config, 'replyTo'):
        msg['Reply-To'] = from_email

    return msg, from_email


def send_one(server, smtp_info, to, subject, letter, config):
    msg, from_email = build_message(smtp_info, to, subject, letter, config)
    server.sendmail(from_email, to, msg.as_string())


# ─── Delay ───

def get_delay(config):
    base = config.get('delayBetweenEmails', 5)
    rand = config.get('delayRandom', 3)
    return base + random.uniform(0, rand)


# ─── Interactive Menu ───

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')


def on_off(val):
    return '\033[92mON\033[0m' if val else '\033[91mOFF\033[0m'


def show_menu(config, smtps, subjects, recipients, letter_files):
    print('  +----------------------------------------------------+')
    print('  |              NAYFER SENDER  v1.1.0                   |')
    print('  +----------------------------------------------------+')
    print(f'  |  SMTPs: {len(smtps)}  |  Subjects: {len(subjects)}  |  Recipients: {len(recipients)}  |  Letters: {len(letter_files)}')
    print('  +----------------------------------------------------+')
    print()
    print('  ── GENERAL ──')
    print(f'   1. From Name           : {config.get("fromName", "Newsletter")}')
    print(f'   2. Delay (seconds)     : {config.get("delayBetweenEmails", 5)}')
    print(f'   3. Random Delay (+)    : {config.get("delayRandom", 3)}')
    print(f'   4. SMTP Rotation       : {config.get("smtpRotation", "round-robin")}')
    print(f'   5. Shuffle Recipients  : {on_off(config.get("shuffleRecipients"))}')
    print(f'   6. Test Mode           : {on_off(config.get("testMode"))}')
    if config.get('testMode'):
        print(f'   7. Test Email          : {config.get("testEmail", "")}')
    print()
    print('  ── FEATURES ──')
    print(f'   A. Spintax             : {on_off(feat(config, "spintax"))}')
    print(f'   B. Resume Sending      : {on_off(feat(config, "resume"))}')
    print(f'   C. SMTP Health Check   : {on_off(feat(config, "smtpHealthCheck"))}')
    print(f'   D. Email Validation    : {on_off(feat(config, "emailValidation"))}')
    print(f'   E. Domain Throttle     : {on_off(feat(config, "domainThrottle"))}', end='')
    if feat(config, 'domainThrottle'):
        dt = config['domainThrottle']
        print(f'  ({dt.get("maxPerDomain", 50)}/per {dt.get("perMinutes", 60)}min)')
    else:
        print()
    print(f'   F. Encoding Rotation   : {on_off(feat(config, "encodingRotation"))}')
    print(f'   G. From Name Rotation  : {on_off(feat(config, "fromNameRotation"))}', end='')
    if feat(config, 'fromNameRotation'):
        names = config['fromNameRotation'].get('names', [])
        print(f'  ({", ".join(names[:3])}{"..." if len(names) > 3 else ""})')
    else:
        print()
    print(f'   H. Reply-To            : {on_off(feat(config, "replyTo"))}', end='')
    if feat(config, 'replyTo') and config['replyTo'].get('email'):
        print(f'  ({config["replyTo"]["email"]})')
    else:
        print()
    print(f'   I. Attachments         : {on_off(feat(config, "attachments"))}', end='')
    if feat(config, 'attachments'):
        print(f'  (folder: {config["attachments"].get("folder", "attachments")})')
    else:
        print()
    print(f'   J. Multi-Thread        : {on_off(feat(config, "multiThread"))}', end='')
    if feat(config, 'multiThread'):
        print(f'  ({config["multiThread"].get("threads", 3)} threads)')
    else:
        print()
    print()
    print('  ── ACTIONS ──')
    print('   R. Reset progress (clear resume data)')
    print('   S. START SENDING')
    print('   Q. QUIT')
    print()


def toggle_feature(config, key):
    if key not in config:
        config[key] = {'enabled': False}
    config[key]['enabled'] = not config[key].get('enabled', False)
    save_config(config)
    return config[key]['enabled']


def settings_menu(config, smtps, subjects, recipients, letter_files):
    while True:
        clear_screen()
        print()
        show_menu(config, smtps, subjects, recipients, letter_files)

        choice = input('  Choose option: ').strip().lower()

        if choice == '1':
            val = input(f'  From Name [{config.get("fromName")}]: ').strip()
            if val:
                config['fromName'] = val
                save_config(config)
        elif choice == '2':
            val = input(f'  Delay seconds [{config.get("delayBetweenEmails")}]: ').strip()
            if val:
                try:
                    config['delayBetweenEmails'] = float(val)
                    save_config(config)
                except ValueError:
                    print('  [!] Invalid number.')
        elif choice == '3':
            val = input(f'  Random delay [{config.get("delayRandom")}]: ').strip()
            if val:
                try:
                    config['delayRandom'] = float(val)
                    save_config(config)
                except ValueError:
                    print('  [!] Invalid number.')
        elif choice == '4':
            current = config.get('smtpRotation', 'round-robin')
            config['smtpRotation'] = 'random' if current == 'round-robin' else 'round-robin'
            save_config(config)
            print(f'  [*] Switched to: {config["smtpRotation"]}')
        elif choice == '5':
            config['shuffleRecipients'] = not config.get('shuffleRecipients', False)
            save_config(config)
        elif choice == '6':
            config['testMode'] = not config.get('testMode', False)
            save_config(config)
        elif choice == '7' and config.get('testMode'):
            val = input(f'  Test email [{config.get("testEmail", "")}]: ').strip()
            if val:
                config['testEmail'] = val
                save_config(config)

        elif choice == 'a':
            toggle_feature(config, 'spintax')
        elif choice == 'b':
            toggle_feature(config, 'resume')
        elif choice == 'c':
            toggle_feature(config, 'smtpHealthCheck')
        elif choice == 'd':
            toggle_feature(config, 'emailValidation')
        elif choice == 'e':
            new_state = toggle_feature(config, 'domainThrottle')
            if new_state:
                val = input(f'  Max emails per domain [{config["domainThrottle"].get("maxPerDomain", 50)}]: ').strip()
                if val:
                    config['domainThrottle']['maxPerDomain'] = int(val)
                val = input(f'  Per how many minutes [{config["domainThrottle"].get("perMinutes", 60)}]: ').strip()
                if val:
                    config['domainThrottle']['perMinutes'] = int(val)
                save_config(config)
        elif choice == 'f':
            toggle_feature(config, 'encodingRotation')
        elif choice == 'g':
            new_state = toggle_feature(config, 'fromNameRotation')
            if new_state:
                current = config['fromNameRotation'].get('names', [])
                print(f'  Current names: {", ".join(current)}')
                val = input('  Enter names (comma separated): ').strip()
                if val:
                    config['fromNameRotation']['names'] = [n.strip() for n in val.split(',')]
                    save_config(config)
        elif choice == 'h':
            new_state = toggle_feature(config, 'replyTo')
            if new_state:
                val = input(f'  Reply-To email [{config["replyTo"].get("email", "")}]: ').strip()
                if val:
                    config['replyTo']['email'] = val
                    save_config(config)
        elif choice == 'i':
            new_state = toggle_feature(config, 'attachments')
            if new_state:
                val = input(f'  Attachments folder [{config["attachments"].get("folder", "attachments")}]: ').strip()
                if val:
                    config['attachments']['folder'] = val
                    save_config(config)
                folder = os.path.join(BASE_DIR, config['attachments'].get('folder', 'attachments'))
                os.makedirs(folder, exist_ok=True)
                print(f'  [*] Put files in: {folder}')
        elif choice == 'j':
            new_state = toggle_feature(config, 'multiThread')
            if new_state:
                val = input(f'  Number of threads [{config["multiThread"].get("threads", 3)}]: ').strip()
                if val:
                    config['multiThread']['threads'] = int(val)
                    save_config(config)

        elif choice == 'r':
            clear_progress()
            print('  [*] Progress cleared.')
        elif choice == 's':
            return True
        elif choice == 'q':
            return False

        if choice in ('1', '2', '3', '4', '5', '6', '7'):
            time.sleep(0.3)
        elif choice in ('a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'r'):
            time.sleep(0.5)


# ─── Send Worker (for multi-thread) ───

def send_worker(work_queue, smtps, subjects, letter, config, progress_set, throttler):
    smtp_index = 0
    connections = {}

    while True:
        with LOCK:
            if not work_queue:
                break
            to = work_queue.pop(0)

        smtp = smtps[smtp_index % len(smtps)]
        subject = random.choice(subjects)

        if throttler and not throttler.can_send(to):
            wait = throttler.wait_time(to)
            time.sleep(wait)

        if smtp['user'] not in connections:
            try:
                connections[smtp['user']] = connect_smtp(smtp)
            except Exception as e:
                with LOCK:
                    STATS['failed'] += 1
                log_result(to, 'FAIL', smtp['user'], f'Connect: {e}')
                smtp_index += 1
                continue

        try:
            send_one(connections[smtp['user']], smtp, to, subject, letter, config)
            with LOCK:
                STATS['sent'] += 1
                progress_set.add(to)
            if throttler:
                throttler.record(to)
            log_result(to, 'SENT', smtp['user'], subject)
        except smtplib.SMTPServerDisconnected:
            try:
                connections[smtp['user']] = connect_smtp(smtp)
                send_one(connections[smtp['user']], smtp, to, subject, letter, config)
                with LOCK:
                    STATS['sent'] += 1
                    progress_set.add(to)
                if throttler:
                    throttler.record(to)
                log_result(to, 'SENT', smtp['user'], subject)
            except Exception as e:
                with LOCK:
                    STATS['failed'] += 1
                log_result(to, 'FAIL', smtp['user'], str(e))
        except Exception as e:
            with LOCK:
                STATS['failed'] += 1
            log_result(to, 'FAIL', smtp['user'], str(e))

        smtp_index += 1
        delay = get_delay(config)
        time.sleep(delay)

    for conn in connections.values():
        try:
            conn.quit()
        except Exception:
            pass


# ─── Main ───

def main():
    config = load_config()
    smtps = load_smtps()
    subjects = load_lines('subjects.txt')
    recipients = load_lines('recipients.txt')

    letter_dir = os.path.join(BASE_DIR, 'letter')
    letter_files = []
    if os.path.isdir(letter_dir):
        letter_files = [f for f in os.listdir(letter_dir) if f.endswith('.html') or f.endswith('.txt')]

    if not smtps:
        print('\n  [!] No SMTPs found. Add them to smtps.txt\n')
        return
    if not subjects:
        print('\n  [!] No subjects found. Add them to subjects.txt\n')
        return
    if not recipients:
        print('\n  [!] No recipients found. Add them to recipients.txt\n')
        return
    if not letter_files:
        print('\n  [!] No letters found in letter/\n')
        return

    if '--send' not in sys.argv:
        should_send = settings_menu(config, smtps, subjects, recipients, letter_files)
        if not should_send:
            print('  Bye.\n')
            return
        config = load_config()
        smtps = load_smtps()
        recipients = load_lines('recipients.txt')

    # ── SMTP Health Check ──
    if feat(config, 'smtpHealthCheck'):
        smtps = smtp_health_check(smtps)
        if not smtps:
            print('  [!] No healthy SMTPs available.\n')
            return

    # ── Email Validation ──
    if feat(config, 'emailValidation'):
        valid, invalid = validate_emails(recipients)
        if invalid:
            print(f'  [!] Removed {len(invalid)} invalid email(s)')
            for inv in invalid[:5]:
                print(f'      - {inv}')
        recipients = valid
        if not recipients:
            print('  [!] No valid recipients.\n')
            return

    # ── Test Mode ──
    if config.get('testMode') and config.get('testEmail'):
        recipients = [config['testEmail']]
        print(f'  [!] TEST MODE -> {config["testEmail"]}\n')

    # ── Resume ──
    progress_set = set()
    if feat(config, 'resume'):
        progress_set = load_progress()
        before = len(recipients)
        recipients = [r for r in recipients if r not in progress_set]
        skipped = before - len(recipients)
        if skipped > 0:
            print(f'  [*] Resume: skipping {skipped} already sent')
        if not recipients:
            print('  [*] All recipients already sent! Use R to reset.\n')
            return

    # ── Shuffle ──
    if config.get('shuffleRecipients', False):
        random.shuffle(recipients)

    # ── Letter ──
    letter = load_letter()
    if not letter:
        print('  [!] Could not load letter.\n')
        return
    print(f'  [*] Letter: {letter["file"]} ({"HTML" if letter["is_html"] else "TEXT"})')

    # ── Domain Throttle ──
    throttler = None
    if feat(config, 'domainThrottle'):
        dt = config['domainThrottle']
        throttler = DomainThrottler(dt.get('maxPerDomain', 50), dt.get('perMinutes', 60))
        print(f'  [*] Domain throttle: {dt.get("maxPerDomain", 50)} per {dt.get("perMinutes", 60)}min')

    # ── Features summary ──
    features_on = []
    for f_name in ['spintax', 'resume', 'encodingRotation', 'fromNameRotation', 'replyTo', 'attachments', 'multiThread']:
        if feat(config, f_name):
            features_on.append(f_name)
    if features_on:
        print(f'  [*] Active: {", ".join(features_on)}')

    total = len(recipients)
    print(f'\n  [*] Sending {total} emails with {len(smtps)} SMTP(s)...\n')

    # ── Multi-Thread ──
    if feat(config, 'multiThread'):
        thread_count = config['multiThread'].get('threads', 3)
        work_queue = list(recipients)
        threads = []

        for _ in range(min(thread_count, len(work_queue))):
            t = threading.Thread(target=send_worker, args=(work_queue, smtps, subjects, letter, config, progress_set, throttler))
            t.start()
            threads.append(t)

        while any(t.is_alive() for t in threads):
            with LOCK:
                done = STATS['sent'] + STATS['failed']
            print(f'  [{done}/{total}] Sent: {STATS["sent"]} | Failed: {STATS["failed"]}', end='\r')
            time.sleep(1)

        for t in threads:
            t.join()

        if feat(config, 'resume'):
            save_progress(progress_set)

    else:
        # ── Single Thread ──
        sent = 0
        failed = 0
        smtp_index = 0
        connections = {}

        for i, to in enumerate(recipients):
            smtp = smtps[smtp_index % len(smtps)]
            subject = random.choice(subjects)

            if throttler and not throttler.can_send(to):
                wait = throttler.wait_time(to)
                print(f'  [*] Domain throttle: waiting {wait:.0f}s for {to.split("@")[1]}...')
                time.sleep(wait)

            if smtp['user'] not in connections:
                try:
                    connections[smtp['user']] = connect_smtp(smtp)
                except Exception as e:
                    print(f'  [!] SMTP connect failed ({smtp["host"]}): {e}')
                    failed += 1
                    log_result(to, 'FAIL', smtp['user'], f'Connect: {e}')
                    smtp_index += 1
                    continue

            try:
                send_one(connections[smtp['user']], smtp, to, subject, letter, config)
                sent += 1
                if throttler:
                    throttler.record(to)
                progress_set.add(to)
                print(f'  [{sent + failed}/{total}] SENT -> {to} (via {smtp["host"]})')
                log_result(to, 'SENT', smtp['user'], subject)
            except smtplib.SMTPServerDisconnected:
                try:
                    connections[smtp['user']] = connect_smtp(smtp)
                    send_one(connections[smtp['user']], smtp, to, subject, letter, config)
                    sent += 1
                    if throttler:
                        throttler.record(to)
                    progress_set.add(to)
                    print(f'  [{sent + failed}/{total}] SENT -> {to} (reconnected)')
                    log_result(to, 'SENT', smtp['user'], subject)
                except Exception as e:
                    failed += 1
                    print(f'  [{sent + failed}/{total}] FAIL -> {to} ({e})')
                    log_result(to, 'FAIL', smtp['user'], str(e))
            except Exception as e:
                failed += 1
                print(f'  [{sent + failed}/{total}] FAIL -> {to} ({e})')
                log_result(to, 'FAIL', smtp['user'], str(e))

            if config.get('smtpRotation') == 'round-robin':
                smtp_index += 1
            else:
                smtp_index = random.randint(0, len(smtps) - 1)

            if feat(config, 'resume') and (sent + failed) % 10 == 0:
                save_progress(progress_set)

            if i < len(recipients) - 1:
                delay = get_delay(config)
                print(f'  [*] Waiting {delay:.1f}s...', end='\r')
                time.sleep(delay)
                print(' ' * 40, end='\r')

        for conn in connections.values():
            try:
                conn.quit()
            except Exception:
                pass

        STATS['sent'] = sent
        STATS['failed'] = failed

        if feat(config, 'resume'):
            save_progress(progress_set)

    print()
    print('  =============================')
    print(f'    Done! Sent: {STATS["sent"]} | Failed: {STATS["failed"]}')
    print('  =============================')
    print()


if __name__ == '__main__':
    main()
