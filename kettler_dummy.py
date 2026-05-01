#!/usr/bin/env python3
"""
Kettler ERGO C12 – Dummy-Simulator
====================================
Simuliert das serielle Protokoll des Ergometers, sodass kettler_app.py
und kettler_ble_bridge.py ohne echtes Fahrrad getestet werden können.

Startet die App mit einer gefälschten Serial-Verbindung, die realistische
Trainingsdaten generiert (RPM schwankt, Puls steigt langsam, etc.).

Nutzung:
    py -3 kettler_dummy.py              → Terminal-Dashboard (kettler_app.py)
    py -3 kettler_dummy.py --ble        → BLE Bridge (kettler_ble_bridge.py)
    py -3 kettler_dummy.py --ble --log  → BLE Bridge mit CSV-Logging
"""

import argparse
import sys
import time
import math
import random
import threading


# ---------------------------------------------------------------------------
#  Simulations-Engine
# ---------------------------------------------------------------------------

class KettlerSimulator:
    """Simuliert den internen Zustand eines Kettler ERGO C12."""

    def __init__(self):
        self.soll_watt = 25
        self.ist_watt = 0
        self.rpm = 0
        self.speed = 0          # in 0.1 km/h
        self.puls = 0
        self.distanz = 0        # in 0.1 km
        self.energie = 0        # kJ
        self.start_time = time.time()
        self.bl_level = 1
        self._tick = 0

    def update(self):
        """Wird ~1x pro Sekunde aufgerufen, simuliert Fahrdaten."""
        self._tick += 1
        t = self._tick

        # RPM: Sinusförmig schwankend zwischen 55-75, mit etwas Rauschen
        base_rpm = 65 + 10 * math.sin(t * 0.05) + random.gauss(0, 2)
        self.rpm = max(0, int(base_rpm))

        # Ist-Watt: Nähert sich Soll-Watt an, abhängig von RPM
        if self.rpm > 0:
            target = self.soll_watt * (self.rpm / 70.0)
            target = min(target, self.soll_watt * 1.1)
            self.ist_watt += (target - self.ist_watt) * 0.3
            self.ist_watt = max(0, int(self.ist_watt + random.gauss(0, 2)))
        else:
            self.ist_watt = max(0, int(self.ist_watt * 0.8))

        # Speed: Proportional zu RPM (ca. 2.3 km/h pro 10 RPM bei 25W)
        if self.rpm > 0:
            self.speed = int(self.rpm * 1.1 + random.gauss(0, 3))
        else:
            self.speed = 0

        # Puls: Steigt langsam an, abhängig von Leistung
        target_puls = 70 + (self.ist_watt * 0.4)
        self.puls += (target_puls - self.puls) * 0.02
        self.puls = max(0, int(self.puls + random.gauss(0, 1)))

        # Distanz: Akkumuliert aus Speed (0.1 km/h → 0.1 km pro 3600s)
        self.distanz += self.speed / 3600.0
        self.distanz = int(self.distanz)  # Ganzzahl wie beim echten Gerät

        # Energie: Akkumuliert aus Ist-Watt (W * s = J, /1000 = kJ)
        if self.ist_watt > 0:
            self.energie += self.ist_watt / 1000.0

    def get_zeit(self):
        """Gibt die Trainingszeit als MM:SS zurück."""
        elapsed = int(time.time() - self.start_time)
        mm = elapsed // 60
        ss = elapsed % 60
        return f"{mm:02d}:{ss:02d}"

    def format_status(self):
        """Gibt den 8-Feld-Status-String zurück (wie ST-Antwort)."""
        return (
            f"{self.puls}\t{self.rpm}\t{self.speed}\t"
            f"{int(self.distanz)}\t{self.soll_watt:03d}\t{int(self.energie)}\t"
            f"{self.get_zeit()}\t{self.ist_watt}"
        )

    def reset(self):
        self.distanz = 0
        self.energie = 0
        self.start_time = time.time()
        self._tick = 0


# ---------------------------------------------------------------------------
#  Fake Serial Port
# ---------------------------------------------------------------------------

