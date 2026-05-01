# Kettler ERGO C12 – BLE Bridge

## Kurzbeschreibung

Liest Trainingsdaten (Watt, Kadenz) vom Kettler ERGO C12 Ergometer über USB und sendet sie per Bluetooth LE an eine Garmin-Uhr. Läuft auf einem Raspberry Pi Zero W als Dauerbetrieb-Service.

**Hauptfunktionen:**
- Leistung (Watt) und Trittfrequenz (RPM) live an Garmin Forerunner 965 übertragen
- BLE Cycling Power Service (0x1818) – von Garmin nativ als Leistungsmesser erkannt
- Autostart beim Booten, Auto-Reconnect bei USB-Unterbrechung
- Passiver Modus: Widerstandssteuerung am Ergometer-Display bleibt funktionsfähig

**Zielgruppe:** Entwickler und Betreiber dieses spezifischen Setups (Kettler ERGO C12 + Raspberry Pi + Garmin).

### Kompatible Kettler-Modelle

Erprobt und getestet wurde ausschließlich das **Kettler ERGO C12**. Folgende Modelle nutzen das gleiche oder ein verwandtes USB-Protokoll und sind potenziell kompatibel:

**Gleiche Plattform (GA04B, "Premium Computer") – sehr wahrscheinlich kompatibel:**
- Kettler ERGO C10 (Schwestermodell, gleicher Computer)

**Gleiche Generation (USB CDC, STM32, CM-Befehl) – wahrscheinlich kompatibel:**
- Kettler TOUR 300 / 400 / 600
- Kettler ERGO C6 / C8 / S6 / S8
- Kettler GOLF C2 / C4

**Ältere Modelle (USB über CP21xx, CD statt CM) – kompatibel mit Anpassung:**
- Kettler Ergoracer (USB-Version)
- Kettler Racer S / 7 / 9
- Kettler X1 / X3 / X5 (Crosstrainer)
- Kettler FX1 (RS-232, braucht USB-Adapter)

Für ältere Modelle muss im Code `CM` durch `CD` ersetzt und ggf. die Baudrate angepasst werden. Das ST-Polling und 8-Feld-Format ist identisch.

**Nicht kompatibel:** Kettler HOI-Serie (HOI Ride+, HOI Tour+) – komplett neue Plattform.

## Architekturüberblick

```
Kettler ERGO C12 ──USB /dev/ttyACM0──► Raspberry Pi Zero W ~~BLE~~► Garmin FR 965
                   (ST-Polling 1x/s)   (kettler_ble_bridge_rpi.py)   (Leistungsmesser)
```

**Systemkomponenten:**

| Komponente | Funktion |
|-----------|----------|
| `KettlerReader` | Liest Ergometer-Daten über USB-Seriell (`ST`-Befehl) |
| `CPSPacketBuilder` | Baut BLE Cycling Power Measurement Pakete (0x2A63) |
| BLE GATT Server | BlueZ/D-Bus basierter BLE-Server mit Advertisement |
| `DummyReader` | Simuliert Ergometer-Daten zum Testen ohne Hardware |
| systemd Service | `kettler-ble.service` für Autostart und Restart |

**Abhängigkeiten (Raspberry Pi):**
- Python 3.9+
- `pyserial` – USB-Seriell-Kommunikation
- `python3-dbus`, `python3-gi` – BlueZ D-Bus Bindings
- `bluetooth`, `bluez` – Bluetooth-Stack

## Technischer Aufbau

### Kettler-Kommunikation

Textbasiertes Protokoll über USB CDC (STM32 Virtual COM Port). Details: `KETTLER_PROTOKOLL.md`

- Befehl `ST\r\n` → 8 TAB-getrennte Felder (Puls, RPM, Speed, Distanz, Soll-Watt, Energie, Zeit, Ist-Watt)
- Polling-Intervall: 1 Sekunde
- Kein `CM`-Befehl (passiver Modus) – Ergometer behält Display-Kontrolle über Widerstand

### BLE-Übertragung

Cycling Power Service (0x1818) mit drei Characteristics:

