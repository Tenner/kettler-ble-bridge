#!/bin/bash
# ============================================================
#  Kettler BLE Bridge – Raspberry Pi Setup
# ============================================================
#  Dieses Skript installiert alle Abhängigkeiten und richtet
#  den Autostart ein.
#
#  Nutzung:
#    1. RPi Zero W mit Raspberry Pi OS Lite flashen
#    2. SSH aktivieren, WLAN konfigurieren
#    3. Diesen Ordner auf den Pi kopieren:
#         scp -r rpi/ pi@raspberrypi.local:~/kettler/
#    4. Auf dem Pi:
#         cd ~/kettler
#         chmod +x setup.sh
#         sudo ./setup.sh
# ============================================================

set -e

echo "╔══════════════════════════════════════════╗"
echo "║  Kettler BLE Bridge – RPi Setup          ║"
echo "╚══════════════════════════════════════════╝"
echo

# System-Updates
echo "📦 System aktualisieren..."
apt update -y
apt install -y python3-pip python3-dbus python3-gi bluetooth bluez

# Python-Abhängigkeiten
echo "🐍 Python-Pakete installieren..."
pip3 install pyserial --break-system-packages 2>/dev/null || pip3 install pyserial

# Bluetooth LE-Only Modus konfigurieren
echo "📡 Bluetooth LE-Only Modus konfigurieren..."
# BR/EDR deaktivieren damit Flags 0x06 gesendet werden
if ! grep -q "bredr off" /etc/rc.local 2>/dev/null; then
    # Vor "exit 0" in rc.local einfügen
    sed -i '/^exit 0/i btmgmt --index 0 bredr off' /etc/rc.local 2>/dev/null || true
fi

# Sofort anwenden
btmgmt --index 0 bredr off 2>/dev/null || true

# Systemd Service erstellen
echo "⚙ Systemd Service erstellen..."
cat > /etc/systemd/system/kettler-ble.service << 'EOF'
[Unit]
Description=Kettler ERGO C12 BLE Bridge
After=bluetooth.target
Wants=bluetooth.target

[Service]
Type=simple
ExecStartPre=/usr/bin/btmgmt --index 0 bredr off
ExecStart=/usr/bin/python3 /home/pi/kettler/kettler_ble_bridge_rpi.py --port /dev/ttyACM0
Restart=always
RestartSec=5
User=root

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable kettler-ble.service

echo
echo "✅ Setup abgeschlossen!"
echo
echo "Nutzung:"
echo "  Manuell starten:    sudo python3 kettler_ble_bridge_rpi.py --port /dev/ttyACM0"
echo "  Mit Dummy-Daten:    sudo python3 kettler_ble_bridge_rpi.py --dummy"
echo "  Service starten:    sudo systemctl start kettler-ble"
echo "  Service Status:     sudo systemctl status kettler-ble"
echo "  Logs anzeigen:      sudo journalctl -u kettler-ble -f"
echo
echo "⚠ Nach dem Setup einmal neustarten: sudo reboot"
