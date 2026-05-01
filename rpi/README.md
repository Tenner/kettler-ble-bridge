# Kettler BLE Bridge – Raspberry Pi

## Was du brauchst

- **Raspberry Pi Zero W** (oder Zero 2 W, oder jeder Pi mit BLE)
- **Micro-USB OTG Adapter** (für den Kettler USB-Anschluss)
- **Micro-SD Karte** (8GB+) mit Raspberry Pi OS Lite
- **Stromversorgung** (Micro-USB, 5V/1A reicht)

## Aufbau

```
Kettler ERGO C12 ──USB──► RPi Zero W ~~BLE~~► Garmin Forerunner 965
                          (Bridge)
```

## Schritt-für-Schritt

### 1. Raspberry Pi OS flashen

- [Raspberry Pi Imager](https://www.raspberrypi.com/software/) herunterladen
- "Raspberry Pi OS Lite (32-bit)" auswählen
- Im Imager unter ⚙ Einstellungen:
  - SSH aktivieren
  - WLAN konfigurieren (SSID + Passwort)
  - Hostname: `kettler` (optional)
- Auf SD-Karte flashen

### 2. Dateien auf den Pi kopieren

```bash
scp -r rpi/* pi@kettler.local:~/kettler/
```

Oder: SD-Karte am PC mounten und Dateien in `/home/pi/kettler/` kopieren.

### 3. Setup ausführen

```bash
ssh pi@kettler.local
cd ~/kettler
chmod +x setup.sh
sudo ./setup.sh
sudo reboot
```

### 4. Kettler anschließen

- Kettler ERGO C12 per USB an den RPi anschließen (OTG-Adapter nötig!)
- Der Kettler erscheint als `/dev/ttyACM0`

### 5. Bridge starten

```bash
# Manuell (zum Testen):
sudo python3 ~/kettler/kettler_ble_bridge_rpi.py --port /dev/ttyACM0

# Oder mit Dummy-Daten (ohne Ergometer):
sudo python3 ~/kettler/kettler_ble_bridge_rpi.py --dummy

# Oder als Service (startet automatisch beim Booten):
sudo systemctl start kettler-ble
```

### 6. Garmin koppeln

1. Bridge läuft → "📡 BLE Advertising als 'Kettler Bridge'"
2. Garmin Forerunner 965:
   - **Einstellungen → Sensoren & Zubehör → Neu hinzufügen**
   - **Alle durchsuchen** wählen
   - "Kettler Bridge" auswählen → Koppeln
3. Indoor Rad Aktivität starten → Watt, Kadenz, Speed werden angezeigt

## Fehlerbehebung

| Problem | Lösung |
|---------|--------|
| `/dev/ttyACM0` nicht vorhanden | USB-Kabel prüfen, `dmesg \| tail` checken |
| Garmin findet nichts | `sudo btmgmt info` → "current settings: le" muss stehen |
| Service startet nicht | `sudo journalctl -u kettler-ble -f` für Logs |
| Bluetooth hängt | `sudo hciconfig hci0 reset` |