| UUID | Name | Typ | Inhalt |
|------|------|-----|--------|
| 0x2A65 | CPS Feature | Read | `0x00000008` (Crank Rev Data Supported) |
| 0x2A63 | CPS Measurement | Notify | Flags + Power (sint16) + Crank Revs (uint16) + Crank Event Time (uint16) |
| 0x2A5D | Sensor Location | Read | `0x05` (Left Crank) |

**CPS Measurement Paket (8 Bytes):**
```
Byte 0-1: Flags      = 0x0020 (Bit 5: Crank Revolution Data Present)
Byte 2-3: Power      = sint16, Watt
Byte 4-5: Crank Revs = uint16, kumulative Umdrehungen
Byte 6-7: Crank Time = uint16, 1/1024 Sekunden
```

Garmin berechnet Kadenz aus der Differenz von Crank Revs und Crank Time zwischen zwei Paketen. Die Event Time wird pro ganzzahligem Revolution-Übergang als `ticks_per_rev = 1024 / (rpm/60)` berechnet.

### Module

| Datei | Zweck | Plattform |
|-------|-------|-----------|
| `rpi/kettler_ble_bridge_rpi.py` | BLE Bridge (Produktion) | Raspberry Pi |
| `kettler_app.py` | Terminal-Dashboard mit Steuerung | Windows |
| `kettler_dummy.py` | Simulator ohne echtes Ergometer | Windows |
| `kettler_ble_bridge.py` | BLE Bridge (WinRT) | Windows |

## Installation / Setup

### Voraussetzungen

- Raspberry Pi mit BLE (Zero W, Zero 2 W, Pi 3/4/5)
- Micro-USB OTG Adapter (für Kettler USB)
- Raspberry Pi OS (Bookworm oder neuer)
- Kettler ERGO C12 mit USB-Kabel

### Installationsschritte

```bash
# 1. Dateien auf den Pi kopieren
scp rpi/kettler_ble_bridge_rpi.py kettler@<pi-ip>:~/kettler/

# 2. Pakete installieren
sudo apt install -y python3-pip python3-dbus python3-gi bluetooth bluez
sudo pip3 install pyserial --break-system-packages

# 3. Systemd Service einrichten
sudo cat > /etc/systemd/system/kettler-ble.service << 'EOF'
[Unit]
Description=Kettler ERGO C12 BLE Bridge
After=bluetooth.target
Wants=bluetooth.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /home/kettler/kettler/kettler_ble_bridge_rpi.py --port /dev/ttyACM0
Restart=always
RestartSec=10
User=root

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable kettler-ble
```

### Konfiguration

| Parameter | Default | Beschreibung |
|-----------|---------|-------------|
| `--port` | `/dev/ttyACM0` | Serieller Port des Kettler |
| `--name` | `Kettler Bridge` | BLE-Gerätename |
| `--dummy` | aus | Simulierte Daten ohne Ergometer |

## Betrieb

### Start / Stop

```bash
sudo systemctl start kettler-ble      # Starten
sudo systemctl stop kettler-ble       # Stoppen
sudo systemctl restart kettler-ble    # Neustart
sudo systemctl status kettler-ble     # Status
```

Manuell (zum Debuggen):
```bash
sudo python3 ~/kettler/kettler_ble_bridge_rpi.py --port /dev/ttyACM0
sudo python3 ~/kettler/kettler_ble_bridge_rpi.py --dummy
```

### Garmin koppeln

1. Bridge läuft (Status: `active (running)`)
2. Garmin: **Sensoren & Zubehör → Neu hinzufügen → Leistungsmesser**
3. "Kettler Bridge" auswählen → Koppeln
4. Indoor-Rad-Aktivität starten → Watt und Kadenz werden angezeigt

### Logging / Monitoring

```bash
# Live-Log
sudo journalctl -u kettler-ble -f

# Letzte 50 Zeilen
sudo journalctl -u kettler-ble -n 50 --no-pager
```

Relevante Log-Meldungen:

