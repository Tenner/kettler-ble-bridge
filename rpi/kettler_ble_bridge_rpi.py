#!/usr/bin/env python3
"""
Kettler ERGO C12 → BLE Bridge für Garmin-Uhren (Raspberry Pi)
================================================================
Liest Watt und RPM vom Ergometer via USB-Seriell und stellt sie als
BLE Cycling Power Sensor (0x1818) bereit.

Garmin-Uhren erkennen 0x1818 nativ als "Leistungsmesser".
Überträgt: Watt (Instantaneous Power) + Kadenz (Crank Revolution Data).

Nutzung:
    sudo python3 kettler_ble_bridge_rpi.py --port /dev/ttyACM0
    sudo python3 kettler_ble_bridge_rpi.py --dummy
"""

import argparse
import logging
import signal
import struct
import sys
import threading
import time

import serial

log = logging.getLogger(__name__)

COM_PORT = "/dev/ttyACM0"
BAUDRATE = 9600
BLE_DEVICE_NAME = "Kettler Bridge"
POLL_INTERVAL = 1.0
RECONNECT_DELAY = 2.0


# ─── KettlerReader ───────────────────────────────────────────────

class KettlerReader:
    def __init__(self, port, baudrate=BAUDRATE):
        self.port = port
        self.baudrate = baudrate
        self._ser = None
        self._lock = threading.Lock()
        self.connected = False
        self.puls = 0
        self.rpm = 0
        self.speed_kmh = 0.0
        self.distanz_km = 0.0
        self.soll_watt = 0
        self.energie_kj = 0
        self.zeit = "00:00"
        self.ist_watt = 0

    def connect(self):
        with self._lock:
            return self._connect_unlocked()

    def _connect_unlocked(self):
        try:
            self._close_unlocked()
            self._ser = serial.Serial(
                port=self.port, baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE, timeout=1.0, write_timeout=1.0,
            )
            self._ser.reset_input_buffer()
            time.sleep(0.2)
            # KEIN CM-Befehl! Im CM-Modus übernimmt USB die Widerstandssteuerung
            # und die Display-Tasten am Kettler werden ignoriert.
            # Ohne CM können wir trotzdem ST zum Lesen nutzen.
            resp = self._send_unlocked("ST")
            self.connected = len(resp.split("\t")) >= 8
            if self.connected:
                log.info("Kettler verbunden auf %s (passiver Modus)", self.port)
            return self.connected
        except Exception as e:
            log.error("Kettler Verbindungsfehler: %s", e)
            self.connected = False
            return False

    def _send_unlocked(self, cmd):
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

    def poll(self):
        with self._lock:
            raw = self._send_unlocked("ST")
            if not raw:
                self._reconnect_unlocked()
                return False
            fields = raw.split("\t")
            if len(fields) < 8:
                self._reconnect_unlocked()
                return False
            try:
                self.puls = int(fields[0])
                self.rpm = int(fields[1])
                self.speed_kmh = int(fields[2]) / 10.0
                self.distanz_km = int(fields[3]) / 10.0
                self.soll_watt = int(fields[4])
                self.energie_kj = int(fields[5])
                self.zeit = fields[6]
                self.ist_watt = int(fields[7])
                return True
            except (ValueError, IndexError) as e:
                log.warning("ST-Parsing-Fehler: %s", e)
                self._reconnect_unlocked()
                return False

    def _reconnect_unlocked(self):
        log.info("Kettler: Reconnect...")
        self._close_unlocked()
        time.sleep(RECONNECT_DELAY)
        self._connect_unlocked()

    def close(self):
        with self._lock:
            self._close_unlocked()

    def _close_unlocked(self):
        if self._ser is not None:
            try:
                if self._ser.is_open:
                    self._ser.close()
            except Exception:
                pass
            finally:
                self._ser = None
                self.connected = False


# ─── DummyReader ─────────────────────────────────────────────────