class FakeSerial:
    """Drop-in-Ersatz für serial.Serial, antwortet wie ein Kettler ERGO C12."""

    def __init__(self, *args, **kwargs):
        self.sim = KettlerSimulator()
        self._response_buffer = b""
        self._lock = threading.Lock()
        self.in_waiting = 0
        self.is_open = True
        # Starte Hintergrund-Update
        self._running = True
        self._thread = threading.Thread(target=self._update_loop, daemon=True)
        self._thread.start()

    def _update_loop(self):
        while self._running:
            self.sim.update()
            time.sleep(1.0)

    def reset_input_buffer(self):
        with self._lock:
            self._response_buffer = b""
            self.in_waiting = 0

    def write(self, data):
        cmd = data.decode("ascii", errors="replace").strip()
        response = self._handle_command(cmd)
        with self._lock:
            self._response_buffer = (response + "\r\n").encode("ascii")
            self.in_waiting = len(self._response_buffer)

    def read(self, size=512):
        with self._lock:
            data = self._response_buffer[:size]
            self._response_buffer = self._response_buffer[size:]
            self.in_waiting = len(self._response_buffer)
            return data

    def readline(self):
        """Liest bis zum nächsten \\n (wie pyserial readline)."""
        with self._lock:
            idx = self._response_buffer.find(b"\n")
            if idx >= 0:
                line = self._response_buffer[:idx + 1]
                self._response_buffer = self._response_buffer[idx + 1:]
            else:
                line = self._response_buffer
                self._response_buffer = b""
            self.in_waiting = len(self._response_buffer)
            return line

    def close(self):
        self._running = False
        self.is_open = False

    def _handle_command(self, cmd):
        """Verarbeitet einen Kettler-Befehl und gibt die Antwort zurück."""
        # PW mit Argument
        if cmd.startswith("PW "):
            try:
                watt = int(cmd[3:])
                watt = max(25, min(400, watt))
                watt = (watt // 5) * 5
                self.sim.soll_watt = watt
            except ValueError:
                pass
            return self.sim.format_status()

        # BL mit Argument
        if cmd.startswith("BL "):
            try:
                level = int(cmd[3:])
                self.sim.bl_level = max(0, min(100, level))
            except ValueError:
                pass
            return self.sim.format_status()

        commands = {
            "CM":  "ACK",
            "RS":  self._do_reset,
            "ST":  lambda: self.sim.format_status(),
            "PW":  lambda: self.sim.format_status(),
            "BS":  lambda: self.sim.format_status(),
            "BL":  lambda: self.sim.format_status(),
            "ID":  "GA04B11312704",
            "KI":  "GA04B\tERGO C12",
            "CA":  "07689-900-0027",
            "SN":  "18EA2EFF\t418000639",
            "BV":  "00.01.30",
            "VE":  "11312704",
        }

        handler = commands.get(cmd, "ERROR")
        if callable(handler):
            return handler()
        return handler

    def _do_reset(self):
        self.sim.reset()
        return "ACK"


# ---------------------------------------------------------------------------
#  Monkey-Patch & Start
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Kettler Dummy-Simulator")
    parser.add_argument("--ble", action="store_true",
                        help="BLE Bridge starten statt Terminal-Dashboard")
    parser.add_argument("--log", action="store_true",
                        help="CSV-Logging aktivieren (nur mit --ble)")
    parser.add_argument("--name", default="Kettler Bridge",
                        help="BLE-Gerätename (nur mit --ble)")
    args = parser.parse_args()

    # serial.Serial durch FakeSerial ersetzen
    import serial
    serial.Serial = FakeSerial

    print(f"\033[93m{'='*60}")
    print(f"  KETTLER DUMMY-MODUS")
    print(f"  Simuliertes Ergometer (kein echtes Gerät nötig)")
    print(f"{'='*60}\033[0m\n")
    time.sleep(1)

    if args.ble:
        # BLE Bridge starten mit Dummy-Daten
        import kettler_ble_bridge
        # CLI-Argumente für die Bridge zusammenbauen
        bridge_args = ["--port", "DUMMY"]
        if args.log:
            bridge_args.append("--log")
        if args.name:
            bridge_args.extend(["--name", args.name])
        sys.argv = ["kettler_ble_bridge.py"] + bridge_args
        kettler_ble_bridge.main()
    else:
        # Terminal-Dashboard starten
        import kettler_app
        kettler_app.main()


if __name__ == "__main__":
    main()
