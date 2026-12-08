<p align="center">
  <img src="static/banners/banner-1-hero.png" alt="NayferSender" width="100%">
</p>

<p align="center">
  <b>Free, open-source bulk email sender with built-in SMTP management.</b><br>
  No limits. No subscriptions. Just Python + Flask.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.1.0-00e676?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/python-3.8+-00e676?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/license-MIT-00e676?style=flat-square" alt="License">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Mac%20%7C%20Linux-00e676?style=flat-square" alt="Platform">
</p>

---

## Features

- **Multi-SMTP Rotation** - Round-robin or random rotation across multiple SMTP servers with automatic health checks
- **Real-time Campaign Tracking** - Live progress bar, success/fail counts, and streaming log feed
- **10/10 Spam Score** - Encoding rotation, spintax, and proper headers out of the box
- **Spintax Support** - `{Hello|Hi|Hey}` syntax for natural variation in every email
- **Multiple Templates per Campaign** - Drop multiple letters in the `letter/` folder for automatic A/B rotation
- **Bulk SMTP Import** - Paste or import SMTP lists in any common format, auto-detected
- **Domain Throttling** - Rate-limit sends per domain to stay under provider limits
- **Campaign Resume** - Pick up exactly where you left off if a send is interrupted
- **Email Validation** - Filter out invalid addresses before sending
- **Multi-threaded Sending** - Parallel threads for faster campaigns
- **Template Management** - Save and reuse HTML email templates
- **From Name Rotation** - Rotate sender display names across emails
- **Attachment Support** - Attach files from a folder to outgoing emails
- **Local Credential Storage** - SMTP credentials stay on your machine, never sent anywhere
- **Full Web UI** - Clean dark-themed dashboard, no terminal required

---

## Screenshots

<img src="static/banners/step-dashboard.png" alt="Dashboard" width="100%">

<img src="static/banners/step-settings.png" alt="Settings" width="100%">

<img src="static/banners/step-smtp.png" alt="SMTP Management" width="100%">

<img src="static/banners/step-campaigns.png" alt="Campaigns" width="100%">

---

## Quick Start

**1. Clone the repo**
```bash
git clone https://github.com/cha-afk/NayferSender.git
cd NayferSender
```

**2. Run it**
```bash
python start.py
```

That's it. The launcher installs Flask automatically, creates the needed folders, and opens the UI in your browser at `http://127.0.0.1:5000`.

### Option B: Download the .exe (no Python needed)

Grab `NayferSender.exe` from [Releases](https://github.com/cha-afk/NayferSender/releases), drop it in a folder, and double-click. Done.

### Build the .exe yourself

```bash
pip install pyinstaller
build.bat
```

The output is `dist/NayferSender.exe` — a single portable file you can share with anyone.

> **Antivirus Warning:** Windows Defender and some antivirus software may flag `NayferSender.exe` as malicious. This is a **false positive** caused by PyInstaller — the tool used to bundle Python apps into .exe files. Because malware authors also use PyInstaller, antivirus engines flag the PyInstaller bootloader itself, not our code. The source code is fully open — read it yourself. If you don't trust the .exe, run from source with `python start.py` instead.
>
> [View the VirusTotal scan](https://www.virustotal.com/gui/file/b42c125bbc7879f25c5d2886f7387bf7e3f9a2d8bb257c27940c7c37c50d5345?nocache=1)

---

## Setup

### Add SMTP Servers

Go to **SMTP Servers** in the sidebar and click **Add SMTP**, or edit `smtps.txt`:

```
# Format: host|port|user|pass|from_email
smtp.example.com|587|user@example.com|yourpassword|user@example.com
```

You can add as many servers as you want. NayferSender rotates between them automatically.

### Add Recipients

Go to **Recipients** in the sidebar and paste your list, or edit `recipients.txt`:

```
# One email per line
recipient@example.com
```

### Create a Template

Go to **Templates** and create an HTML email template. Use placeholders like `{to}`, `{date}`, `{time}`, `{random}`, `{uniqid}` for dynamic content. Spintax works too: `{Hello|Hi|Hey} {there|friend}`.

### Send a Campaign

Go to **Campaigns**, pick your template, recipients, and subject line, then hit send. Watch it go in real-time.

---

## Configuration

All settings are available through the **Settings** page in the UI. Key options:

| Setting | Description | Default |
|---------|-------------|---------|
| SMTP Rotation | `round-robin` or `random` | round-robin |
| Delay Between Emails | Seconds between sends | 5.0 |
| Random Delay | Extra random seconds (0 to N) | 3.0 |
| Spintax | Enable `{option1\|option2}` syntax | On |
| Encoding Rotation | Rotate content encoding | On |
| Email Validation | Filter invalid emails | On |
| Domain Throttle | Rate-limit per domain | Off |
| Resume | Resume interrupted campaigns | On |
| Multi-threading | Parallel send threads | 1 thread |

---

## Project Structure

```
NayferSender/
├── app.py                 # Flask web application
├── sender.py              # Email sending engine
├── start.py               # One-click launcher
├── config.json            # Settings (auto-generated)
├── requirements.txt       # Python dependencies (just Flask)
├── smtps.txt              # Your SMTP servers (gitignored)
├── recipients.txt         # Your recipient lists (gitignored)
├── templates/             # Jinja2 HTML templates for the UI
│   ├── base.html
│   ├── dashboard.html
│   ├── smtp.html
│   ├── campaigns.html
│   ├── templates.html
│   ├── recipients.html
│   ├── settings.html
│   ├── logs.html
│   └── guide.html
├── static/
│   ├── css/style.css      # Green-themed dark UI
│   ├── js/app.js          # Frontend logic
│   └── img/logo.webp      # Logo
├── data/                  # Campaign data (auto-created)
├── logs/                  # Send logs (auto-created)
└── letter/                # Email templates storage (auto-created)
```

---

## Requirements

- Python 3.8+
- Flask (auto-installed by `start.py`)

No databases. No Docker. No complex setup. Just Python.

---

## Disclaimer

> This tool is provided **for educational purposes only**. The developers are not responsible for any misuse of this software. Use it responsibly and in compliance with all applicable laws, including anti-spam regulations (CAN-SPAM, GDPR, etc.). Only send emails to recipients who have given consent.

## License

MIT - do whatever you want with it.

---

<p align="center">
  <img src="static/banners/banner-4-announcement.png" alt="NayferSender" width="100%">
</p>
