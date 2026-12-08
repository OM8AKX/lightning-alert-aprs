#!/usr/bin/env python3
"""
Lightning Alert → APRS + Web Dashboard (mapa + grafy)
Okruh 150 km od Košíc, Blitzortung MQTT
"""

import json
import math
import time
import threading
import logging
from datetime import datetime, timezone
from collections import deque
from flask import Flask, render_template_string, jsonify

import paho.mqtt.client as mqtt
import aprslib

# ====================== NASTAVENIA ======================
CALLSIGN   = "OM8AKX"        # ← zmeň
PASSCODE   = "20406"         # ← zmeň
SSID       = "-15"

CENTER_LAT = 48.72
CENTER_LON = 21.26
RADIUS_KM  = 150

MIN_STRIKES     = 5
TIME_WINDOW_SEC = 600
COOLDOWN_SEC    = 900

MQTT_HOST = "blitzortung.ha.sed.pl"
MQTT_PORT = 1883

GEOHASHES = ["u2x", "u2z", "u2w", "u2y", "u2r", "u2p", "u2n", "u2q", "u3", "u8", "u9"]

WEB_HOST = "0.0.0.0"
WEB_PORT = 8081

# Nadpis dashboardu (zobrazí sa v hlavičke a v title)
DASHBOARD_TITLE = "⚡ Výskyt bleskov do 150 km od Košíc"
# ========================================================

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("lightning-aprs")

# Dáta
recent_strikes = deque(maxlen=500)   # (timestamp, dist_km, lat, lon)
last_alert_time = 0.0
strike_history = deque(maxlen=120)   # pre graf (čas, počet)

app = Flask(__name__)

# -------------------- Pomocné funkcie --------------------
def haversine(lat1, lon1, lat2, lon2):
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return 2 * R * math.asin(math.sqrt(a))

def bearing(lat1, lon1, lat2, lon2):
    dlon = math.radians(lon2 - lon1)
    lat1r, lat2r = math.radians(lat1), math.radians(lat2)
    x = math.sin(dlon) * math.cos(lat2r)
    y = math.cos(lat1r) * math.sin(lat2r) - math.sin(lat1r) * math.cos(lat2r) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360) % 360

def direction_text(brng):
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][round(brng / 45) % 8]

def send_aprs_alert(count, nearest_km, direction):
    global last_alert_time
    now = time.time()
    if now - last_alert_time < COOLDOWN_SEC:
        return
    try:
        AIS = aprslib.IS(CALLSIGN + SSID, passwd=PASSCODE, port=14580)
        AIS.connect()
        text = f"Blesky {count}x v okruhu {RADIUS_KM}km od Kosic, najblizsi {nearest_km:.0f}km {direction} (Blitzortung)"
        packet = f"{CALLSIGN}{SSID}>APRS,TCPIP*:>{text}"
        AIS.sendall(packet)
        log.info(f"APRS: {text}")
        last_alert_time = now
        AIS.close()
    except Exception as e:
        log.error(f"APRS error: {e}")

# -------------------- MQTT --------------------
def on_connect(client, userdata, flags, reason_code, properties=None):
    if reason_code == 0:
        log.info("MQTT connected")
        for gh in GEOHASHES:
            client.subscribe(f"blitzortung/1.1/{'/'.join(gh)}/#", qos=0)
    else:
        log.error(f"MQTT failed: {reason_code}")

def on_message(client, userdata, msg):
    global recent_strikes, last_alert_time
    try:
        data = json.loads(msg.payload.decode())
        lat, lon = data.get("lat"), data.get("lon")
        if lat is None or lon is None:
            return
        dist = haversine(CENTER_LAT, CENTER_LON, lat, lon)
        if dist > RADIUS_KM:
            return

        now = time.time()
        recent_strikes.append((now, dist, lat, lon))

        # vyčisti staré
        while recent_strikes and recent_strikes[0][0] < now - TIME_WINDOW_SEC:
            recent_strikes.popleft()

        count = len(recent_strikes)
        if count >= MIN_STRIKES:
            nearest = min(recent_strikes, key=lambda x: x[1])
            brng = bearing(CENTER_LAT, CENTER_LON, nearest[2], nearest[3])
            send_aprs_alert(count, nearest[1], direction_text(brng))
            recent_strikes.clear()

    except Exception as e:
        log.error(f"Msg error: {e}")

def mqtt_thread():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, 60)
    client.loop_forever()

# -------------------- Web API --------------------
@app.route("/api/strikes")
def api_strikes():
    now = time.time()
    points = []
    for ts, dist, lat, lon in list(recent_strikes):
        age = int(now - ts)
        points.append({
            "lat": lat, "lon": lon, "dist": round(dist, 1),
            "age": age, "time": datetime.fromtimestamp(ts, timezone.utc).strftime("%H:%M:%S")
        })
    return jsonify({
        "center": {"lat": CENTER_LAT, "lon": CENTER_LON},
        "radius_km": RADIUS_KM,
        "count": len(points),
        "strikes": points
    })

