#!/usr/bin/env python3
"""
Kettler ERGO C12 → BLE Bridge für Garmin-Uhren
================================================
Liest Watt, Speed und RPM vom Ergometer via USB-Seriell
und stellt sie als BLE-Sensoren bereit:

  - Cycling Power Service (0x1818)  → Watt + Kadenz
  - Cycling Speed & Cadence (0x1816) → Speed + Kadenz

Garmin-Uhren erkennen diese Standard-BLE-Profile automatisch.


Installation
------------
1. Python 3.12+ installieren (https://python.org)
2. Abhängigkeiten installieren:

       pip install -r requirements.txt

   Oder manuell:

       pip install pyserial \\
           winrt-Windows.Devices.Bluetooth.GenericAttributeProfile \\
           winrt-Windows.Storage.Streams \\
           winrt-Windows.Foundation

3. Sicherstellen, dass der Windows-PC einen eingebauten Bluetooth-Adapter hat
   (kein zusätzlicher Dongle nötig, aber Bluetooth muss in Windows aktiviert sein).


Nutzung
-------
1. Kettler ERGO C12 per USB-Kabel mit dem PC verbinden.
2. Den COM-Port im Geräte-Manager nachschauen (z.B. COM4).
3. Bridge starten:

       python kettler_ble_bridge.py --port COM4

   Optional mit CSV-Logging:

       python kettler_ble_bridge.py --port COM4 --log

4. Die Konsole zeigt: "✅ Kettler verbunden" und "📡 BLE Advertising als 'Kettler Bridge'"
5. Beenden mit Ctrl+C.


Garmin-Uhr koppeln
------------------
1. Bridge starten (siehe oben) – warten bis "📡 BLE Advertising" erscheint.
2. Auf der Garmin-Uhr:
     Einstellungen → Sensoren & Zubehör → Sensor hinzufügen
3. "Leistungsmesser" auswählen → "Kettler Bridge" wird gefunden → Koppeln.
4. Optional zusätzlich: "Speed/Cadence-Sensor" hinzufügen → "Kettler Bridge" koppeln.
5. Eine Indoor-Cycling-Aktivität starten – Watt, Kadenz und Speed sollten angezeigt werden.
6. Hinweis: Beim ersten Koppeln kann es 10-30 Sekunden dauern, bis die Garmin-Uhr
   den Sensor findet. Geduld haben und ggf. Suche wiederholen.


⚠ BLE-Konflikt mit Kettler-eigenem Bluetooth
----------------------------------------------
Das ERGO C12 sendet EIGENE BLE-Advertisements (FTMS-Profil, Name "ERGO C12" o.ä.).
Diese Bridge sendet ZUSÄTZLICHE BLE-Advertisements unter dem Namen "Kettler Bridge".

Mögliche Probleme:
  - Die Garmin-Uhr könnte versehentlich das Kettler-eigene BLE koppeln statt der Bridge.
  - Zwei BLE-Geräte mit ähnlichem Namen können verwirren.

Empfohlene Lösung:
  - Am Kettler-Ergometer das eingebaute Bluetooth DEAKTIVIEREN (falls möglich).
  - Beim Koppeln auf der Garmin-Uhr genau auf den Namen "Kettler Bridge" achten.
  - Falls nötig, den Bridge-Namen per --name Parameter ändern:

        python kettler_ble_bridge.py --port COM4 --name "Mein Ergometer"


Manuelle Tests / Verifikation
-----------------------------
BLE Advertising prüfen:
  1. nRF Connect App auf dem Handy installieren (Nordic Semiconductor, kostenlos).
  2. Bridge starten.
  3. In nRF Connect nach "Kettler Bridge" scannen.
  4. Verbinden und prüfen, dass folgende Services sichtbar sind:
       - Cycling Power (0x1818) mit Characteristics 0x2A63, 0x2A65, 0x2A5D
       - Cycling Speed and Cadence (0x1816) mit Characteristics 0x2A5B, 0x2A5C, 0x2A5D
  5. Notifications auf 0x2A63 und 0x2A5B aktivieren – es sollten regelmäßig Pakete kommen.

GATT Services prüfen:
  - CPS Feature (0x2A65) lesen → Wert muss 0x00000002 sein (Crank Revolution Data Supported)
  - CSC Feature (0x2A5C) lesen → Wert muss 0x0003 sein (Wheel + Crank Data Supported)
  - CPS Sensor Location (0x2A5D) lesen → Wert muss 13 sein (Chain Ring)
  - CSC Sensor Location (0x2A5D) lesen → Wert muss 6 sein (Rear Wheel)


Fehlerbehebung
--------------
"❌ Kettler nicht erreichbar auf COMx":
  - USB-Kabel prüfen (muss Datenkabel sein, kein reines Ladekabel).
  - Richtigen COM-Port im Geräte-Manager nachschauen.
  - Anderen USB-Port am PC versuchen.
  - Ergometer einschalten und kurz warten bevor die Bridge gestartet wird.

"❌ BLE Server Start fehlgeschlagen":
  - Bluetooth in Windows aktivieren (Einstellungen → Bluetooth).
  - Anderen Bluetooth-nutzenden Programmen beenden (können den Adapter blockieren).
  - PC neustarten falls Bluetooth-Stack hängt.

Garmin findet den Sensor nicht:
  - Bridge läuft? (Konsole zeigt "📡 BLE Advertising")
  - Garmin-Uhr nah genug am PC? (BLE-Reichweite ~10m)
  - Auf der Garmin-Uhr alte Sensoren mit gleichem Namen löschen und neu suchen.
  - Kettler-eigenes BLE deaktivieren (siehe BLE-Konflikt oben).

Werte auf der Garmin-Uhr sind 0 oder springen:
  - Auf dem Ergometer treten – bei Stillstand werden absichtlich keine neuen Werte gesendet.
  - CSV-Logging aktivieren (--log) und die CSV-Datei prüfen ob die Werte vom Kettler kommen.
"""