class DummyReader:
    def __init__(self):
        import math, random
        self._math = math
        self._random = random
        self._tick = 0
        self.connected = True
        self.puls = 0
        self.rpm = 0
        self.speed_kmh = 0.0
        self.distanz_km = 0.0
        self.soll_watt = 100
        self.energie_kj = 0
        self.zeit = "00:00"
        self.ist_watt = 0
        self._start = time.time()

    def connect(self):
        log.info("Dummy-Modus: Simulierte Daten")
        return True

    def poll(self):
        self._tick += 1
        t = self._tick
        self.rpm = max(0, int(65 + 10 * self._math.sin(t * 0.05)
                               + self._random.gauss(0, 2)))
        if self.rpm > 0:
            target = self.soll_watt * (self.rpm / 70.0)
            self.ist_watt += int((target - self.ist_watt) * 0.3)
            self.ist_watt = max(0, self.ist_watt + int(self._random.gauss(0, 2)))
        self.speed_kmh = self.rpm * 0.11 if self.rpm > 0 else 0.0
        target_puls = 70 + self.ist_watt * 0.4
        self.puls += int((target_puls - self.puls) * 0.02)
        elapsed = int(time.time() - self._start)
        self.zeit = f"{elapsed // 60:02d}:{elapsed % 60:02d}"
        return True

    def close(self):
        pass


# ─── BLE GATT Server (BlueZ/D-Bus) ──────────────────────────────

import dbus
import dbus.exceptions
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

BLUEZ_SERVICE = "org.bluez"
ADAPTER_IFACE = "org.bluez.Adapter1"
LE_ADV_MANAGER_IFACE = "org.bluez.LEAdvertisingManager1"
LE_ADV_IFACE = "org.bluez.LEAdvertisement1"
GATT_MANAGER_IFACE = "org.bluez.GattManager1"
GATT_SERVICE_IFACE = "org.bluez.GattService1"
GATT_CHRC_IFACE = "org.bluez.GattCharacteristic1"
DBUS_OM_IFACE = "org.freedesktop.DBus.ObjectManager"
DBUS_PROP_IFACE = "org.freedesktop.DBus.Properties"

CPS_SERVICE_UUID = "00001818-0000-1000-8000-00805f9b34fb"
CPS_MEASUREMENT_UUID = "00002a63-0000-1000-8000-00805f9b34fb"
CPS_FEATURE_UUID = "00002a65-0000-1000-8000-00805f9b34fb"
CPS_SENSOR_LOCATION_UUID = "00002a5d-0000-1000-8000-00805f9b34fb"


class Advertisement(dbus.service.Object):
    PATH_BASE = "/org/bluez/kettler/advertisement"

    def __init__(self, bus, index, name, service_uuids):
        self.path = f"{self.PATH_BASE}{index}"
        self.bus = bus
        self.ad_type = "peripheral"
        self.local_name = name
        self.service_uuids = service_uuids
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        return {LE_ADV_IFACE: {
            "Type": self.ad_type,
            "LocalName": dbus.String(self.local_name),
            "ServiceUUIDs": dbus.Array(self.service_uuids, signature="s"),
            "IncludeTxPower": dbus.Boolean(False),
        }}

    def get_path(self):
        return dbus.ObjectPath(self.path)

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != LE_ADV_IFACE:
            raise dbus.exceptions.DBusException("org.freedesktop.DBus.Error.InvalidArgs")
        return self.get_properties()[LE_ADV_IFACE]

    @dbus.service.method(LE_ADV_IFACE)
    def Release(self):
        log.info("Advertisement Released")


