# Lightning Alert → APRS + Web Dashboard

Sledovanie bleskov na **celom Slovensku + 20 km za hranicami** cez Blitzortung MQTT.  
Pri dosiahnutí prahu (predvolene 5 úderov za 10 minút) odošle APRS status správu a zobrazuje živý dashboard s mapou, grafmi a históriou.

## Funkcie

- MQTT odber z Blitzortung (geohashes pokrývajúce celé SK)
- Filtrovanie úderov: **celé Slovensko + cca 20 km** za hranicami
- APRS alert (status packet) s počtom a smerom najbližšieho úderu od stredu SR
- Web dashboard:
  - interaktívna mapa (Leaflet) s vyznačenou oblasťou
  - súhrnné karty (celkom, najbližší, priemer, peak/min)
  - graf aktivity po minútach
  - histogram vzdialeností od stredu Slovenska
- **História úderov** (SQLite):
  - týždeň (po dňoch)
  - mesiac (po dňoch)
  - rok (po týždňoch)
  - 10 rokov (po rokoch)
- Systemd služba + inštalačný skript

## Rýchla inštalácia (odporúčané)

```bash
git clone https://github.com/OM8AKX/lightning-alert-aprs.git
cd lightning-alert-aprs

# Uprav konfiguráciu (callsign, passcode, nadpis, …)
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
python lightning_alert.py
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

# Stred SR (na výpočet vzdialenosti / smeru v APRS)
CENTER_LAT = 48.67
CENTER_LON = 19.70

# Oblasť sledovania: Slovensko + ~20 km
SK_LAT_MIN = 47.55
SK_LAT_MAX = 49.80
SK_LON_MIN = 16.55
SK_LON_MAX = 22.85

MIN_STRIKES     = 5          # prah pre APRS alert
TIME_WINDOW_SEC = 600        # 10 minút
COOLDOWN_SEC    = 900        # 15 min medzi alertmi

DASHBOARD_TITLE = "⚡ Blesky – Slovensko + 20 km"
```

## Dashboard

Po spustení dostupný na: **http://&lt;IP-adresa&gt;:8081**

## Poznámky

- APRS-IS passcode vygeneruj napr. na [https://apps.magicbug.co.uk/passcode/](https://apps.magicbug.co.uk/passcode/)
- MQTT broker: `blitzortung.ha.sed.pl:1883`
- História sa ukladá do `strikes.db` (SQLite) – začína sa zbierať od spustenia tejto verzie
- Odporúčané spúšťať na Raspberry Pi alebo serveri, ktorý beží 24/7
- Projekt pre amateur radio (OM8AKX)

## Licencia

MIT – voľne použite a upravte.