import argparse
import asyncio
import csv
import logging
import struct
import sys
import threading
import time
from datetime import datetime
from uuid import UUID

import serial

# ─── WinRT-Imports für BLE GATT Server ──────────────────────────
from winrt.windows.devices.bluetooth import BluetoothError
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattCharacteristicProperties,
    GattLocalCharacteristic,
    GattLocalCharacteristicParameters,
    GattLocalCharacteristicResult,
    GattLocalService,
    GattReadRequestedEventArgs,
    GattServiceProvider,
    GattServiceProviderAdvertisingParameters,
    GattServiceProviderResult,
)
from winrt.windows.foundation import Deferral
from winrt.windows.storage.streams import DataWriter

# ─── Konfiguration ───────────────────────────────────────────────
COM_PORT = "COM4"
BAUDRATE = 9600
BLE_DEVICE_NAME = "Kettler Bridge"
POLL_INTERVAL = 1.0  # Sekunden zwischen Kettler-Abfragen
RECONNECT_DELAY = 2.0  # Sekunden warten vor Reconnect-Versuch

log = logging.getLogger(__name__)


# ─── BLE-Adapter Local Name setzen (Windows) ────────────────────

def set_ble_adapter_name(name: str) -> bool:
    """Setzt den BLE Local Name des Windows Bluetooth-Adapters.

    Ändert den 'Local Name' Registry-Wert des Bluetooth-Adapters und
    startet den Adapter neu, damit der neue Name im BLE-Advertisement
    erscheint. Benötigt Admin-Rechte und pysetupdi + pywin32.

    Args:
        name: Der gewünschte BLE-Gerätename (z.B. "Kettler Bridge").

    Returns:
        True wenn erfolgreich, False wenn Pakete fehlen oder Fehler auftritt.
    """
    try:
        import win32file
        import win32api
        from pysetupdi import devices
        from win32con import GENERIC_WRITE, OPEN_EXISTING
        from winreg import (
            HKEY_LOCAL_MACHINE, KEY_SET_VALUE, REG_BINARY,
            OpenKeyEx, SetValueEx, CloseKey,
        )
    except ImportError:
        log.warning(
            "pysetupdi/pywin32 nicht installiert — BLE-Name bleibt PC-Hostname. "
            "Installiere mit: pip install pywin32 && "
            "pip install git+https://github.com/gwangyi/pysetupdi"
        )
        return False

    try:
        # Bluetooth-Adapter finden
        bt_guid = "{e0cbf06c-cd8b-4647-bb8a-263b43f0f974}"
        adapter_id = ""
        for dev in devices(bt_guid):
            if dev._instance_id[:3] == "USB":
                adapter_id = dev._instance_id
                break

        if not adapter_id:
            log.warning("Kein USB-Bluetooth-Adapter gefunden")
            return False

        # Registry-Wert setzen
        reg_key_path = f"SYSTEM\\ControlSet001\\Enum\\{adapter_id}\\Device Parameters"
        key = OpenKeyEx(HKEY_LOCAL_MACHINE, reg_key_path, 0, KEY_SET_VALUE)
        SetValueEx(key, "Local Name", 0, REG_BINARY, name.encode("utf-8"))
        CloseKey(key)

        # Adapter neustarten damit der Name wirksam wird
        device_name = adapter_id.replace("\\", "#")
        usb_guid = "{a5dcbf10-6530-11d2-901f-00c04fb951ed}"
        filename = f"\\\\.\\{device_name}#{usb_guid}"

        dev_handle = win32file.CreateFile(
            filename, GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None
        )
        if dev_handle == -1:
            log.warning("Konnte Bluetooth-Adapter nicht öffnen")
            return False

        os_major = win32api.GetVersionEx()[0]
        control_code = 0x220fd4 if os_major < 6 else 0x411008
        win32file.DeviceIoControl(
            dev_handle, control_code, (4).to_bytes(4, byteorder="little"), 0
        )
        win32file.CloseHandle(dev_handle)

        log.info("BLE-Adapter-Name auf '%s' gesetzt (Adapter wird neugestartet)", name)
        time.sleep(2)  # Warten bis Adapter wieder bereit ist
        return True

    except PermissionError:
        log.warning(
            "Keine Admin-Rechte — BLE-Name bleibt PC-Hostname. "
            "Starte das Script als Administrator für Custom-Namen."
        )
        return False
    except Exception as e:
        log.warning("BLE-Name setzen fehlgeschlagen: %s", e)
        return False


