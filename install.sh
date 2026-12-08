#!/bin/bash
# ============================================================
#  Lightning Alert – inštalačný skript + systemd služba
#  Pre Debian/Ubuntu/Raspberry Pi OS a podobné
# ============================================================

set -e

APP_NAME="lightning-alert"
SERVICE_NAME="lightning-alert.service"
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$REPO_DIR/venv"
PYTHON="$VENV_DIR/bin/python"
SERVICE_FILE="/etc/systemd/system/$SERVICE_NAME"
CURRENT_USER="$(whoami)"

echo "=============================================="
echo "  Lightning Alert – inštalácia"
echo "=============================================="
echo "Adresár projektu: $REPO_DIR"
echo "Používateľ:       $CURRENT_USER"
echo ""

# Kontrola Pythonu
if ! command -v python3 &>/dev/null; then
    echo "[!] Python3 nie je nainštalovaný. Inštalujem..."
    sudo apt update
    sudo apt install -y python3 python3-venv python3-pip
fi

# Vytvorenie virtuálneho prostredia
if [ ! -d "$VENV_DIR" ]; then
    echo "[+] Vytváram virtuálne prostredie..."
    python3 -m venv "$VENV_DIR"
fi

echo "[+] Inštalujem závislosti..."
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$REPO_DIR/requirements.txt"

# Vytvorenie systemd unit súboru
echo "[+] Vytváram systemd službu..."

sudo tee "$SERVICE_FILE" > /dev/null <<EOF
[Unit]
Description=Lightning Alert APRS + Web Dashboard (Blitzortung)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$CURRENT_USER
WorkingDirectory=$REPO_DIR
ExecStart=$PYTHON $REPO_DIR/lightning_alert.py
Restart=always
RestartSec=15
Environment=PYTHONUNBUFFERED=1

# Logovanie do journald
StandardOutput=journal
StandardError=journal
SyslogIdentifier=$APP_NAME

[Install]
WantedBy=multi-user.target
EOF

echo "[+] Načítavam systemd a povoľujem službu..."
sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE_NAME"

echo ""
echo "=============================================="
echo "  Inštalácia dokončená"
echo "=============================================="
echo ""
echo "Príkazy na ovládanie služby:"
echo "  Spustiť:     sudo systemctl start $SERVICE_NAME"
echo "  Zastaviť:    sudo systemctl stop $SERVICE_NAME"
echo "  Stav:        sudo systemctl status $SERVICE_NAME"
echo "  Logy:        journalctl -u $SERVICE_NAME -f"
echo "  Reštart:     sudo systemctl restart $SERVICE_NAME"
echo ""
echo "Dashboard bude dostupný na: http://<IP>:8081"
echo ""
read -p "Chceš spustiť službu teraz? [y/N] " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    sudo systemctl start "$SERVICE_NAME"
    sleep 2
    sudo systemctl status "$SERVICE_NAME" --no-pager
fi

echo ""
echo "Hotovo! 🚀"
