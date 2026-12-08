# Lightning Alert → APRS + Web Dashboard

Sledovanie bleskov v okruhu **150 km od Košíc** cez Blitzortung MQTT.  
Pri dosiahnutí prahu (predvolene 5 úderov za 10 minút) odošle APRS status správu a zobrazuje živý dashboard s mapou a grafmi.

## Funkcie

- MQTT odber z Blitzortung (geohashes okolo SK)
- Filtrovanie úderov v rádiuse 150 km od Košíc (48.72, 21.26)
- APRS alert (status packet) s počtom a smerom najbližšieho úderu
- Web dashboard:
  - interaktívna mapa (Leaflet)
  - graf počtu úderov po minútach
  - histogram vzdialeností

## Inštalácia

```bash
pip install -r requirements.txt
```

## Konfigurácia

V súbore `lightning_alert.py` uprav:

```python
CALLSIGN   = "OM8AKX"        # tvoj callsign
PASSCODE   = "20406"         # APRS-IS passcode
SSID       = "-15"

CENTER_LAT = 48.72
CENTER_LON = 21.26
RADIUS_KM  = 150

MIN_STRIKES     = 5
TIME_WINDOW_SEC = 600   # 10 minút
COOLDOWN_SEC    = 900   # 15 min medzi alertmi
```

## Spustenie

```bash
python lightning_alert.py
```

Dashboard beží na `http://0.0.0.0:8081`

## Poznámky

- APRS-IS passcode vygeneruj napr. na [https://apps.magicbug.co.uk/passcode/](https://apps.magicbug.co.uk/passcode/)
- MQTT broker: `blitzortung.ha.sed.pl:1883`
- Skript je určený pre amateur radio (OM8AKX)

## Licencia

MIT – voľne použite a upravte.
