# WhatsApp Web CSV Automation (Text Only)

This project automates WhatsApp Web sending using Selenium with CSV input.

Required CSV columns:
- `phone`
- `message`

## Requirements

- Python 3.9+
- Google Chrome installed

Install:

```bash
pip install -r requirements.txt
```

## CSV Format

```csv
phone,message
6281234567890,Hello from Selenium via WhatsApp Web!
6281111111111,Promo hari ini berlaku sampai jam 20.00
```

## Run

GUI mode:

```bash
python whatsapp_web_send.py --gui
```

or:

```bash
python whatsapp_web_send.py
```

CLI mode (bulk CSV):

```bash
python whatsapp_web_send.py --csv messages.csv
```

Faster bulk mode (lower interval between rows):

```bash
python whatsapp_web_send.py --csv messages.csv --wait 20 --delay 0.4
```

CLI mode (single):

```bash
python whatsapp_web_send.py --phone 6281234567890 --message "Hello"
```

## Notes

- On first run, scan QR code in WhatsApp Web.
- Keep Chrome open until process completes.
- If startup fails, close all Chrome windows and retry.
- `--delay` controls pause between messages. Lower is faster, but too low can increase failures.
