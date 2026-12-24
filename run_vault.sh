#!/bin/bash
# Launch and quick config script for Vault Ingestor on Raspberry Pi

# Ensure we operate in the project directory
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR" || exit

echo "=========================================="
echo "   Vault Ingestor: Storage System"
echo "   Date: $(date)"
echo "=========================================="

echo "[*] Preparing system permissions..."
sudo chown -R $USER:$USER "$PROJECT_DIR"
sudo chmod -R 775 "$PROJECT_DIR"

# Read STORAGE_DIR from .env if it exists
STORAGE_DIR="./vault_storage"
if [ -f ".env" ]; then
    ENV_STORAGE=$(grep "^STORAGE_DIR=" .env | cut -d '=' -f2)
    if [ -n "$ENV_STORAGE" ]; then
        STORAGE_DIR="$ENV_STORAGE"
    fi
fi

# API port: single default 8001; an existing .env wins (tarea 33)
API_PORT="8001"
if [ -f ".env" ]; then
    ENV_PORT=$(grep "^API_PORT=" .env | cut -d '=' -f2)
    if [ -n "$ENV_PORT" ]; then
        API_PORT="$ENV_PORT"
    fi
fi
export API_PORT

# Try to apply permissions to STORAGE_DIR (Absolute or relative path)
case "$STORAGE_DIR" in
    /*) ;; # It's absolute, leave it as is
    *) STORAGE_DIR="$PROJECT_DIR/$STORAGE_DIR" ;; # It's relative
esac

if [ -d "$STORAGE_DIR" ]; then
    echo "[*] Applying permissions to configured storage folder: $STORAGE_DIR"
    sudo chown -R $USER:$USER "$STORAGE_DIR" 2>/dev/null
    sudo chmod -R 775 "$STORAGE_DIR" 2>/dev/null
fi

# External disk permissions
if [ -d "/mnt/vault" ]; then
    echo "[*] Applying permissions to detected external disk in /mnt/vault..."
    sudo chown -R $USER:$USER "/mnt/vault" 2>/dev/null
    sudo chmod -R 775 "/mnt/vault" 2>/dev/null
fi

echo "[*] Managing vault services..."
API_SERVICE="vault_api"
BOT_SERVICE="vault_bot"

echo "[*] Checking for updates and performing health checks..."
if [ -f ".venv/bin/python" ]; then
    sudo -u $USER .venv/bin/python scripts/boot_updater.py
else
    sudo -u $USER python3 scripts/boot_updater.py
fi

# Restart API
if systemctl list-unit-files | grep -q "$API_SERVICE"; then
    echo "[*] Restarting API service..."
    sudo systemctl restart "$API_SERVICE"
else
    echo "[!] Warning: systemd service ($API_SERVICE) is not installed."
    pkill -f "python.*app.py --mode api" 2>/dev/null
    nohup .venv/bin/python app.py --mode api >> "$PROJECT_DIR/api.log" 2>&1 &
fi

# Ensure Bot is running
if systemctl list-unit-files | grep -q "$BOT_SERVICE"; then
    if ! systemctl is-active --quiet "$BOT_SERVICE"; then
        echo "[*] Starting Bot service..."
        sudo systemctl start "$BOT_SERVICE"
    fi
else
    if ! pgrep -f "python.*app.py --mode bot" > /dev/null; then
        echo "[*] Starting Bot manually in the background..."
        nohup .venv/bin/python app.py --mode bot >> "$PROJECT_DIR/bot.log" 2>&1 &
    fi
fi

echo "[*] Waiting for the system to be ready..."
sleep 6

if [ -f ".venv/bin/python" ]; then
    PYTHON_EXE=".venv/bin/python"
else
    PYTHON_EXE="python3"
fi

$PYTHON_EXE scripts/get_access.py

echo ""
echo "[*] Terminal is no longer blocked. The system continues running in the background."
echo "[*] You can close this window."