| Meldung | Bedeutung |
|---------|-----------|
| `Kettler verbunden auf /dev/ttyACM0` | USB-Verbindung steht |
| `✅ GATT Application registriert` | BLE-Server läuft |
| `✅ Advertisement registriert` | BLE sichtbar für Garmin |
| `Notify gestartet: 00002a63-...` | Garmin hat sich verbunden |
| `Kettler: Reconnect...` | USB-Verbindung verloren, Neuversuch |

## Fehlerbehandlung

| Problem | Ursache | Lösung |
|---------|---------|--------|
| `could not open port /dev/ttyACM0` | Kettler nicht per USB verbunden | USB-Kabel prüfen, Ergometer einschalten. Service versucht alle 10s erneut. |
| `Kein Bluetooth-Adapter gefunden` | BLE-Adapter nicht verfügbar | `sudo hciconfig hci0 up`, Pi neustarten |
| Garmin findet keinen Sensor | Advertisement nicht aktiv | `sudo systemctl restart kettler-ble`, Garmin Sensorliste löschen und neu suchen |
| Kadenz springt / ist falsch | Timing-Problem | Bridge neu starten, Sensor auf Garmin löschen und neu koppeln |
| Widerstand lässt sich nicht am Display ändern | CM-Modus aktiv | Sollte nicht passieren (passiver Modus). Ergometer aus/ein. |
| SSH nicht erreichbar nach BLE-Reset | btmgmt-Prozesse blockieren System | Pi per Strom neu starten |
| `btmgmt Timeout` im Log | btmgmt hängt (bekanntes BlueZ-Problem) | Wird automatisch gekillt, kein Handlungsbedarf |

## Weiterentwicklung

### Deployment

```bash
# Neue Version auf den Pi laden
scp rpi/kettler_ble_bridge_rpi.py kettler@<pi-ip>:~/kettler/
ssh kettler@<pi-ip> "sudo systemctl restart kettler-ble"
```

### Bekannte Einschränkungen

- **Geschwindigkeit:** Garmin Forerunner 965 zeigt keine Speed vom BLE-Leistungsmesser. Nur GPS-Speed (outdoor) oder gar keine (indoor). Das ist eine Garmin-Firmware-Einschränkung.
- **Smart Trainer:** Die Forerunner 965 unterstützt Smart Trainer nur über ANT+ FE-C, nicht über BLE FTMS. Für Widerstandssteuerung über die Uhr wäre ein ANT+ USB-Stick am Pi nötig.
- **FTMS:** Eine FTMS-Implementierung (0x1826) existiert als Prototyp für Zwift/Wahoo-Steuerung. Nicht im Produktivbetrieb.

### Hinweise für Entwickler

- `CM`-Befehl nicht senden – blockiert die Display-Steuerung am Ergometer
- CPS Measurement Flags: `H` (uint16) für Flags, `h` (sint16) für Power. Reihenfolge im `struct.pack` ist kritisch.
- Crank Event Time: Ticks pro Revolution = `1024 / (rpm/60)`. Nur bei ganzzahligem Revolution-Übergang aktualisieren, sonst berechnet Garmin falsche Kadenz.
- BlueZ `btmgmt` kann hängen – immer mit `Popen` + Timeout + Kill absichern
- Service läuft als `root` (nötig für BLE-Adapter-Zugriff)

### Projektstruktur

```
kettler/
├── KETTLER_PROTOKOLL.md           # Serielles USB-Protokoll (vollständig dokumentiert)
├── README.md                      # Diese Datei
├── kettler_app.py                 # Terminal-Dashboard (Windows, USB direkt)
├── kettler_ble_bridge.py          # BLE Bridge Windows-Version (WinRT)
├── kettler_commands.json          # Befehlsreferenz mit Beispiel-Antworten
├── kettler_dummy.py               # Simulator (Fake-Serial für Tests ohne Ergometer)
├── requirements.txt               # Python-Abhängigkeiten (Windows)
└── rpi/
    ├── kettler_ble_bridge_rpi.py  # BLE Bridge Raspberry Pi (Produktion)
    ├── README.md                  # Kurzanleitung Pi-Setup
    └── setup.sh                   # Automatisches Setup-Script
```
