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
    distances = []
    for ts, dist, _, _ in recent_strikes:
        idx = min(5, int(dist // 25))
        bins[idx] += 1
        times.append(ts)
        distances.append(dist)

    # počet za posledných 10 minút po minútach
    minute_counts = [0]*10
    for ts in times:
        age_min = int((now - ts) // 60)
        if 0 <= age_min < 10:
            minute_counts[9 - age_min] += 1

    nearest = round(min(distances), 1) if distances else None
    farthest = round(max(distances), 1) if distances else None
    avg_dist = round(sum(distances) / len(distances), 1) if distances else None
    peak_min = max(minute_counts) if minute_counts else 0

    return jsonify({
        "distance_bins": bins,
        "distance_labels": ["0–25", "25–50", "50–75", "75–100", "100–125", "125–150"],
        "time_counts": minute_counts,
        "time_labels": [f"-{9-i} min" for i in range(10)],
        "total": len(distances),
        "nearest_km": nearest,
        "farthest_km": farthest,
        "avg_km": avg_dist,
        "peak_per_min": peak_min
    })

# -------------------- HTML Dashboard --------------------
DASHBOARD = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
  :root {
    --bg: #0f172a;
    --card: #1e293b;
    --border: #334155;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --orange: #f97316;
    --red: #ef4444;
    --green: #22c55e;
  }
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--text); }
  header {
    padding:14px 20px; background:var(--card);
    display:flex; justify-content:space-between; align-items:center;
    border-bottom:1px solid var(--border);
  }
  h1 { margin:0; font-size:1.25rem; font-weight:600; }
  #status { font-size:0.85rem; color:var(--muted); }
  #map { height:48vh; min-height:280px; }

  .stats {
    display:grid;
    grid-template-columns:repeat(4, 1fr);
    gap:12px;
    padding:16px 16px 0;
  }
  .stat-card {
    background:var(--card);
    border-radius:12px;
    padding:14px 16px;
    border:1px solid var(--border);
    text-align:center;
  }
  .stat-card .value {
    font-size:1.6rem;
    font-weight:700;
    line-height:1.2;
  }
  .stat-card .label {
    font-size:0.75rem;
    color:var(--muted);
    margin-top:4px;
    text-transform:uppercase;
    letter-spacing:0.04em;
  }
  .stat-card.total .value { color:var(--accent); }
  .stat-card.nearest .value { color:var(--red); }
  .stat-card.avg .value { color:var(--orange); }
  .stat-card.peak .value { color:var(--green); }

  .charts {
    display:grid;
    grid-template-columns:1fr 1fr;
    gap:16px;
    padding:16px;
  }
  .card {
    background:var(--card);
    border-radius:12px;
    padding:16px;
    border:1px solid var(--border);
  }
  .card h2 {
    margin:0 0 12px;
    font-size:0.9rem;
    font-weight:600;
    color:var(--muted);
    text-transform:uppercase;
    letter-spacing:0.04em;
  }
  .chart-wrap { position:relative; height:220px; }

  @media (max-width:900px) {
    .stats { grid-template-columns:repeat(2, 1fr); }
    .charts { grid-template-columns:1fr; }
    #map { height:40vh; }
  }
  @media (max-width:500px) {
    .stats { grid-template-columns:1fr 1fr; }
    h1 { font-size:1.05rem; }
  }
</style>
</head>
<body>
<header>
  <h1>{{ title }}</h1>
  <div id="status">Načítavam…</div>
</header>

<div id="map"></div>

<div class="stats">
  <div class="stat-card total">
    <div class="value" id="statTotal">–</div>
    <div class="label">Celkom (10 min)</div>
  </div>
  <div class="stat-card nearest">
    <div class="value" id="statNearest">–</div>
    <div class="label">Najbližší</div>
  </div>
  <div class="stat-card avg">
    <div class="value" id="statAvg">–</div>
    <div class="label">Priemer</div>
  </div>
  <div class="stat-card peak">
    <div class="value" id="statPeak">–</div>
    <div class="label">Peak / min</div>
  </div>
</div>

<div class="charts">
  <div class="card">
    <h2>Aktivita po minútach</h2>
    <div class="chart-wrap"><canvas id="timeChart"></canvas></div>
  </div>
  <div class="card">
    <h2>Vzdialenosť úderov (km)</h2>
    <div class="chart-wrap"><canvas id="distChart"></canvas></div>
  </div>
</div>

<script>
const map = L.map('map').setView([48.72, 21.26], 8);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '© OpenStreetMap'
}).addTo(map);

const circle = L.circle([48.72, 21.26], {
  radius: 150000,
  color: '#38bdf8',
  weight: 2,
  fillOpacity: 0.04
}).addTo(map);

