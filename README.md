# OVUM MIRA für Home Assistant

![Symbol der OVUM-MIRA-Integration](custom_components/ovum_mira/brand/icon.png)

Diese Community-Integration liest eine OVUM-MIRA-Wärmepumpe lokal über Modbus TCP aus. Sie stellt 15 direkt gelesene Messwerte und 14 daraus berechnete Sensoren bereit. Dazu gehören Stromverbrauch, Wärmemenge, Tages-, Monats- und Jahreszähler, COP, JAZ, Betriebsstatus und Temperaturspreizung. Die Integration benötigt dafür keine YAML-Helfer.

## Voraussetzungen

- Home Assistant Core 2026.12.0 oder neuer.
- Eine vom Home-Assistant-System erreichbare OVUM MIRA über Modbus TCP, standardmäßig Port `502`. Die Integration verwendet die Modbus-Geräteadressen `110` (HSM) und `111` (WPM 1) und setzt einen deaktivierten MIRA-Modbus-Login voraus.
- Die Integration sendet ausschließlich Leseanfragen. Das Registerlayout ist auf OVUM MIRA ausgelegt. Andere Geräte und abweichende Firmwarestände können andere Register verwenden.

<!-- ha-marketplace:exclude-start -->

## Installation

[![OVUM MIRA im Home Assistant Marketplace öffnen](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=exbachi&repository=ovum-mira-home-assistant&category=integration)

Für eine manuelle Installation lade eine [Veröffentlichung](https://github.com/exbachi/ovum-mira-home-assistant/releases) herunter, kopiere `custom_components/ovum_mira` nach `/config/custom_components/ovum_mira` und starte Home Assistant neu. Bei einem Update ersetze den Integrationsordner und starte Home Assistant neu. Behalte den bestehenden Integrationseintrag, um Entitätszuordnung und Zählerstand zu behalten.

<!-- ha-marketplace:exclude-end -->

## Einrichtung

Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen → OVUM MIRA**. Gib IP-Adresse oder Hostname und Modbus-TCP-Port ein. Die Einrichtung prüft beide Geräteadressen mit je einer Leseabfrage. Unter **Einstellungen → Konnektivität → Modbus** findest du die gemeinsam genutzte Verbindung.

Home Assistant erzeugt die IDs neuer Entitäten anhand des in deiner Instanz eingestellten Entitäts-ID-Formats. Die Berechnungen verwenden interne Kennungen, sodass du die IDs später umbenennen kannst. Prüfe danach eigene Dashboard- und Automationsverweise.

Die Energiezähler berechnen kWh aus den Leistungswerten und speichern ihren Stand lokal. Bei einem Neustart wird der gespeicherte Stand fortgeführt. Längere Messlücken werden nicht nachträglich geschätzt. Die Zähler können daher vom geeichten Strom- oder Wärmemengenzähler abweichen.

## Geräteinformationen und Diagnose

Beim Laden liest die Integration die Typkennung, Seriennummer und Firmware von Regler und Wärmepumpenmodul aus, soweit die Anlage diese Daten über Modbus meldet. Informationen zum Regler erscheinen am bestehenden OVUM-MIRA-Gerät. Meldet das Wärmepumpenmodul eigene Daten, erscheint es als verbundenes Gerät **OVUM MIRA WPM**.

Unter **Diagnose** stehen der numerische Statuscode, die numerische PV-Vorgabe und die beiden ausgelesenen Warmwasser-Einstellungen. Der lesbare Betriebsstatus und PV-Modus, die aktiven Soll- und Istwerte sowie die Energie- und Effizienzkennzahlen bleiben unter den regulären Sensoren.

## Bestehende YAML-Einrichtung übernehmen

Die Übernahme ist für das bisherige OVUM-Paket mit den unterstützten eindeutigen IDs vorgesehen. Für eine andere YAML-Konfiguration müssen die bisherigen Entitäten und Zähler individuell zugeordnet werden.

1. Erstelle ein Home-Assistant-Backup mit Konfiguration, Entitätenregistrierung und Recorder-Datenbank. Bei externer Recorder-Datenbank sichere diese zusätzlich. Sichere die bisherigen OVUM-YAML-Dateien und notiere die Zählerstände.
2. Installiere die Integration. Nimm die bisherigen OVUM-Definitionen für Modbus-Sensoren und Energiehelfer aus der geladenen YAML-Konfiguration. Starte Home Assistant regulär neu, damit die bisherigen Zählerstände beim Beenden gespeichert werden.
3. Füge **OVUM MIRA** für dieselbe Wärmepumpe hinzu und wähle **Vorhandene OVUM-Entitäten und Energiehelfer aus YAML übernehmen**. Die Übernahme behält die IDs der zugeordneten Entitäten bei.
4. Prüfe die 29 Sensoren, die acht Energiezähler und deren bisherigen Verlauf. Bei fehlenden Zählerständen prüfe **Einstellungen → System → Reparaturen** und das zuvor erstellte Backup.

## Fehler melden

Melde Probleme mit Home-Assistant-Version, Integrationsversion, Firmwarestand der Wärmepumpe und relevanten, bereinigten Logauszügen in den [GitHub Issues](https://github.com/exbachi/ovum-mira-home-assistant/issues).
