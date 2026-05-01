# Kettler ERGO C12 – Serielles USB-Protokoll

## Geräteinformationen

### Produkt

| Eigenschaft         | Wert                                         |
|---------------------|----------------------------------------------|
| Hersteller          | KETTLER (Heinz Kettler GmbH & Co. KG)        |
| Modell              | **ERGO C12**                                 |
| Artikelnummer       | `07689-900-0027`                             |
| Gerätefamilie       | `GA04B` (Kettler Ergometer-Plattform Gen 4B) |
| Gerätetyp           | Ergometer (Heimtrainer mit Wattsteuerung)    |
| Bremssystem         | Elektromagnetisch (induktiv)                 |
| Widerstandsstufen   | 20 Stufen (abgeleitet von Ergo C10-Spezifikation) |
| Leistungsbereich    | 25–400 Watt (5-Watt-Schritte)               |
| Max. Benutzergewicht| 150 kg (abgeleitet von Ergo C10)             |
| Schwungmasse        | ca. 10 kg (abgeleitet von Ergo C10)          |
| Pulsmessung         | Handpulssensoren + optionaler Brustgurt      |
| Konnektivität       | **USB** (seriell) + **Bluetooth LE** (FTMS)  |
| Trainings-Programme | 10 vorinstallierte Programme                 |
| Benutzerprofile     | 4 Benutzer + 1 Gast                         |
| Abmessungen (ca.)   | 119 × 55 × 137 cm (L × B × H)              |
| Stromversorgung     | 230V AC Netzteil                             |

> **Hinweis:** Das ERGO C12 ist das größere Schwestermodell des ERGO C10. Beide teilen
> dieselbe Plattform (`GA04B`) und denselben "Premium Computer". Das C12 ist nicht mehr
> im aktuellen Kettler-Sortiment (Stand 2026), da Kettler die Produktlinie auf die
> HOI-Serie umgestellt hat.

### USB-Hardware

| Eigenschaft              | Wert                                    |
|--------------------------|-----------------------------------------|
| USB VID                  | `0483` (STMicroelectronics)             |
| USB PID                  | `5740` (STM32 Virtual COM Port)         |
| USB-Klasse               | CDC ACM (Class 02, SubClass 02, Prot 01)|
| Mikrocontroller          | STM32 (ARM Cortex-M)                    |
| RTOS                     | ChibiOS/RT                              |
| Windows-Treiber          | `usbser.sys` (Windows-eigener CDC-Treiber, kein Zusatztreiber nötig) |
| Linux-Treiber            | `cdc_acm` (Kernel-eigener Treiber)      |
| Windows COM-Port         | COM4 (variiert je nach System)          |
| Seriennummer (USB)       | `303`                                   |

### Firmware-Identifikation

| Befehl | Antwort                    | Bedeutung                              |
|--------|----------------------------|----------------------------------------|
| `ID`   | `GA04B11312704`            | Plattform `GA04B` + Firmware-Build `11312704` |
| `KI`   | `GA04B` TAB `ERGO C12`    | Plattform + Modellname                 |
| `CA`   | `07689-900-0027`           | Kettler-Artikelnummer                  |
| `SN`   | `18EA2EFF` TAB `418000639` | STM32 Unique-ID (hex) + Seriennummer   |
| `BV`   | `00.01.30`                 | Board/Hardware-Version                 |
| `VE`   | `11312704`                 | Firmware-Versionsnummer                |