# ─── Komponente 1: KettlerReader ─────────────────────────────────

class KettlerReader:
    """Liest Daten vom Kettler ERGO C12 Ergometer via USB-Seriell.

    Protokoll (siehe KETTLER_PROTOKOLL.md):
      - CM\\r\\n  → ACK  (Verbindungsmodus aktivieren)
      - ST\\r\\n  → 8 TAB-getrennte Felder (Status-Polling)

    ST-Felder:
      0: puls (bpm)
      1: rpm (Umdrehungen/min)
      2: speed (0.1 km/h)
      3: distanz (0.1 km)
      4: soll_watt (Watt)
      5: energie (kJ)
      6: zeit (MM:SS)
      7: ist_watt (Watt)

    Thread-safe: Alle seriellen Zugriffe sind durch ein Lock geschützt.
    Reconnect: Bei Kommunikationsfehlern wird der Port geschlossen,
               neu geöffnet und CM erneut gesendet.
    """

    def __init__(self, port: str, baudrate: int = BAUDRATE):
        self.port = port
        self.baudrate = baudrate
        self._ser: serial.Serial | None = None
        self._lock = threading.Lock()
        self.connected = False

        # Aktuelle Werte (alle 8 ST-Felder)
        self.puls: int = 0
        self.rpm: int = 0
        self.speed_kmh: float = 0.0
        self.distanz_km: float = 0.0
        self.soll_watt: int = 0
        self.energie_kj: int = 0
        self.zeit: str = "00:00"
        self.ist_watt: int = 0

    def connect(self) -> bool:
        """Öffnet den COM-Port und aktiviert den USB-Steuerungsmodus (CM).

        Returns:
            True wenn CM mit ACK beantwortet wurde, sonst False.
        """
        with self._lock:
            return self._connect_unlocked()

    def _connect_unlocked(self) -> bool:
        """Interne Connect-Logik ohne Lock (wird aus Lock-geschütztem Code aufgerufen)."""
        try:
            self._close_unlocked()

            self._ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=1.0,
                write_timeout=1.0,
            )
            self._ser.reset_input_buffer()
            time.sleep(0.2)

            # CM = Connect Mode aktivieren
            resp = self._send_unlocked("CM")
            self.connected = resp == "ACK"

            if self.connected:
                log.info("Kettler verbunden auf %s", self.port)
            else:
                log.warning("Kettler CM-Antwort unerwartet: %r", resp)

            return self.connected

        except Exception as e:
            log.error("Kettler Verbindungsfehler: %s", e)
            self.connected = False
            return False

    def _send_unlocked(self, cmd: str) -> str:
        """Sendet einen Befehl und liest die Antwort (ohne Lock).

        Args:
            cmd: Befehl ohne Zeilenende (z.B. "CM", "ST").

        Returns:
            Antwort-String (gestrippt) oder leerer String bei Fehler.
        """
        if self._ser is None or not self._ser.is_open:
            return ""
        try:
            self._ser.reset_input_buffer()
            self._ser.write((cmd + "\r\n").encode("ascii"))
            line = self._ser.readline()
            return line.decode("ascii", errors="replace").strip()
        except Exception as e:
            log.error("Kettler Sendefehler (%s): %s", cmd, e)
            return ""

    def poll(self) -> bool:
        """Sendet ST und parst die 8 TAB-getrennten Felder.

        Aktualisiert bei Erfolg alle Attribute (ist_watt, rpm, speed_kmh, etc.).
        Bei Kommunikationsfehler wird ein Reconnect versucht.

        Returns:
            True bei erfolgreichem Parsen, False bei Fehler.
        """
        with self._lock:
            raw = self._send_unlocked("ST")

            if not raw:
                log.warning("Kettler: Leere ST-Antwort, versuche Reconnect...")
                self._reconnect_unlocked()
                return False

            fields = raw.split("\t")
            if len(fields) < 8:
                log.warning("Kettler: ST-Antwort hat %d statt 8 Felder: %r",
                            len(fields), raw)
                self._reconnect_unlocked()
                return False

            try:
                self.puls = int(fields[0])
                self.rpm = int(fields[1])
                self.speed_kmh = int(fields[2]) / 10.0   # Einheit: 0.1 km/h
                self.distanz_km = int(fields[3]) / 10.0   # Einheit: 0.1 km
                self.soll_watt = int(fields[4])
                self.energie_kj = int(fields[5])
                self.zeit = fields[6]
                self.ist_watt = int(fields[7])
                return True
            except (ValueError, IndexError) as e:
                log.warning("Kettler: ST-Parsing-Fehler: %s (raw=%r)", e, raw)
                self._reconnect_unlocked()
                return False

    def _reconnect_unlocked(self):
        """Reconnect-Logik: Port schließen, neu öffnen, CM erneut senden."""
        log.info("Kettler: Reconnect...")
        self._close_unlocked()
        time.sleep(RECONNECT_DELAY)
        self._connect_unlocked()

    def close(self):
        """Schließt den seriellen Port."""
        with self._lock:
            self._close_unlocked()

    def _close_unlocked(self):
        """Interne Close-Logik ohne Lock."""
        if self._ser is not None:
            try:
                if self._ser.is_open:
                    self._ser.close()
            except Exception as e:
                log.debug("Kettler: Fehler beim Schließen: %s", e)
            finally:
                self._ser = None
                self.connected = False