@app.route("/api/stats")
def api_stats():
    now = time.time()
    # histogram vzdialeností
    bins = [0]*6  # 0-25, 25-50, 50-75, 75-100, 100-125, 125-150
    times = []
    for ts, dist, _, _ in recent_strikes:
        idx = min(5, int(dist // 25))
        bins[idx] += 1
        times.append(ts)

    # počet za posledných 10 minút po minútach
    minute_counts = [0]*10
    for ts in times:
        age_min = int((now - ts) // 60)
        if 0 <= age_min < 10:
            minute_counts[9 - age_min] += 1

    return jsonify({
        "distance_bins": bins,
        "distance_labels": ["0-25", "25-50", "50-75", "75-100", "100-125", "125-150"],
        "time_counts": minute_counts,
        "time_labels": [f"-{9-i}m" for i in range(10)]
    })

# -------------------- HTML Dashboard --------------------
DASHBOARD = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{{ title }}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
  body { margin:0; font-family: system-ui,sans-serif; background:#0f172a; color:#e2e8f0; }
  header { padding:12px 20px; background:#1e293b; display:flex; justify-content:space-between; align-items:center; }
  h1 { margin:0; font-size:1.3rem; }
  #status { font-size:0.9rem; color:#94a3b8; }
  #map { height:55vh; }
  .charts { display:grid; grid-template-columns:1fr 1fr; gap:16px; padding:16px; }
  .card { background:#1e293b; border-radius:12px; padding:16px; }
  canvas { max-height:220px; }
  @media (max-width:800px){ .charts{grid-template-columns:1fr;} #map{height:40vh;} }
</style>
</head>
<body>
<header>
  <h1>{{ title }}</h1>
  <div id="status">Načítavam…</div>
</header>
<div id="map"></div>
<div class="charts">
  <div class="card"><canvas id="timeChart"></canvas></div>
  <div class="card"><canvas id="distChart"></canvas></div>
</div>

<script>
const map = L.map('map').setView([48.72, 21.26], 8);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '© OpenStreetMap'
}).addTo(map);

const circle = L.circle([48.72, 21.26], {radius:150000, color:'#38bdf8', fillOpacity:0.05}).addTo(map);
let markers = L.layerGroup().addTo(map);

const timeChart = new Chart(document.getElementById('timeChart'), {
  type: 'bar',
  data: { labels: [], datasets: [{ label: 'Blesky / min', data: [], backgroundColor: '#38bdf8' }] },
  options: { plugins:{legend:{display:false}}, scales:{y:{beginAtZero:true, ticks:{color:'#94a3b8'}, grid:{color:'#334155'}}, x:{ticks:{color:'#94a3b8'}, grid:{color:'#334155'}}} }
});

const distChart = new Chart(document.getElementById('distChart'), {
  type: 'bar',
  data: { labels: [], datasets: [{ label: 'Počet', data: [], backgroundColor: '#f97316' }] },
  options: { plugins:{legend:{display:false}}, scales:{y:{beginAtZero:true, ticks:{color:'#94a3b8'}, grid:{color:'#334155'}}, x:{ticks:{color:'#94a3b8'}, grid:{color:'#334155'}}} }
});

function colorByAge(age) {
  if (age < 60) return '#ef4444';
  if (age < 180) return '#f97316';
  if (age < 300) return '#eab308';
  return '#94a3b8';
}

async function refresh() {
  try {
    const [s, st] = await Promise.all([
      fetch('/api/strikes').then(r=>r.json()),
      fetch('/api/stats').then(r=>r.json())
    ]);

    document.getElementById('status').textContent =
      `${s.count} bleskov za posledných 10 min | ${new Date().toLocaleTimeString()}`;

    markers.clearLayers();
    s.strikes.forEach(p => {
      L.circleMarker([p.lat, p.lon], {
        radius: 6, color: colorByAge(p.age), fillColor: colorByAge(p.age), fillOpacity: 0.8
      }).bindPopup(`${p.dist} km<br>${p.time} UTC`).addTo(markers);
    });

    timeChart.data.labels = st.time_labels;
    timeChart.data.datasets[0].data = st.time_counts;
    timeChart.update();

    distChart.data.labels = st.distance_labels;
    distChart.data.datasets[0].data = st.distance_bins;
    distChart.update();
  } catch(e) { console.error(e); }
}

refresh();
setInterval(refresh, 15000);
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(DASHBOARD, title=DASHBOARD_TITLE)

# -------------------- Main --------------------
if __name__ == "__main__":
    log.info("Spúšťam MQTT + Web dashboard na porte %d", WEB_PORT)
    t = threading.Thread(target=mqtt_thread, daemon=True)
    t.start()
    app.run(host=WEB_HOST, port=WEB_PORT, debug=False, use_reloader=False)