class Characteristic(dbus.service.Object):
    def __init__(self, bus, index, uuid, flags, service):
        self.path = f"{service.path}/char{index}"
        self.bus = bus
        self.uuid = uuid
        self.flags = flags
        self.service = service
        self.value = []
        self.notifying = False
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        return {GATT_CHRC_IFACE: {
            "Service": self.service.get_path(),
            "UUID": self.uuid,
            "Flags": self.flags,
        }}

    def get_path(self):
        return dbus.ObjectPath(self.path)

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_CHRC_IFACE:
            raise dbus.exceptions.DBusException("org.freedesktop.DBus.Error.InvalidArgs")
        return self.get_properties()[GATT_CHRC_IFACE]

    @dbus.service.method(GATT_CHRC_IFACE, in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, options):
        return self.value

    @dbus.service.method(GATT_CHRC_IFACE, in_signature="aya{sv}")
    def WriteValue(self, value, options):
        self.value = value

    @dbus.service.method(GATT_CHRC_IFACE)
    def StartNotify(self):
        self.notifying = True
        log.info("Notify gestartet: %s", self.uuid)

    @dbus.service.method(GATT_CHRC_IFACE)
    def StopNotify(self):
        self.notifying = False
        log.info("Notify gestoppt: %s", self.uuid)

    @dbus.service.signal(DBUS_PROP_IFACE, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        pass

    def send_notification(self, value):
        if not self.notifying:
            return
        self.value = value
        self.PropertiesChanged(GATT_CHRC_IFACE, {"Value": dbus.Array(value, signature="y")}, [])


class Service(dbus.service.Object):
    PATH_BASE = "/org/bluez/kettler/service"

    def __init__(self, bus, index, uuid, primary=True):
        self.path = f"{self.PATH_BASE}{index}"
        self.bus = bus
        self.uuid = uuid
        self.primary = primary
        self.characteristics = []
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        return {GATT_SERVICE_IFACE: {
            "UUID": self.uuid,
            "Primary": self.primary,
            "Characteristics": dbus.Array([c.get_path() for c in self.characteristics], signature="o"),
        }}

    def get_path(self):
        return dbus.ObjectPath(self.path)

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_SERVICE_IFACE:
            raise dbus.exceptions.DBusException("org.freedesktop.DBus.Error.InvalidArgs")
        return self.get_properties()[GATT_SERVICE_IFACE]

    def add_characteristic(self, characteristic):
        self.characteristics.append(characteristic)


class Application(dbus.service.Object):
    def __init__(self, bus):
        self.path = "/org/bluez/kettler"
        self.services = []
        dbus.service.Object.__init__(self, bus, self.path)

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def add_service(self, service):
        self.services.append(service)

    @dbus.service.method(DBUS_OM_IFACE, out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        response = {}
        for service in self.services:
            response[service.get_path()] = service.get_properties()
            for chrc in service.characteristics:
                response[chrc.get_path()] = chrc.get_properties()
        return response


# ─── GATT Application Setup ─────────────────────────────────────

def create_application(bus):
    app = Application(bus)
    cps = Service(bus, 0, CPS_SERVICE_UUID, primary=True)

    # CPS Feature: Bit 3 = Crank Revolution Data Supported
    feature = Characteristic(bus, 0, CPS_FEATURE_UUID, ["read"], cps)
    feature.value = dbus.Array([dbus.Byte(b) for b in struct.pack("<I", 0x00000008)], signature="y")
    cps.add_characteristic(feature)

    # CPS Measurement (Notify)
    cps_meas = Characteristic(bus, 1, CPS_MEASUREMENT_UUID, ["notify"], cps)
    cps.add_characteristic(cps_meas)

    # Sensor Location: 5 = Left Crank
    sensor_loc = Characteristic(bus, 2, CPS_SENSOR_LOCATION_UUID, ["read"], cps)
    sensor_loc.value = dbus.Array([dbus.Byte(5)], signature="y")
    cps.add_characteristic(sensor_loc)

    app.add_service(cps)
    return app, cps_meas


# ─── BLE Setup Helpers ──────────────────────────────────────────

def find_adapter(bus):
    remote_om = dbus.Interface(bus.get_object(BLUEZ_SERVICE, "/"), DBUS_OM_IFACE)
    for path, interfaces in remote_om.GetManagedObjects().items():
        if LE_ADV_MANAGER_IFACE in interfaces:
            return path
    return None


def setup_adapter(bus, adapter_path, name):
    adapter = dbus.Interface(bus.get_object(BLUEZ_SERVICE, adapter_path), DBUS_PROP_IFACE)
    adapter.Set(ADAPTER_IFACE, "Powered", dbus.Boolean(False))
    time.sleep(0.5)
    adapter.Set(ADAPTER_IFACE, "Alias", dbus.String(name))
    adapter.Set(ADAPTER_IFACE, "Powered", dbus.Boolean(True))
    time.sleep(0.5)
    adapter.Set(ADAPTER_IFACE, "Discoverable", dbus.Boolean(True))
    adapter.Set(ADAPTER_IFACE, "DiscoverableTimeout", dbus.UInt32(0))
    time.sleep(0.5)
    log.info("BLE-Adapter konfiguriert: %s", name)


def register_advertisement(bus, adapter_path, adv):
    ad_manager = dbus.Interface(bus.get_object(BLUEZ_SERVICE, adapter_path), LE_ADV_MANAGER_IFACE)
    ad_manager.RegisterAdvertisement(adv.get_path(), {},
        reply_handler=lambda: log.info("✅ Advertisement registriert"),
        error_handler=lambda e: log.error("❌ Advertisement Fehler: %s", e))


def register_application(bus, adapter_path, app):
    gatt_manager = dbus.Interface(bus.get_object(BLUEZ_SERVICE, adapter_path), GATT_MANAGER_IFACE)
    gatt_manager.RegisterApplication(app.get_path(), {},
        reply_handler=lambda: log.info("✅ GATT Application registriert"),
        error_handler=lambda e: log.error("❌ GATT Fehler: %s", e))


# ─── CPS Packet Builder ─────────────────────────────────────────

class CPSPacketBuilder:
    """Cycling Power Measurement (0x2A63): Watt + Crank Revolution Data."""

    def __init__(self):
        self._cumulative_crank_revs = 0.0
        self._last_crank_int = 0
        self._crank_event_ticks = 0
        self._last_update = time.time()

    def build(self, ist_watt, rpm):
        now = time.time()
        dt = now - self._last_update
        self._last_update = now

        if dt > 0 and dt < 5 and rpm > 0:
            crank_rps = rpm / 60.0
            self._cumulative_crank_revs += crank_rps * dt
            new_int = int(self._cumulative_crank_revs)
            if new_int > self._last_crank_int:
                ticks_per_rev = 1024.0 / crank_rps
                revs_added = new_int - self._last_crank_int
                self._crank_event_ticks += int(ticks_per_rev * revs_added)
                self._last_crank_int = new_int

        flags = (1 << 5)  # Crank Revolution Data Present
        return struct.pack("<HhHH",
                           flags, ist_watt & 0xFFFF,
                           self._last_crank_int & 0xFFFF,
                           self._crank_event_ticks & 0xFFFF)


# ─── Main ────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Kettler BLE Bridge (RPi)")
    parser.add_argument("--port", default=COM_PORT)
    parser.add_argument("--name", default=BLE_DEVICE_NAME)
    parser.add_argument("--dummy", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")

    print("╔══════════════════════════════════════════╗")
    print("║  Kettler ERGO C12 → BLE Bridge (RPi)    ║")
    print("║  Cycling Power Service (0x1818)          ║")
    print("╚══════════════════════════════════════════╝")

    # BLE-Adapter Setup
    import subprocess
    log.info("Setze BLE-Adapter in LE-Only Modus...")
    subprocess.run(["sudo", "rfkill", "unblock", "bluetooth"], check=False)
    time.sleep(0.5)
    subprocess.run(["sudo", "hciconfig", "hci0", "up"], check=False)
    time.sleep(0.5)
    for cmd in [
        ["sudo", "btmgmt", "--index", "0", "bredr", "off"],
        ["sudo", "btmgmt", "--index", "0", "le", "on"],
    ]:
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        except Exception:
            pass
    subprocess.run(["sudo", "hciconfig", "hci0", "noleadv"], check=False)
    time.sleep(1)

    # Kettler verbinden
    kettler = DummyReader() if args.dummy else KettlerReader(port=args.port)
    if not kettler.connect():
        print(f"❌ Kettler nicht erreichbar auf {args.port}")
        sys.exit(1)
    print("✅ Kettler verbunden")

    # D-Bus + BlueZ
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    adapter_path = find_adapter(bus)
    if not adapter_path:
        print("❌ Kein Bluetooth-Adapter gefunden")
        sys.exit(1)

    setup_adapter(bus, adapter_path, args.name)
    app, cps_char = create_application(bus)
    register_application(bus, adapter_path, app)
    adv = Advertisement(bus, 0, args.name, [CPS_SERVICE_UUID])
    register_advertisement(bus, adapter_path, adv)

    print(f"📡 BLE Advertising als '{args.name}'")
    print("   Garmin: Sensoren → Leistungsmesser hinzufügen")
    print("   Ctrl+C zum Beenden\n")

    cps_builder = CPSPacketBuilder()

    def poll_and_notify():
        if kettler.poll():
            packet = cps_builder.build(kettler.ist_watt, kettler.rpm)
            value = dbus.Array([dbus.Byte(b) for b in packet], signature="y")
            cps_char.send_notification(value)
            print(f"\r⚡ {kettler.ist_watt:>3}W  ⚙ {kettler.rpm:>3} RPM", end="", flush=True)
        return True

    GLib.timeout_add(int(POLL_INTERVAL * 1000), poll_and_notify)
    mainloop = GLib.MainLoop()

    def shutdown(sig, frame):
        print("\n\n🛑 Beende...")
        mainloop.quit()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        mainloop.run()
    finally:
        kettler.close()
        print("👋 Kettler BLE Bridge beendet.")


if __name__ == "__main__":
    main()