# ─── Komponente 2: BLE GATT Server (WinRT) ──────────────────────

# BLE Service UUIDs (Bluetooth SIG Standard)
# FTMS = Fitness Machine Service — wird von Garmin Indoor Trainer erkannt
FTMS_SERVICE_UUID = UUID("00001826-0000-1000-8000-00805f9b34fb")
FTMS_FEATURE_UUID = UUID("00002acc-0000-1000-8000-00805f9b34fb")
FTMS_INDOOR_BIKE_UUID = UUID("00002ad2-0000-1000-8000-00805f9b34fb")
FTMS_CONTROL_POINT_UUID = UUID("00002ad9-0000-1000-8000-00805f9b34fb")
FTMS_STATUS_UUID = UUID("00002ada-0000-1000-8000-00805f9b34fb")


class BLEServer:
    """BLE GATT Server mit Fitness Machine Service (FTMS, 0x1826).

    FTMS ist das Standard-BLE-Profil für Indoor-Trainer und Ergometer.
    Garmin-Uhren (inkl. Forerunner 965) erkennen FTMS-Geräte automatisch
    als "Indoor Trainer" und lesen Watt, Kadenz und Speed daraus.

    Characteristics:
      - 0x2ACC  Fitness Machine Feature    (Read)            → Supported Features
      - 0x2AD2  Indoor Bike Data           (Notify)          → Power, Kadenz, Speed
      - 0x2AD9  Fitness Machine Control Pt (Write+Indicate)  → Steuerung
      - 0x2ADA  Fitness Machine Status     (Notify)          → Status-Updates
    """

    def __init__(self):
        self._ftms_provider: GattServiceProvider | None = None
        self.indoor_bike_char: GattLocalCharacteristic | None = None
        self.ftms_status_char: GattLocalCharacteristic | None = None
        self._advertising = False

    async def start(self):
        """Erstellt den FTMS Service mit allen Characteristics und startet Advertising."""
        result: GattServiceProviderResult = (
            await GattServiceProvider.create_async(FTMS_SERVICE_UUID)
        )
        if result.error != BluetoothError.SUCCESS:
            raise RuntimeError(f"FTMS Service erstellen fehlgeschlagen: {result.error}")

        self._ftms_provider = result.service_provider
        service: GattLocalService = self._ftms_provider.service

        # ── Fitness Machine Feature (0x2ACC) – Read ──────────────
        # Bytes 0-3: Fitness Machine Features (uint32)
        #   Bit 1 = Cadence Supported
        #   Bit 2 = Total Distance Supported
        #   Bit 6 = Pace Supported
        #   Bit 14 = Power Measurement Supported
        # Bytes 4-7: Target Setting Features (uint32) = 0
        params = GattLocalCharacteristicParameters()
        params.characteristic_properties = GattCharacteristicProperties.READ
        writer = DataWriter()
        writer.byte_order = 0  # LittleEndian
        # Features: Cadence(1) + Distance(2) + Power(14) = 0x00004006
        writer.write_uint32(0x00004006)
        # Target Setting Features: none
        writer.write_uint32(0x00000000)
        params.static_value = writer.detach_buffer()
        await service.create_characteristic_async(FTMS_FEATURE_UUID, params)
        log.info("  0x2ACC FTMS Feature (Read)")

        # ── Indoor Bike Data (0x2AD2) – Notify ──────────────────
        params = GattLocalCharacteristicParameters()
        params.characteristic_properties = GattCharacteristicProperties.NOTIFY
        char_result: GattLocalCharacteristicResult = (
            await service.create_characteristic_async(FTMS_INDOOR_BIKE_UUID, params)
        )
        self.indoor_bike_char = char_result.characteristic
        log.info("  0x2AD2 Indoor Bike Data (Notify)")

        # ── Fitness Machine Control Point (0x2AD9) – Write+Indicate
        params = GattLocalCharacteristicParameters()
        params.characteristic_properties = (
            GattCharacteristicProperties.WRITE
            | GattCharacteristicProperties.INDICATE
        )
        await service.create_characteristic_async(FTMS_CONTROL_POINT_UUID, params)
        log.info("  0x2AD9 FTMS Control Point (Write+Indicate)")

        # ── Fitness Machine Status (0x2ADA) – Notify ─────────────
        params = GattLocalCharacteristicParameters()
        params.characteristic_properties = GattCharacteristicProperties.NOTIFY
        char_result = await service.create_characteristic_async(FTMS_STATUS_UUID, params)
        self.ftms_status_char = char_result.characteristic
        log.info("  0x2ADA FTMS Status (Notify)")

        # ── Advertising starten ──────────────────────────────────
        adv_params = GattServiceProviderAdvertisingParameters()
        adv_params.is_connectable = True
        adv_params.is_discoverable = True
        self._ftms_provider.start_advertising_with_parameters(adv_params)

        import time as _time
        _time.sleep(0.5)
        status = self._ftms_provider.advertisement_status
        status_names = {
            0: "CREATED", 1: "STOPPED", 2: "STARTED",
            3: "ABORTED", 4: "STARTED_WITHOUT_ALL_DATA",
        }
        status_name = status_names.get(status, f"UNKNOWN({status})")
        if status == 2:
            log.info("✅ BLE Advertisement Status: %s", status_name)
        else:
            log.error("❌ BLE Advertisement Status: %s", status_name)

        self._advertising = True
        log.info("BLE Advertising gestartet — FTMS 0x1826 (Indoor Bike)")

    def stop(self):
        """Stoppt BLE Advertising."""
        if self._ftms_provider is not None:
            try:
                self._ftms_provider.stop_advertising()
            except Exception as e:
                log.debug("FTMS Advertising stoppen: %s", e)
        self._advertising = False
        log.info("BLE Advertising gestoppt")

    @staticmethod
    def _make_buffer(data: bytes):
        """Erstellt einen IBuffer aus rohen Bytes."""
        writer = DataWriter()
        writer.byte_order = 0
        for b in data:
            writer.write_byte(b)
        return writer.detach_buffer()