let markers = L.layerGroup().addTo(map);

// Spoločné nastavenia grafov
const chartDefaults = {
  responsive: true,
  maintainAspectRatio: false,
  animation: { duration: 600, easing: 'easeOutQuart' },
  plugins: {
    legend: { display: false },
    tooltip: {
      backgroundColor: '#1e293b',
      titleColor: '#e2e8f0',
      bodyColor: '#94a3b8',
      borderColor: '#334155',
      borderWidth: 1,
      padding: 10,
      displayColors: false
    }
  },
  scales: {
    y: {
      beginAtZero: true,
      ticks: {
        color: '#94a3b8',
        precision: 0,
        font: { size: 11 }
      },
      grid: { color: 'rgba(51,65,85,0.6)', drawBorder: false }
    },
    x: {
      ticks: {
        color: '#94a3b8',
        font: { size: 11 }
      },
      grid: { display: false }
    }
  }
};

// Časový graf – čiara s výplňou
const timeChart = new Chart(document.getElementById('timeChart'), {
  type: 'line',
  data: {
    labels: [],
    datasets: [{
      label: 'Blesky / min',
      data: [],
      borderColor: '#38bdf8',
      backgroundColor: 'rgba(56, 189, 248, 0.15)',
      borderWidth: 2.5,
      fill: true,
      tension: 0.35,
      pointRadius: 4,
      pointHoverRadius: 6,
      pointBackgroundColor: '#38bdf8',
      pointBorderColor: '#0f172a',
      pointBorderWidth: 2
    }]
  },
  options: {
    ...chartDefaults,
    plugins: {
      ...chartDefaults.plugins,
      tooltip: {
        ...chartDefaults.plugins.tooltip,
        callbacks: {
          label: ctx => `${ctx.parsed.y} úderov`
        }
      }
    }
  }
});

// Vzdialenostný graf – stĺpce s gradientom farieb
const distColors = [
  '#ef4444',  // 0-25   červená (blízko)
  '#f97316',  // 25-50  oranžová
  '#eab308',  // 50-75  žltá
  '#84cc16',  // 75-100 zelená
  '#22d3ee',  // 100-125 cyan
  '#38bdf8'   // 125-150 modrá
];

const distChart = new Chart(document.getElementById('distChart'), {
  type: 'bar',
  data: {
    labels: [],
    datasets: [{
      label: 'Počet',
      data: [],
      backgroundColor: distColors,
      borderColor: distColors.map(c => c),
      borderWidth: 0,
      borderRadius: 6,
      borderSkipped: false
    }]
  },
  options: {
    ...chartDefaults,
    plugins: {
      ...chartDefaults.plugins,
      tooltip: {
        ...chartDefaults.plugins.tooltip,
        callbacks: {
          title: ctx => `${ctx[0].label} km`,
          label: ctx => `${ctx.parsed.y} úderov`
        }
      }
    }
  }
});

function colorByAge(age) {
  if (age < 60)  return '#ef4444';
  if (age < 180) return '#f97316';
  if (age < 300) return '#eab308';
  return '#94a3b8';
}

function fmt(v, unit = '') {
  if (v === null || v === undefined) return '–';
  return unit ? `${v} ${unit}` : String(v);
}

async function refresh() {
  try {
    const [s, st] = await Promise.all([
      fetch('/api/strikes').then(r => r.json()),
      fetch('/api/stats').then(r => r.json())
    ]);

    // Status v hlavičke
    document.getElementById('status').textContent =
      `${s.count} bleskov za posledných 10 min  ·  ${new Date().toLocaleTimeString()}`;

    // Súhrnné karty
    document.getElementById('statTotal').textContent = st.total;
    document.getElementById('statNearest').textContent =
      st.nearest_km != null ? `${st.nearest_km} km` : '–';
    document.getElementById('statAvg').textContent =
      st.avg_km != null ? `${st.avg_km} km` : '–';
    document.getElementById('statPeak').textContent = st.peak_per_min;

    // Mapa
    markers.clearLayers();
    s.strikes.forEach(p => {
      L.circleMarker([p.lat, p.lon], {
        radius: 6,
        color: colorByAge(p.age),
        fillColor: colorByAge(p.age),
        fillOpacity: 0.85,
        weight: 1
      }).bindPopup(`<b>${p.dist} km</b><br>${p.time} UTC`).addTo(markers);
    });

    // Grafy
    timeChart.data.labels = st.time_labels;
    timeChart.data.datasets[0].data = st.time_counts;
    timeChart.update('active');

    distChart.data.labels = st.distance_labels;
    distChart.data.datasets[0].data = st.distance_bins;
    distChart.update('active');

  } catch (e) {
    console.error(e);
  }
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
