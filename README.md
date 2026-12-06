# Aqua Medic Local

Inoffizielle Home-Assistant-Integration für **Aqua Medic DC Runner** und
**ReefDoser EVO 3**. Home Assistant kommuniziert direkt mit dem Controller
über Gizwits TCP auf Port `12416`.

## Funktionen

| Gerät | Funktionen |
| --- | --- |
| DC Runner | Ein/Aus, Sollleistung lesen und zwischen 30 und 100 % einstellen |
| ReefDoser EVO 3 | Geräteschalter, manuelle Dosierung und Status pro Kanal, Timerstatus, editierbare Intervalle, lokale Dosierpläne mit Uhrzeit und Menge |
| Beide | Controller-Erreichbarkeit, letzte erfolgreiche Kommunikation, Diagnose |

Die Unterstützung ist an die im Code hinterlegten Product Keys gebunden.
Die Einrichtung erfolgt manuell per IPv4-Adresse.

## Installation

1. Repository herunterladen oder klonen.
2. Den Ordner `custom_components/aquamedic_local` in den gleichnamigen
   Ordner deiner Home-Assistant-Konfiguration kopieren. Der Zielpfad auf
   Home Assistant OS lautet `/config/custom_components/aquamedic_local/manifest.json`.
3. Home Assistant vollständig neu starten.
4. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen**
   **Aqua Medic Local** auswählen und die lokale IPv4-Adresse des Geräts eingeben.

Bei einem Update genügt es, den Integrationsordner zu ersetzen und Home
Assistant neu zu starten. Vorhandene Konfigurationseinträge bleiben erhalten.

## ReefDoser bedienen

Der Schalter **Kanal N manuell dosieren** schaltet die jeweilige Pumpe ein
oder aus. Der zugehörige Binärsensor meldet das vom Gerät gelesene manuelle
Kanalbit. Die Timer-Sensoren zeigen, ob ein Timer aktiviert ist.

Unter **Konfiguration** lässt sich das Intervall jedes Kanals einstellen.
In der Aqua-Medic-Logik steht `0` für täglich und `1` für alle zwei Tage.
Für einen Dosiertermin den **Programmplatz** auswählen, **Dosierzeit** und
**Dosiermenge** einstellen und **Dosiertermin speichern** drücken. Eine
Menge von **0 ml** leert den ausgewählten Platz. Das Wechseln des
Programmplatzes verwirft ungespeicherte Eingaben dieses Kanals.

Der Sensor **Kanal N Dosierprogramm** zeigt die Summe der gespeicherten
Mengen. Im Attribut `schedule` stehen Programmplatz, Uhrzeit und Menge
jedes Eintrags. Die Werte beschreiben den Plan. Die tatsächlich geförderte
Menge wird vom Controller über diese Abfrage nicht gemeldet.

### Kalibrierung – experimentell

Unter **Konfiguration** stehen die Auswahl des Kalibrierkanals (1–3) und
der Referenzmenge (10–100 ml in 10-ml-Schritten). **Kalibrierlauf** unter
**Steuerung** sendet Start und Stopp für den aktuell ausgewählten Kanal.
Der Controller meldet einen Kalibrierkanal, eine Menge und eine Dauer
pro Statusabfrage.

**Start und Stopp wurden nur im Simulator geprüft.** Ein Kalibrierlauf am
echten ReefDoser und das Speichern der gemessenen Dauer nach dem lokalen
Stopp sind noch unbestätigt. Bei einem Gerätetest den Auslass in einen
Messbecher leiten und den tatsächlichen Motorstillstand am Gerät prüfen.

## Screenshots

Diese Screenshots zeigen den ReefDoser EVO 3 mit **Aqua Medic Local v0.4.3**.

| Steuerung | Sensoren |
| --- | --- |
| ![Geräteschalter, Kalibrierlauf und manuelle Dosierung](docs/screenshots/reefdoser-steuerung.png) | ![Kalibrierwerte, Dosierprogramme und Timerstatus](docs/screenshots/reefdoser-sensoren.png) |

<details>
<summary>Konfiguration und Diagnose</summary>

![Kalibrierfelder, Dosierpläne, Intervalle und Verbindung zum ReefDoser](docs/screenshots/reefdoser-konfiguration.png)

</details>

## Tests

Mit Python 3.11 oder neuer im Repository-Ordner ausführen:

```sh
python3 -m unittest discover -s tests -v
```

Die Tests verwenden einen simulierten TCP-Controller auf dem eigenen
Rechner. Sie prüfen unter anderem Paketfragmentierung, Wiederverbindungen,
isolierte Schreibbefehle, Dosierplaneinträge und den Kalibrierablauf.

## Referenzen

- [Home Assistant – Aufbau und Installationspfade](https://github.com/home-assistant/developers.home-assistant/blob/master/docs/creating_integration_file_structure.md)
- [Aqua Medic – Anleitung zur ReefDoser-App](https://www.aqua-medic.de/en/download/App-Pumpensteuerung-reefdoser-EVO-1-5~d4815)
- [Gizwits-LAN-Protokoll](https://github.com/spinrag/node-gizwits/blob/main/PROTOCOL.md)