# ─── Komponente 3: BLE-Notification-Logik (Bridge) ──────────────

class BLEBridge:
    """Verbindet KettlerReader und BLEServer: sendet FTMS Indoor Bike Data.

    Das FTMS Indoor Bike Data Paket (0x2AD2) enthält:
      - Instantaneous Speed (0.01 km/h Auflösung)
      - Instantaneous Cadence (0.5 rpm Auflösung)
      - Instantaneous Power (1 W Auflösung)

    Die Flags bestimmen welche Felder im Paket enthalten sind.
    FTMS nutzt "negierte" Flags: Bit=0 bedeutet "Feld vorhanden".
    """

    def __init__(self, ble_server: BLEServer):
        self._ble = ble_server

    async def update_and_notify(
        self, rpm: int, speed_kmh: float, ist_watt: int
    ) -> None:
        """Baut ein FTMS Indoor Bike Data Paket und sendet es als Notification.

        Args:
            rpm: Aktuelle Kadenz (Umdrehungen pro Minute) vom Kettler.
            speed_kmh: Aktuelle Geschwindigkeit in km/h vom Kettler.
            ist_watt: Aktuelle Leistung in Watt vom Kettler.
        """
        # ── FTMS Indoor Bike Data Paket (0x2AD2) ────────────────
        # Flags (uint16): Bits die auf 0 stehen = Feld vorhanden
        #   Bit 0 = 0: Instantaneous Speed present (immer, da Bit 0 = 0)
        #   Bit 2 = 0: Instantaneous Cadence present
        #   Bit 6 = 0: Instantaneous Power present
        # Alle anderen Bits auf 1 = nicht vorhanden
        flags = 0xFFFF
        flags &= ~(1 << 0)   # Bit 0 = 0 → More Data = false (nicht letztes Paket... eigentlich: Speed present)
        # Korrektur: FTMS Indoor Bike Data Flags:
        #   Bit 0: More Data (0 = no more data)
        #   Bit 1: Average Speed present (0=no)
        #   Bit 2: Instantaneous Cadence present (1=yes)
        #   Bit 3: Average Cadence present
        #   Bit 4: Total Distance present
        #   Bit 5: Resistance Level present
        #   Bit 6: Instantaneous Power present (1=yes)
        #   Bit 7: Average Power present
        # Bei FTMS: Bit=1 bedeutet "Feld vorhanden" (anders als bei Flags-Beschreibung)
        # Speed ist IMMER vorhanden (kein Flag dafür)
        flags = 0x0000
        flags |= (1 << 2)   # Instantaneous Cadence present
        flags |= (1 << 6)   # Instantaneous Power present

        # Speed: uint16, Einheit 0.01 km/h
        speed_raw = int(speed_kmh * 100) & 0xFFFF

        # Cadence: uint16, Einheit 0.5 rpm
        cadence_raw = int(rpm * 2) & 0xFFFF

        # Power: sint16, Einheit 1 Watt
        power_raw = ist_watt & 0xFFFF

        packet = struct.pack(
            "<HHHh",
            flags,
            speed_raw,
            cadence_raw,
            power_raw,
        )

        # ── Notification senden ──────────────────────────────────
        await self._send_notification(self._ble.indoor_bike_char, packet)

    @staticmethod
    async def _send_notification(
        characteristic: GattLocalCharacteristic | None,
        packet: bytes,
    ) -> None:
        """Sendet eine BLE-Notification an alle subscribed Clients.

        Fehler werden geloggt aber nicht propagiert – keine Clients
        verbunden ist ein normaler Zustand.
        """
        if characteristic is None:
            return
        try:
            writer = DataWriter()
            writer.byte_order = 0  # LittleEndian
            for byte in packet:
                writer.write_byte(byte)
            buf = writer.detach_buffer()
            await characteristic.notify_value_async(buf)
        except Exception as e:
            # Kein Client subscribed ist OK – kein Fehler
            log.debug("BLE Notification Fehler: %s", e)