> **Firmware-Update:** Laut Zwift-Forum-Nutzer sollte Firmware **31.27** oder neuer
> installiert sein für optimale Bluetooth-Kompatibilität. Updates sind über
> `software.kettler.net` verfügbar (Registrierung erforderlich).
> Quelle: [Zwift Forum](https://forums.zwift.com/t/my-experience-with-kettler-c12-and-zwift/208584)

---

## Verbindungsparameter

| Parameter   | Wert                                                              |
|-------------|-------------------------------------------------------------------|
| Baudrate    | **9600** (nominell; USB CDC ignoriert die Baudrate – jeder Wert funktioniert) |
| Datenbits   | 8                                                                 |
| Stoppbits   | 1                                                                 |
| Parität     | Keine                                                             |
| Handshake   | Keiner (kein RTS/CTS, kein XON/XOFF)                             |
| Zeilenende  | `\r\n` (CR+LF, 0x0D 0x0A)                                       |

> **USB CDC vs. RS-232:** Ältere Kettler-Modelle (FX1, Ergoracer etc.) nutzen einen
> echten RS-232-Port oder USB-zu-Seriell-Adapter (FTDI/CP21xx), bei denen die Baudrate
> relevant ist (9600 Standard, 57600 mit Kettler World Tours Software).
> Das ERGO C12 nutzt einen nativen USB CDC-Port über den STM32-Mikrocontroller –
> die Baudrate wird vom Gerät ignoriert, da die Daten direkt über USB übertragen werden.

---

## Protokoll-Spezifikation

### Grundprinzip

Textbasiertes Request/Response-Protokoll:

- **Befehle** werden als ASCII-Strings gesendet, abgeschlossen mit `\r\n`
- **Antworten** kommen als ASCII-Strings, abgeschlossen mit `\r\n`
- Unbekannte Befehle liefern `ERROR\r\n`
- Bestätigungen liefern `ACK\r\n`
- Datenfelder in Antworten sind durch **TAB** (`\t`, 0x09) getrennt
- Befehle sind **case-sensitive** und müssen in **GROSSBUCHSTABEN** gesendet werden
- Befehle mit Argument: Befehl + Leerzeichen + Zahl (z.B. `PW 150\r\n`)
- Empfohlenes Polling-Intervall: **1 Sekunde** (wie in GoldenCheetah implementiert)

### Verbindungsaufbau

```
PC                          Ergometer
 |                              |
 |--- CM\r\n ----------------->|  1. Verbindungsmodus aktivieren
 |<-- ACK\r\n -----------------|
 |                              |
 |--- ID\r\n ----------------->|  2. Gerät identifizieren (optional)
 |<-- GA04B11312704\r\n -------|
 |                              |
 |--- KI\r\n ----------------->|  3. Modellname abfragen (optional)
 |<-- GA04B\tERGO C12\r\n ----|
 |                              |
 |--- ST\r\n ----------------->|  4. Status-Polling starten (1x/Sek.)
 |<-- 0\t28\t0\t5\t025\t32\t04:34\t10\r\n
 |                              |
 |--- PW 150\r\n ------------->|  5. Leistung setzen (bei Bedarf)
 |<-- [Status-Antwort]\r\n ----|
 |                              |
 |--- RS\r\n ----------------->|  6. Reset / Verbindung beenden
 |<-- ACK\r\n -----------------|
```

> **Wichtig:** `CM` muss als erster Befehl gesendet werden, um den USB-Steuerungsmodus
> zu aktivieren. Auf dem Ergometer-Display erscheint dann ein USB-Symbol.
>
> **Hinweis:** GoldenCheetah verwendet `CD` statt `CM` für ältere Modelle. Das ERGO C12
> unterstützt nur `CM` (CD liefert ERROR).

---

## Befehle im Detail

### `CM` – Connect Mode

Aktiviert den USB-Steuerungsmodus. Muss als erster Befehl gesendet werden.

```
Senden:   CM\r\n
Antwort:  ACK\r\n
```

Auf dem Ergometer-Display erscheint ein USB-Symbol. Das Gerät akzeptiert nun
Steuerungsbefehle (`PW`, `ST`, etc.).

### `ST` – Status (Hauptbefehl)

Liest den aktuellen Trainingsstatus. Dies ist der wichtigste Befehl für Live-Monitoring.

```
Senden:   ST\r\n
Antwort:  [8 TAB-getrennte Felder]\r\n
```

**Feldformat:**

| Index | Feld       | Format     | Einheit         | Bereich    | Beispiel |
|-------|------------|------------|-----------------|------------|----------|
| 0     | Puls       | Ganzzahl   | Schläge/min     | 0–250      | `0`      |
| 1     | RPM        | Ganzzahl   | Umdrehungen/min | 0–199      | `28`     |
| 2     | Speed      | Ganzzahl   | 0.1 km/h        | 0–999      | `64`     |
| 3     | Distanz    | Ganzzahl   | 0.1 km          | 0–9999     | `5`      |
| 4     | Soll-Watt  | Ganzzahl   | Watt            | 25–400     | `025`    |
| 5     | Energie    | Ganzzahl   | kJ              | 0–9999     | `32`     |
| 6     | Zeit       | `MM:SS`    | Minuten:Sekunden| 00:00–99:59| `04:34`  |
| 7     | Ist-Watt   | Ganzzahl   | Watt            | 0–999      | `10`     |

**Beispiel-Rohdaten:**
```
Hex:   30 09 32 38 09 36 34 09 35 09 30 32 35 09 33 32 09 30 34 3a 33 34 09 31 30 0d 0a
ASCII: 0 \t 28 \t 64 \t 5 \t 025 \t 32 \t 04:34 \t 10 \r\n
```
Bedeutung: Puls=0 bpm, RPM=28, Speed=6.4 km/h, Distanz=0.5 km, Soll=25W, Energie=32 kJ, Zeit=4:34, Ist=10W

> **Puls = 0** bedeutet: kein Pulssensor erkannt (weder Handgriff noch Brustgurt).
>
> **Speed-Einheit:** GoldenCheetah teilt den Speed-Wert durch 10 (`emit speed(newSpeed/10)`),
> was bestätigt, dass die Einheit 0.1 km/h ist.
>
> **Ist-Watt vs. Soll-Watt:** Ist-Watt zeigt die tatsächlich erbrachte Leistung,
> Soll-Watt den eingestellten Widerstand. Bei niedrigem RPM kann Ist-Watt deutlich
> unter Soll-Watt liegen.

### `PW [Watt]` – Power/Watt setzen

Setzt die Soll-Leistung und liefert den aktuellen Status zurück.

```
Senden:   PW 150\r\n
Antwort:  [8-Feld-Status wie ST]\r\n
```

| Parameter | Bereich  | Schrittweite | Verhalten bei Grenzwerten          |
|-----------|----------|--------------|------------------------------------|
| Watt      | 25–400   | 5 Watt       | < 25 → wird auf 25 gesetzt        |
|           |          |              | > 400 → wird auf 400 gesetzt      |
|           |          |              | Nicht durch 5 teilbar → abrunden   |

**Getestete Werte:**
```
PW 25  -> Soll-Watt = 025
PW 50  -> Soll-Watt = 050
PW 100 -> Soll-Watt = 100
PW 150 -> Soll-Watt = 150
PW 200 -> Soll-Watt = 200
```

Ohne Argument (`PW\r\n`) wird der aktuelle Status gelesen ohne den Soll-Wert zu ändern.

### `BL [Level]` – Belastungs-Level

Setzt den Belastungs-Level (alternatives Steuerungsmodell). Im Gegensatz zu `PW` (Watt-basiert)
arbeitet `BL` level-basiert – das Ergometer regelt den Widerstand nach einem internen
Belastungsprofil.

```
Senden:   BL 50\r\n
Antwort:  [8-Feld-Status]\r\n
```

**Beobachtung:** Bei `BL` zeigt das 5. Feld (Soll-Watt) einen Level-Wert statt Watt.
Speed und Ist-Watt sind bei gleicher Trittfrequenz deutlich höher als bei `PW`.

```
BL 0   -> Feld 4 = 01,  Ist-Watt = 157
BL 50  -> Feld 4 = 20,  Ist-Watt = 169
```

### `BS` – Belastungs-Status

Liest den Belastungs-Status (gleiches 8-Feld-Format wie `ST`). Möglicherweise der
Status im Level-Modus (nach `BL`), während `ST` den Status im Watt-Modus (nach `PW`) liefert.

### `RS` – Reset

Setzt das Ergometer zurück. Trainingszeit, Distanz und Energie werden auf 0 gesetzt.

```
Senden:   RS\r\n
Antwort:  ACK\r\n
```

---

## Vollständige Befehlsliste

| Befehl     | Antwort              | Status      | Beschreibung                          |
|------------|----------------------|-------------|---------------------------------------|
| `BL [n]`   | 8-Feld-Status        | ✅          | Belastungs-Level setzen/lesen         |
| `BS`       | 8-Feld-Status        | ✅          | Belastungs-Status lesen               |
| `BV`       | `00.01.30`           | ✅          | Board/Hardware-Version                |
| `CA`       | `07689-900-0027`     | ✅          | Artikelnummer                         |
| `CM`       | `ACK`                | ✅          | Verbindungsmodus aktivieren           |
| `ID`       | `GA04B11312704`      | ✅          | Geräte-Identifikation                |
| `KI`       | `GA04B\tERGO C12`    | ✅          | Modellname                            |
| `PW [n]`   | 8-Feld-Status        | ✅          | Leistung setzen/lesen (Watt)          |
| `RS`       | `ACK`                | ✅          | Reset                                 |
| `SN`       | `18EA2EFF\t418000639`| ✅          | Seriennummer                          |
| `ST`       | 8-Feld-Status        | ✅          | Live-Status (Hauptbefehl)             |
| `VE`       | `11312704`           | ✅          | Firmware-Version                      |
| `CD`       | `ERROR`              | ❌          | Nur ältere Modelle (FX1 etc.)         |
| `CP`       | `ERROR`              | ❌          | Nicht implementiert                   |
| `VS`       | `ERROR`              | ❌          | Nicht implementiert                   |
| `ES`       | `ERROR`              | ❌          | Nicht implementiert                   |

**Scan-Abdeckung:** Alle 676 Zwei-Buchstaben-Kombinationen (A–Z), alle Einzelbuchstaben,
alle Ziffern und 35 Drei-Buchstaben-Kombinationen wurden getestet.

---

## Klassisches Kettler-Protokoll (ältere Modelle)

Die folgenden Befehle sind aus dem klassischen Kettler-Protokoll bekannt (Quelle:
[Technomathematik Blog](http://technomathematik.blogspot.com/),
[GoldenCheetah Quellcode](https://github.com/GoldenCheetah/GoldenCheetah/blob/master/src/Train/KettlerConnection.cpp)).
Sie funktionieren auf älteren Modellen (FX1, Ergoracer etc.), aber **nicht alle** auf dem ERGO C12:

| Befehl   | Klassisch          | ERGO C12           | Beschreibung                        |
|----------|--------------------|--------------------|-------------------------------------|
| `CD`     | ✅ ACK/RUN         | ❌ ERROR           | PC-Modus aktivieren (alt)           |
| `CM`     | ✅ ACK             | ✅ ACK             | PC-Modus aktivieren (neu)           |
| `CP`     | ✅ ACK             | ❌ ERROR           | Reset (alt)                         |
| `ID`     | ✅ z.B. `FX1S`     | ✅ `GA04B11312704` | Geräte-ID                           |
| `PD n`   | ✅ Distanz setzen  | ❌ ERROR           | Distanz vorgeben (0.1 km)           |
| `PE n`   | ✅ Energie setzen  | ❌ ERROR           | Energie vorgeben                    |
| `PP n`   | ✅ Power setzen    | ❌ ERROR           | Power setzen (alt, 25–400W, 5er)    |
| `PT n`   | ✅ Zeit setzen     | ❌ ERROR           | Zeit vorgeben (MMSS)                |
| `PW n`   | ✅ Power setzen    | ✅ Power setzen    | Power setzen (neu)                  |
| `RD`     | ✅ Programme lesen | ❌ ERROR           | Trainingsprogramme auslesen         |
| `RP`     | ✅ Programme lesen | ❌ ERROR           | Trainingsprogramme auslesen         |
| `ST`     | ✅ Status          | ✅ Status          | Live-Status (8 Felder)              |
| `VE`     | ✅ Version         | ✅ Version         | Firmware-Version                    |
| `VS`     | ✅ Version         | ❌ ERROR           | Software-Version                    |

> **Fazit:** Das ERGO C12 implementiert eine reduzierte Version des klassischen Protokolls.
> Die Befehle `PD`, `PE`, `PT`, `PP`, `RD`, `RP` zum Setzen von Trainingsparametern und
> Auslesen von Programmen fehlen. Dafür gibt es neue Befehle (`KI`, `BV`, `SN`, `BL`, `BS`).

---

## Bluetooth-Konnektivität

Das ERGO C12 verfügt zusätzlich zum USB-Port über **Bluetooth Low Energy (BLE)** mit
folgenden GATT-Services:

| Service                    | Funktion                                    |
|----------------------------|---------------------------------------------|
| **FTMS** (Fitness Machine) | Leistung, Kadenz, Geschwindigkeit, Steuerung|
| **Cycling Power Service**  | Leistungsmessung (Watt)                     |
| **Heart Rate Service**     | Pulsmessung                                 |

### Kompatibilität mit Trainings-Apps

| App       | Power | Kadenz | Puls | Steuerung (ERG) | Quelle                    |
|-----------|-------|--------|------|-----------------|---------------------------|
| **Zwift** | ✅    | ✅     | ✅   | ❌ (nicht unterstützt) | Zwift Forum         |
| **Kinomap**| ✅   | ✅     | ✅   | ✅              | Zwift Forum (Nutzer)      |
| **Rouvy** | ✅    | ✅     | ✅   | ✅              | Zwift Forum (Nutzer)      |

> **Zwift-Einschränkung:** Zwift kann Power, Kadenz und Puls vom ERGO C12 lesen, aber
> die Widerstandssteuerung (ERG-Modus / "Controllable") funktioniert nicht. Andere Apps
> wie Kinomap und Rouvy können den Widerstand über Bluetooth steuern.
> Quelle: [Zwift Forum](https://forums.zwift.com/t/my-experience-with-kettler-c12-and-zwift/208584)

---

## Unterschiede zwischen Kettler-Generationen

| Merkmal              | Gen 1 (FX1, Ergoracer alt) | Gen 2 (Ergoracer USB) | Gen 3 (ERGO C10/C12)     |
|----------------------|----------------------------|-----------------------|---------------------------|
| Schnittstelle        | RS-232 (D-Sub 9)           | USB (CP21xx)          | USB (STM32 CDC)           |
| Bluetooth            | Nein                       | Nein                  | BLE (FTMS)                |
| Firmware-RTOS        | Unbekannt                  | Unbekannt             | ChibiOS/RT                |
| Verbindungsbefehl    | `CD`                       | `CD`                  | `CM`                      |
| Power-Befehl         | `PP n`                     | `PP n` / `PW n`       | `PW n`                   |
| Level-Steuerung      | Nein                       | Nein                  | `BL n`                    |
| Modellname-Abfrage   | Nein                       | Nein                  | `KI`                      |
| Seriennummer-Abfrage | Nein                       | Nein                  | `SN`                      |
| Programm-Auslesen    | `RD` / `RP`               | `RD` / `RP`           | Nicht unterstützt         |
| Windows-Treiber      | Seriell-Adapter nötig      | CP21xx-Treiber nötig  | Kein Treiber nötig (CDC)  |
| GoldenCheetah        | ✅ Voll unterstützt        | ⚠️ Probleme gemeldet  | ⚠️ Nur über BLE/FTMS     |

> **GoldenCheetah-Hinweis:** Der GoldenCheetah-Quellcode (`KettlerConnection.cpp`) verwendet
> `CD` für die Initialisierung und `pw` (Kleinbuchstaben!) für die Leistungssteuerung.
> Für das ERGO C12 muss `CM` statt `CD` verwendet werden. Seit GoldenCheetah 3.6 wird
> auch FTMS über Bluetooth unterstützt.
> Quelle: [GoldenCheetah GitHub](https://github.com/GoldenCheetah/GoldenCheetah/blob/master/src/Train/KettlerConnection.cpp)

---

## Software-Kompatibilität

| Software              | Verbindung | Status                                    |
|-----------------------|------------|-------------------------------------------|
| **Kettler World Tours** (KWT) | USB | Offizielle Software (eingestellt)        |
| **Kettler Ergo-Konzept 2.5** | USB  | Offizielle Trainingssoftware             |
| **GoldenCheetah**     | USB / BLE  | USB: Anpassung nötig (CM statt CD). BLE: FTMS ab v3.6 |
| **Zwift**             | BLE        | Lesen ✅, Steuern ❌                      |
| **Kinomap**           | BLE        | Voll kompatibel                           |
| **Rouvy**             | BLE        | Voll kompatibel                           |
| **kettlerUSB2BLE**    | USB → BLE  | Raspberry Pi Bridge für ältere Modelle ohne BLE |
| **pyergometer**       | USB        | Python-Tool für ältere Modelle            |
| **Diese App** (`kettler_app.py`) | USB | Speziell für ERGO C12 entwickelt    |

---

## Quellen

- [Technomathematik Blog – Kettler Ergometer Protokoll](http://technomathematik.blogspot.com/) – Reverse Engineering des klassischen Protokolls (FX1)
- [GoldenCheetah – KettlerConnection.cpp](https://github.com/GoldenCheetah/GoldenCheetah/blob/master/src/Train/KettlerConnection.cpp) – Open-Source-Implementierung des Kettler-Protokolls
- [kettlerUSB2BLE](https://github.com/360manu/kettlerUSB2BLE) – USB-zu-BLE-Bridge für Kettler Ergometer
- [pyergometer](https://github.com/kahara/pyergometer) – Python-Steuerung für Kettler Ergometer
- [Zwift Forum – Kettler C12 Erfahrungen](https://forums.zwift.com/t/my-experience-with-kettler-c12-and-zwift/208584) – Nutzerberichte zur BLE-Kompatibilität
- [Kettler Ergo C10 Handbuch](https://www.manua.ls/kettler/ergo-c10/specifications) – Spezifikationen des Schwestermodells
- [GoldenCheetah Issue #2743](https://github.com/GoldenCheetah/GoldenCheetah/issues/2743) – USB-Probleme mit neueren Kettler-Modellen
