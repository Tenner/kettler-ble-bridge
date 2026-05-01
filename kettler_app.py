#!/usr/bin/env python3
"""
Kettler ERGO C12 – Live-Monitor & Steuerung
============================================
Einfache Terminal-App zum Auslesen und Steuern des Ergometers.

Tasten:
  +/-       Soll-Leistung erhöhen/senken (5W Schritte)
  1-9       Schnellwahl: 50W, 75W, 100W, 125W, 150W, 175W, 200W, 250W, 300W
  i         Geräte-Info anzeigen
  r         Reset
  q         Beenden
"""

import serial
import time
import sys
import threading
import os

COM_PORT = "COM4"
BAUDRATE = 9600
POLL_INTERVAL = 1.0  # Sekunden zwischen Status-Abfragen

# ANSI Farben
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[91m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
BLUE = "\033[94m"
CYAN = "\033[96m"
WHITE = "\033[97m"
BG_BLUE = "\033[44m"
CLEAR = "\033[2J\033[H"
HIDE_CURSOR = "\033[?25l"
SHOW_CURSOR = "\033[?25h"


class KettlerBike:
    def __init__(self, port, baudrate=9600):
        self.ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1.0,
            write_timeout=1.0,
        )
        self.lock = threading.Lock()
        self.ser.reset_input_buffer()
        time.sleep(0.2)

    def send(self, cmd):
        with self.lock:
            try:
                self.ser.reset_input_buffer()
                self.ser.write((cmd + "\r\n").encode("ascii"))
                time.sleep(0.15)
                raw = self.ser.read(self.ser.in_waiting or 512)
                return raw.decode("ascii", errors="replace").strip()
            except Exception as e:
                return f"FEHLER: {e}"

    def connect(self):
        resp = self.send("CM")
        return resp == "ACK"

    def get_status(self):
        """Liest ST und parst die 8 Felder."""
        raw = self.send("ST")
        fields = raw.split("\t")
        if len(fields) >= 8:
            return {
                "puls": int(fields[0]),
                "rpm": int(fields[1]),
                "speed": int(fields[2]),
                "distanz": int(fields[3]),
                "soll_watt": int(fields[4]),
                "energie": int(fields[5]),
                "zeit": fields[6],
                "ist_watt": int(fields[7]),
            }
        return None

    def set_power(self, watt):
        """Setzt Soll-Leistung in Watt."""
        watt = max(25, min(400, watt))
        watt = (watt // 5) * 5  # Auf 5er-Schritte runden
        return self.send(f"PW {watt}")

    def get_info(self):
        """Liest alle Geräte-Infos."""
        return {
            "id": self.send("ID"),
            "modell": self.send("KI"),
            "artikel": self.send("CA"),
            "seriennr": self.send("SN"),
            "board_ver": self.send("BV"),
            "firmware": self.send("VE"),
        }

    def reset(self):
        return self.send("RS")

    def close(self):
        try:
            self.ser.close()
        except:
            pass


def bar(value, max_val, width=20, color=GREEN):
    """Erzeugt einen ASCII-Balken."""
    if max_val == 0:
        filled = 0
    else:
        filled = int((value / max_val) * width)
    filled = min(filled, width)
    return f"{color}{'█' * filled}{DIM}{'░' * (width - filled)}{RESET}"


def render(status, soll_watt, message=""):
    """Zeichnet das Dashboard."""
    sys.stdout.write(CLEAR)

    print(f"{BOLD}{BG_BLUE}{WHITE}  ⚡ KETTLER ERGO C12 – Live Monitor                              {RESET}")
    print()

    if status is None:
        print(f"  {RED}Keine Daten vom Ergometer...{RESET}")
        print()
        return

    p = status["puls"]
    rpm = status["rpm"]
    spd = status["speed"]
    dist = status["distanz"]
    soll = status["soll_watt"]
    ist = status["ist_watt"]
    energie = status["energie"]
    zeit = status["zeit"]

    # Puls-Farbe
    if p == 0:
        puls_color = DIM
        puls_text = "---"
    elif p < 120:
        puls_color = GREEN
        puls_text = str(p)
    elif p < 150:
        puls_color = YELLOW
        puls_text = str(p)
    else:
        puls_color = RED
        puls_text = str(p)

    print(f"  {BOLD}❤  Puls{RESET}        {puls_color}{puls_text:>5} bpm{RESET}   {bar(p, 200, 25, puls_color)}")
    print(f"  {BOLD}⚙  RPM{RESET}         {CYAN}{rpm:>5} U/min{RESET} {bar(rpm, 120, 25, CYAN)}")
    print(f"  {BOLD}🚴 Speed{RESET}        {WHITE}{spd/10:>5.1f} km/h{RESET}  {bar(spd, 500, 25, WHITE)}")
    print()
    print(f"  {BOLD}⚡ Soll-Watt{RESET}    {YELLOW}{soll:>5} W{RESET}     {bar(soll, 400, 25, YELLOW)}")
    print(f"  {BOLD}💪 Ist-Watt{RESET}     {GREEN}{ist:>5} W{RESET}     {bar(ist, 400, 25, GREEN)}")
    print()
    print(f"  {BOLD}📏 Distanz{RESET}      {WHITE}{dist/10:>5.1f} km{RESET}")
    print(f"  {BOLD}🔥 Energie{RESET}      {WHITE}{energie:>5} kJ{RESET}    ({energie * 0.239:.0f} kcal)")
    print(f"  {BOLD}⏱  Zeit{RESET}         {WHITE}{zeit:>8}{RESET}")
    print()
    print(f"  {DIM}────────────────────────────────────────────{RESET}")
    print(f"  {BOLD}Steuerung:{RESET}  {YELLOW}+/-{RESET} Watt ±5   {YELLOW}1-9{RESET} Schnellwahl   {YELLOW}i{RESET} Info   {YELLOW}r{RESET} Reset   {YELLOW}q{RESET} Quit")

    if message:
        print(f"\n  {CYAN}> {message}{RESET}")


def show_info(bike):
    """Zeigt Geräte-Info an."""
    info = bike.get_info()
    print(f"\n  {BOLD}Geräte-Information:{RESET}")
    print(f"  ID:          {info['id']}")
    print(f"  Modell:      {info['modell']}")
    print(f"  Artikel-Nr:  {info['artikel']}")
    print(f"  Serien-Nr:   {info['seriennr']}")
    print(f"  Board:       {info['board_ver']}")
    print(f"  Firmware:    {info['firmware']}")
    print(f"\n  {DIM}Beliebige Taste zum Fortfahren...{RESET}")


def main():
    # Windows: ANSI aktivieren
    if sys.platform == "win32":
        os.system("")  # Aktiviert ANSI escape codes in Windows Terminal

    # Keyboard-Input ohne Enter (Windows)
    try:
        import msvcrt
        def get_key():
            if msvcrt.kbhit():
                ch = msvcrt.getch()
                try:
                    return ch.decode("ascii")
                except:
                    return None
            return None
    except ImportError:
        # Linux/Mac Fallback
        import tty, termios, select
        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
        tty.setcbreak(fd)
        def get_key():
            if select.select([sys.stdin], [], [], 0)[0]:
                return sys.stdin.read(1)
            return None

    print(f"{BOLD}Verbinde mit Kettler ERGO C12 auf {COM_PORT}...{RESET}")

    try:
        bike = KettlerBike(COM_PORT, BAUDRATE)
    except Exception as e:
        print(f"{RED}Fehler: {e}{RESET}")
        print("Ist das Fahrrad eingeschaltet und per USB verbunden?")
        sys.exit(1)

    if bike.connect():
        print(f"{GREEN}Verbunden!{RESET}")
    else:
        print(f"{YELLOW}CM nicht bestätigt, versuche trotzdem...{RESET}")

    time.sleep(0.3)

    soll_watt = 25
    message = "Verbunden. Tritt in die Pedale!"
    running = True
    info_mode = False

    # Aktuellen Soll-Watt vom Gerät lesen
    status = bike.get_status()
    if status and status["soll_watt"] > 0:
        soll_watt = status["soll_watt"]

    PRESETS = {
        "1": 50, "2": 75, "3": 100, "4": 125,
        "5": 150, "6": 175, "7": 200, "8": 250, "9": 300,
    }

    sys.stdout.write(HIDE_CURSOR)

    try:
        while running:
            # Tasteneingabe prüfen
            key = get_key()
            if key:
                if key == "q" or key == "Q":
                    running = False
                    break
                elif key == "+":
                    soll_watt = min(400, soll_watt + 5)
                    bike.set_power(soll_watt)
                    message = f"Soll-Leistung: {soll_watt}W"
                elif key == "-":
                    soll_watt = max(25, soll_watt - 5)
                    bike.set_power(soll_watt)
                    message = f"Soll-Leistung: {soll_watt}W"
                elif key in PRESETS:
                    soll_watt = PRESETS[key]
                    bike.set_power(soll_watt)
                    message = f"Soll-Leistung: {soll_watt}W (Preset {key})"
                elif key == "i" or key == "I":
                    info_mode = True
                    sys.stdout.write(CLEAR)
                    show_info(bike)
                elif key == "r" or key == "R":
                    bike.reset()
                    time.sleep(0.5)
                    bike.connect()
                    message = "Reset durchgeführt"

                if info_mode:
                    # Warte auf nächste Taste um Info-Modus zu verlassen
                    info_mode = False
                    continue

            # Status abfragen
            status = bike.get_status()
            render(status, soll_watt, message)
            message = ""

            time.sleep(POLL_INTERVAL)

    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write(SHOW_CURSOR)
        sys.stdout.write(CLEAR)
        print(f"\n{GREEN}Verbindung getrennt. Bis zum nächsten Training!{RESET}\n")
        bike.close()


if __name__ == "__main__":
    main()