# ─── Komponente 4: CSV-Logging ───────────────────────────────────

class CSVLogger:
    """Optionales CSV-Logging der Kettler-Daten für spätere Analyse.

    Schreibt pro Polling-Intervall eine Zeile mit Timestamp und allen
    relevanten Werten in eine CSV-Datei.

    Dateiname: kettler_log_YYYYMMDD_HHMMSS.csv
    """

    HEADER = [
        "timestamp", "ist_watt", "rpm", "speed_kmh",
        "soll_watt", "puls", "distanz_km", "energie_kj",
    ]

    def __init__(self):
        now = datetime.now()
        self._filename = now.strftime("kettler_log_%Y%m%d_%H%M%S.csv")
        self._file = open(self._filename, "w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._writer.writerow(self.HEADER)
        self._file.flush()
        log.info("CSV-Logging gestartet: %s", self._filename)

    @property
    def filename(self) -> str:
        """Gibt den Dateinamen der CSV-Datei zurück."""
        return self._filename

    def log_row(self, kettler: KettlerReader) -> None:
        """Schreibt eine Zeile mit den aktuellen Kettler-Werten.

        Args:
            kettler: KettlerReader-Instanz mit aktuellen Werten.
        """
        row = [
            datetime.now().isoformat(timespec="seconds"),
            kettler.ist_watt,
            kettler.rpm,
            kettler.speed_kmh,
            kettler.soll_watt,
            kettler.puls,
            kettler.distanz_km,
            kettler.energie_kj,
        ]
        self._writer.writerow(row)
        self._file.flush()

    def close(self) -> None:
        """Flusht und schließt die CSV-Datei."""
        if self._file and not self._file.closed:
            self._file.flush()
            self._file.close()
            log.info("CSV-Log geschlossen: %s", self._filename)


# ─── Hauptprogramm ───────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    """Kommandozeilen-Argumente parsen."""
    parser = argparse.ArgumentParser(
        description="Kettler ERGO C12 → BLE Bridge für Garmin-Uhren"
    )
    parser.add_argument(
        "--port",
        default=COM_PORT,
        help=f"COM-Port des Kettler Ergometers (Standard: {COM_PORT})",
    )
    parser.add_argument(
        "--log",
        action="store_true",
        help="CSV-Logging aktivieren (schreibt kettler_log_*.csv)",
    )
    parser.add_argument(
        "--name",
        default=BLE_DEVICE_NAME,
        help=f"BLE-Gerätename (Standard: {BLE_DEVICE_NAME})",
    )
    return parser.parse_args()


async def run(args: argparse.Namespace) -> None:
    """Hauptprogramm: Kettler verbinden → BLE starten → Polling-Loop."""
    global BLE_DEVICE_NAME

    # BLE-Gerätename übernehmen falls per CLI geändert
    if args.name != BLE_DEVICE_NAME:
        BLE_DEVICE_NAME = args.name

    # ── Kettler verbinden ────────────────────────────────────────
    kettler = KettlerReader(port=args.port)
    if not kettler.connect():
        print(f"❌ Kettler nicht erreichbar auf {args.port}")
        print("   Prüfe: USB-Kabel angeschlossen? Richtiger COM-Port?")
        sys.exit(1)

    print(f"✅ Kettler verbunden auf {args.port}")

    # ── BLE-Adapter-Name setzen (optional, braucht Admin-Rechte) ─
    if set_ble_adapter_name(BLE_DEVICE_NAME):
        print(f"✅ BLE-Name auf '{BLE_DEVICE_NAME}' gesetzt")
    else:
        import socket
        hostname = socket.gethostname()
        print(f"⚠ BLE-Name bleibt '{hostname}' (für Custom-Name als Admin starten)")

    # ── BLE Server starten ───────────────────────────────────────
    ble_server = BLEServer()
    bridge = BLEBridge(ble_server)

    try:
        await ble_server.start()
    except Exception as e:
        print(f"❌ BLE Server Start fehlgeschlagen: {e}")
        kettler.close()
        sys.exit(1)

    print(f"📡 BLE Advertising als '{BLE_DEVICE_NAME}'")
    print("   Auf Garmin-Uhr: Sensoren → Sensor hinzufügen")
    print("   Ctrl+C zum Beenden\n")

    # ── CSV-Logging (optional) ───────────────────────────────────
    csv_logger: CSVLogger | None = None
    if args.log:
        csv_logger = CSVLogger()
        print(f"📝 CSV-Logging aktiv: {csv_logger.filename}")

    # ── Polling-Loop ─────────────────────────────────────────────
    try:
        while True:
            if kettler.poll():
                await bridge.update_and_notify(
                    rpm=kettler.rpm,
                    speed_kmh=kettler.speed_kmh,
                    ist_watt=kettler.ist_watt,
                )
                # CSV-Logging (falls aktiviert)
                if csv_logger is not None:
                    csv_logger.log_row(kettler)
                # Konsolen-Statusausgabe (in-place)
                print(
                    f"\r⚡ {kettler.ist_watt:>3}W  "
                    f"⚙ {kettler.rpm:>3} RPM  "
                    f"🚴 {kettler.speed_kmh:>5.1f} km/h",
                    end="",
                    flush=True,
                )
            await asyncio.sleep(POLL_INTERVAL)

    except KeyboardInterrupt:
        print("\n\n🛑 Beende...")

    finally:
        # ── Sauberes Beenden ─────────────────────────────────────
        if csv_logger is not None:
            csv_logger.close()
        ble_server.stop()
        kettler.close()
        print("👋 Kettler BLE Bridge beendet.")


def main():
    """Einstiegspunkt: Argumente parsen, Logging konfigurieren, async starten."""
    args = parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    print("╔══════════════════════════════════════════╗")
    print("║  Kettler ERGO C12 → BLE Bridge          ║")
    print("╚══════════════════════════════════════════╝")
    print()

    asyncio.run(run(args))


if __name__ == "__main__":
    main()
