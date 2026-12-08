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

## Rýchla inštalácia (odporúčané)

```bash
git clone https://github.com/OM8AKX/lightning-alert-aprs.git
cd lightning-alert-aprs

# Uprav konfiguráciu (callsign, passcode, ...)
nano lightning_alert.py

# Spusti inštalačný skript (vytvorí venv + systemd službu)
chmod +x install.sh
./install.sh
```

Skript:
1. Vytvorí virtuálne prostredie
2. Nainštaluje závislosti
3. Vytvorí a povolí systemd službu
4. Ponúkne spustenie

## Manuálna inštalácia

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Spustenie ako služba (systemd)

1. Uprav súbor `lightning-alert.service` (User a cesty)
2. Skopíruj:
   ```bash
   sudo cp lightning-alert.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now lightning-alert
   ```

### Ovládanie služby

```bash
sudo systemctl start lightning-alert     # spustiť
sudo systemctl stop lightning-alert      # zastaviť
sudo systemctl restart lightning-alert   # reštart
sudo systemctl status lightning-alert   # stav
journalctl -u lightning-alert -f        # živé logy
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

## Dashboard

Po spustení dostupný na: **http://&lt;IP-adresa&gt;:8081**

## Poznámky

- APRS-IS passcode vygeneruj napr. na [https://apps.magicbug.co.uk/passcode/](https://apps.magicbug.co.uk/passcode/)
- MQTT broker: `blitzortung.ha.sed.pl:1883`
- Skript je určený pre amateur radio (OM8AKX)
- Odporúčané spúšťať na Raspberry Pi alebo serveri, ktorý beží 24/7

## Licencia

MIT – voľne použite a upravte.
