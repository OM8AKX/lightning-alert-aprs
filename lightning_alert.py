#!/usr/bin/env python3
"""
Lightning Alert → APRS + Web Dashboard (mapa + grafy)
Celé Slovensko + 20 km za hranicami, Blitzortung MQTT
História: týždeň / mesiac / rok / 10 rokov (SQLite)
"""

import json
import math
import time
import threading
import logging
import sqlite3
import os
from datetime import datetime, timezone, timedelta
from collections import deque
from flask import Flask, render_template_string, jsonify, request

import paho.mqtt.client as mqtt
import aprslib

# ====================== NASTAVENIA ======================
CALLSIGN   = "OM8AKX"        # ← zmeň
PASSCODE   = "20406"         # ← zmeň
SSID       = "-15"

CENTER_LAT = 48.67
CENTER_LON = 19.70

SK_LAT_MIN = 47.55
SK_LAT_MAX = 49.80
SK_LON_MIN = 16.55
SK_LON_MAX = 22.85

MIN_STRIKES     = 5
TIME_WINDOW_SEC = 600
COOLDOWN_SEC    = 900

MQTT_HOST = "blitzortung.ha.sed.pl"
MQTT_PORT = 1883

GEOHASHES = [
    "u2n", "u2p", "u2q", "u2r",
    "u2w", "u2x", "u2y", "u2z",
    "u8b", "u8c", "u8f", "u8g",
    "u8u", "u8v", "u8y", "u8z",
    "u9", "u3",
]

WEB_HOST = "0.0.0.0"
WEB_PORT = 8081

DASHBOARD_TITLE = "⚡ Blesky – Slovensko + 20 km"

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "strikes.db")
# ========================================================

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("lightning-aprs")

recent_strikes = deque(maxlen=2000)
last_alert_time = 0.0
_db_lock = threading.Lock()

app = Flask(__name__)

def init_db():
    with _db_lock:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS strikes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                dist REAL NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_strikes_ts ON strikes(ts)")
        conn.commit()
        conn.close()
    log.info("SQLite DB ready: %s", DB_PATH)

def save_strike(ts, lat, lon, dist):
    try:
        with _db_lock:
            conn = sqlite3.connect(DB_PATH)
            conn.execute("INSERT INTO strikes (ts, lat, lon, dist) VALUES (?, ?, ?, ?)", (ts, lat, lon, dist))
            conn.commit()
            conn.close()
    except Exception as e:
        log.error("DB save error: %s", e)

def get_db_collection_info():
    try:
        with _db_lock:
            conn = sqlite3.connect(DB_PATH)
            row = conn.execute("SELECT MIN(ts), COUNT(*) FROM strikes").fetchone()
            conn.close()
        if not row or row[0] is None:
            return {"since": None, "since_ts": None, "total_all": 0, "running_for": None}
        since_ts = row[0]
        total_all = row[1]
        since_dt = datetime.fromtimestamp(since_ts, timezone.utc)
        delta = time.time() - since_ts
        days = int(delta // 86400)
        hours = int((delta % 86400) // 3600)
        mins = int((delta % 3600) // 60)
        if days > 0:
            running = f"{days} d {hours} h"
        elif hours > 0:
            running = f"{hours} h {mins} min"
        else:
            running = f"{mins} min"
        return {
            "since": since_dt.strftime("%d.%m.%Y %H:%M UTC"),
            "since_ts": since_ts,
            "total_all": total_all,
            "running_for": running,
        }
    except Exception as e:
        log.error("DB info error: %s", e)
        return {"since": None, "since_ts": None, "total_all": 0, "running_for": None}

def query_hourly_24h():
    now = time.time()
    since = now - 24 * 3600
    labels = []
    buckets = {}
    now_dt = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for i in range(23, -1, -1):
        hour_dt = now_dt - timedelta(hours=i)
        key = hour_dt.strftime("%Y-%m-%d %H")
        labels.append(hour_dt.strftime("%H:00"))
        buckets[key] = 0
    try:
        with _db_lock:
            conn = sqlite3.connect(DB_PATH)
            rows = conn.execute("SELECT ts FROM strikes WHERE ts >= ?", (since,)).fetchall()
            conn.close()
        for (ts,) in rows:
            hour_dt = datetime.fromtimestamp(ts, timezone.utc).replace(minute=0, second=0, microsecond=0)
            key = hour_dt.strftime("%Y-%m-%d %H")
            if key in buckets:
                buckets[key] += 1
        ordered_keys = []
        for i in range(23, -1, -1):
            hour_dt = now_dt - timedelta(hours=i)
            ordered_keys.append(hour_dt.strftime("%Y-%m-%d %H"))
        counts = [buckets[k] for k in ordered_keys]
        return {"hour_labels": labels, "hour_counts": counts, "hour_total": sum(counts)}
    except Exception as e:
        log.error("hourly 24h error: %s", e)
        return {"hour_labels": labels, "hour_counts": [0]*24, "hour_total": 0}

def query_history(period):
    now = time.time()
    periods = {"week": 7*86400, "month": 30*86400, "year": 365*86400, "10y": 10*365*86400}
    if period not in periods:
        period = "week"
    since = now - periods[period]
    with _db_lock:
        conn = sqlite3.connect(DB_PATH)
        rows = conn.execute("SELECT ts, dist FROM strikes WHERE ts >= ? ORDER BY ts", (since,)).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM strikes WHERE ts >= ?", (since,)).fetchone()[0]
        nearest = conn.execute("SELECT MIN(dist) FROM strikes WHERE ts >= ?", (since,)).fetchone()[0]
        avg_dist = conn.execute("SELECT AVG(dist) FROM strikes WHERE ts >= ?", (since,)).fetchone()[0]
        conn.close()
    buckets = {}
    labels = []
    if period == "week":
        for i in range(6, -1, -1):
            day = datetime.now(timezone.utc).date() - timedelta(days=i)
            key = day.isoformat()
            labels.append(day.strftime("%d.%m."))
            buckets[key] = 0
        for ts, _ in rows:
            day = datetime.fromtimestamp(ts, timezone.utc).date().isoformat()
            if day in buckets:
                buckets[day] += 1
        counts = [buckets[k] for k in sorted(buckets.keys())]
    elif period == "month":
        for i in range(29, -1, -1):
            day = datetime.now(timezone.utc).date() - timedelta(days=i)
            key = day.isoformat()
            labels.append(day.strftime("%d.%m."))
            buckets[key] = 0
        for ts, _ in rows:
            day = datetime.fromtimestamp(ts, timezone.utc).date().isoformat()
            if day in buckets:
                buckets[day] += 1
        counts = [buckets[k] for k in sorted(buckets.keys())]
    elif period == "year":
        now_dt = datetime.now(timezone.utc)
        ordered_keys = []
        for i in range(51, -1, -1):
            week_start = (now_dt - timedelta(weeks=i)).date()
            iso = week_start.isocalendar()
            key = f"{iso[0]}-W{iso[1]:02d}"
            ordered_keys.append(key)
            buckets[key] = 0
        labels = [k.split("-W")[1] for k in ordered_keys]
        for ts, _ in rows:
            dt = datetime.fromtimestamp(ts, timezone.utc)
            iso = dt.isocalendar()
            key = f"{iso[0]}-W{iso[1]:02d}"
            if key in buckets:
                buckets[key] += 1
        counts = [buckets[k] for k in ordered_keys]
    else:
        current_year = datetime.now(timezone.utc).year
        for y in range(current_year - 9, current_year + 1):
            key = str(y)
            labels.append(key)
            buckets[key] = 0
        for ts, _ in rows:
            y = str(datetime.fromtimestamp(ts, timezone.utc).year)
            if y in buckets:
                buckets[y] += 1
        counts = [buckets[k] for k in labels]
    return {"period": period, "labels": labels, "counts": counts, "total": total,
            "nearest_km": round(nearest, 1) if nearest is not None else None,
            "avg_km": round(avg_dist, 1) if avg_dist is not None else None}

def in_watch_area(lat, lon):
    return SK_LAT_MIN <= lat <= SK_LAT_MAX and SK_LON_MIN <= lon <= SK_LON_MAX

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
        text = f"Blesky {count}x na Slovensku (+20km), najblizsi {nearest_km:.0f}km {direction} od stredu SR (Blitzortung)"
        packet = f"{CALLSIGN}{SSID}>APRS,TCPIP*:>{text}"
        AIS.sendall(packet)
        log.info(f"APRS: {text}")
        last_alert_time = now
        AIS.close()
    except Exception as e:
        log.error(f"APRS error: {e}")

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
        if not in_watch_area(lat, lon):
            return
        now = time.time()
        dist = haversine(CENTER_LAT, CENTER_LON, lat, lon)
        recent_strikes.append((now, dist, lat, lon))
        save_strike(now, lat, lon, dist)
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

@app.route("/api/strikes")
def api_strikes():
    now = time.time()
    points = []
    for ts, dist, lat, lon in list(recent_strikes):
        age = int(now - ts)
        points.append({"lat": lat, "lon": lon, "dist": round(dist, 1),
                       "age": age, "time": datetime.fromtimestamp(ts, timezone.utc).strftime("%H:%M:%S")})
    return jsonify({"center": {"lat": CENTER_LAT, "lon": CENTER_LON},
                    "bounds": {"lat_min": SK_LAT_MIN, "lat_max": SK_LAT_MAX, "lon_min": SK_LON_MIN, "lon_max": SK_LON_MAX},
                    "count": len(points), "strikes": points})

@app.route("/api/stats")
def api_stats():
    now = time.time()
    bins = [0] * 5
    times = []
    distances = []
    for ts, dist, _, _ in recent_strikes:
        idx = min(4, int(dist // 50))
        bins[idx] += 1
        times.append(ts)
        distances.append(dist)
    minute_counts = [0] * 10
    for ts in times:
        age_min = int((now - ts) // 60)
        if 0 <= age_min < 10:
            minute_counts[9 - age_min] += 1
    nearest = round(min(distances), 1) if distances else None
    avg_dist = round(sum(distances) / len(distances), 1) if distances else None
    peak_min = max(minute_counts) if minute_counts else 0
    db_info = get_db_collection_info()
    hourly = query_hourly_24h()
    return jsonify({
        "distance_bins": bins,
        "distance_labels": ["0–50", "50–100", "100–150", "150–200", "200–250"],
        "time_counts": minute_counts,
        "time_labels": [f"-{9-i} min" for i in range(10)],
        "total": len(distances),
        "nearest_km": nearest,
        "avg_km": avg_dist,
        "peak_per_min": peak_min,
        "db_since": db_info["since"],
        "db_running_for": db_info["running_for"],
        "db_total_all": db_info["total_all"],
        "hour_labels": hourly["hour_labels"],
        "hour_counts": hourly["hour_counts"],
        "hour_total": hourly["hour_total"],
    })

@app.route("/api/history")
def api_history():
    period = request.args.get("period", "week")
    return jsonify(query_history(period))

DASHBOARD = r'''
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
  :root { --bg:#0f172a; --card:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; --accent:#38bdf8; --orange:#f97316; --red:#ef4444; --green:#22c55e; }
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--text); }
  header { padding:14px 20px; background:var(--card); display:flex; justify-content:space-between; align-items:center; gap:12px; border-bottom:1px solid var(--border); flex-wrap:wrap; }
  h1 { margin:0; font-size:1.25rem; font-weight:600; }
  .header-right { text-align:right; }
  #status { font-size:0.85rem; color:var(--muted); }
  #dbInfo { font-size:0.8rem; color:#64748b; margin-top:2px; }
  #map { height:42vh; min-height:240px; }
  .stats { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; padding:16px 16px 0; }
  .stat-card { background:var(--card); border-radius:12px; padding:14px 16px; border:1px solid var(--border); text-align:center; }
  .stat-card .value { font-size:1.6rem; font-weight:700; line-height:1.2; }
  .stat-card .label { font-size:0.75rem; color:var(--muted); margin-top:4px; text-transform:uppercase; letter-spacing:0.04em; }
  .stat-card.total .value { color:var(--accent); }
  .stat-card.nearest .value { color:var(--red); }
  .stat-card.avg .value { color:var(--orange); }
  .stat-card.peak .value { color:var(--green); }
  .charts { display:grid; grid-template-columns:1fr 1fr; gap:16px; padding:16px; }
  .charts-full { padding:0 16px 16px; }
  .card { background:var(--card); border-radius:12px; padding:16px; border:1px solid var(--border); }
  .card h2 { margin:0 0 12px; font-size:0.9rem; font-weight:600; color:var(--muted); text-transform:uppercase; letter-spacing:0.04em; }
  .chart-wrap { position:relative; height:200px; }
  .chart-wrap-lg { height:240px; }
  .history-section { padding:0 16px 24px; }
  .history-header { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:12px; }
  .history-header h2 { margin:0; font-size:0.95rem; font-weight:600; color:var(--muted); text-transform:uppercase; letter-spacing:0.04em; }
  .period-btns { display:flex; gap:6px; flex-wrap:wrap; }
  .period-btns button { background:var(--card); border:1px solid var(--border); color:var(--muted); padding:6px 14px; border-radius:8px; cursor:pointer; font-size:0.85rem; transition:all 0.15s; }
  .period-btns button:hover { border-color:var(--accent); color:var(--text); }
  .period-btns button.active { background:rgba(56,189,248,0.15); border-color:var(--accent); color:var(--accent); }
  .history-card { background:var(--card); border-radius:12px; padding:16px; border:1px solid var(--border); }
  .history-stats { display:flex; gap:24px; margin-bottom:12px; flex-wrap:wrap; }
  .history-stats .hs { font-size:0.9rem; }
  .history-stats .hs span { color:var(--accent); font-weight:600; }
  .history-chart-wrap { position:relative; height:260px; }
  @media (max-width:900px) { .stats { grid-template-columns:repeat(2,1fr); } .charts { grid-template-columns:1fr; } #map { height:36vh; } }
  @media (max-width:500px) { .stats { grid-template-columns:1fr 1fr; } h1 { font-size:1.05rem; } }
</style>
</head>
<body>
<header>
  <h1>{{ title }}</h1>
  <div class="header-right">
    <div id="status">Načítavam…</div>
    <div id="dbInfo"></div>
  </div>
</header>
<div id="map"></div>
<div class="stats">
  <div class="stat-card total"><div class="value" id="statTotal">–</div><div class="label">Celkom (10 min)</div></div>
  <div class="stat-card nearest"><div class="value" id="statNearest">–</div><div class="label">Najbližší*</div></div>
  <div class="stat-card avg"><div class="value" id="statAvg">–</div><div class="label">Priemer*</div></div>
  <div class="stat-card peak"><div class="value" id="statPeak">–</div><div class="label">Peak / min</div></div>
</div>
<div class="charts">
  <div class="card"><h2>Aktivita po minútach</h2><div class="chart-wrap"><canvas id="timeChart"></canvas></div></div>
  <div class="card"><h2>Vzdialenosť od stredu SR (km)</h2><div class="chart-wrap"><canvas id="distChart"></canvas></div></div>
</div>
<div class="charts-full">
  <div class="card">
    <h2>Počet úderov za 24 hodín <span id="hourTotalLabel" style="font-weight:400;color:#94a3b8;text-transform:none;letter-spacing:0;"></span></h2>
    <div class="chart-wrap chart-wrap-lg"><canvas id="hourChart"></canvas></div>
  </div>
</div>
<div class="history-section">
  <div class="history-header">
    <h2>História úderov</h2>
    <div class="period-btns">
      <button data-period="week" class="active">Týždeň</button>
      <button data-period="month">Mesiac</button>
      <button data-period="year">Rok</button>
      <button data-period="10y">10 rokov</button>
    </div>
  </div>
  <div class="history-card">
    <div class="history-stats">
      <div class="hs">Celkom: <span id="histTotal">–</span></div>
      <div class="hs">Najbližší*: <span id="histNearest">–</span></div>
      <div class="hs">Priemer*: <span id="histAvg">–</span></div>
    </div>
    <div class="history-chart-wrap"><canvas id="historyChart"></canvas></div>
  </div>
  <p style="font-size:0.75rem;color:#64748b;margin:8px 2px 0;">* vzdialenosť od geografického stredu Slovenska</p>
</div>
<script>
const map = L.map('map').setView([48.67, 19.70], 7);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap' }).addTo(map);
const boundsRect = L.rectangle([[47.55, 16.55], [49.80, 22.85]], { color: '#38bdf8', weight: 2, fillOpacity: 0.04, dashArray: '6 4' }).addTo(map);
map.fitBounds(boundsRect.getBounds(), { padding: [20, 20] });
let markers = L.layerGroup().addTo(map);
let currentPeriod = 'week';
const chartDefaults = {
  responsive: true, maintainAspectRatio: false,
  animation: { duration: 500, easing: 'easeOutQuart' },
  plugins: { legend: { display: false }, tooltip: { backgroundColor: '#1e293b', titleColor: '#e2e8f0', bodyColor: '#94a3b8', borderColor: '#334155', borderWidth: 1, padding: 10, displayColors: false } },
  scales: {
    y: { beginAtZero: true, ticks: { color: '#94a3b8', precision: 0, font: { size: 11 } }, grid: { color: 'rgba(51,65,85,0.6)', drawBorder: false } },
    x: { ticks: { color: '#94a3b8', font: { size: 11 }, maxRotation: 45 }, grid: { display: false } }
  }
};
const timeChart = new Chart(document.getElementById('timeChart'), {
  type: 'line',
  data: { labels: [], datasets: [{ label: 'Blesky / min', data: [], borderColor: '#38bdf8', backgroundColor: 'rgba(56, 189, 248, 0.15)', borderWidth: 2.5, fill: true, tension: 0.35, pointRadius: 4, pointHoverRadius: 6, pointBackgroundColor: '#38bdf8', pointBorderColor: '#0f172a', pointBorderWidth: 2 }] },
  options: { ...chartDefaults, plugins: { ...chartDefaults.plugins, tooltip: { ...chartDefaults.plugins.tooltip, callbacks: { label: ctx => `${ctx.parsed.y} úderov` } } } }
});
const distColors = ['#ef4444','#f97316','#eab308','#22d3ee','#38bdf8'];
const distChart = new Chart(document.getElementById('distChart'), {
  type: 'bar',
  data: { labels: [], datasets: [{ label: 'Počet', data: [], backgroundColor: distColors, borderWidth: 0, borderRadius: 6, borderSkipped: false }] },
  options: { ...chartDefaults, plugins: { ...chartDefaults.plugins, tooltip: { ...chartDefaults.plugins.tooltip, callbacks: { title: ctx => `${ctx[0].label} km`, label: ctx => `${ctx.parsed.y} úderov` } } } }
});
const hourChart = new Chart(document.getElementById('hourChart'), {
  type: 'bar',
  data: { labels: [], datasets: [{ label: 'Údery / h', data: [], backgroundColor: 'rgba(56, 189, 248, 0.7)', borderWidth: 0, borderRadius: 4, borderSkipped: false }] },
  options: { ...chartDefaults, plugins: { ...chartDefaults.plugins, tooltip: { ...chartDefaults.plugins.tooltip, callbacks: { label: ctx => `${ctx.parsed.y} úderov` } } } }
});
const historyChart = new Chart(document.getElementById('historyChart'), {
  type: 'bar',
  data: { labels: [], datasets: [{ label: 'Údery', data: [], backgroundColor: 'rgba(56, 189, 248, 0.7)', borderWidth: 0, borderRadius: 4, borderSkipped: false }] },
  options: { ...chartDefaults, plugins: { ...chartDefaults.plugins, tooltip: { ...chartDefaults.plugins.tooltip, callbacks: { label: ctx => `${ctx.parsed.y} úderov` } } } }
});
function colorByAge(age) {
  if (age < 60) return '#ef4444';
  if (age < 180) return '#f97316';
  if (age < 300) return '#eab308';
  return '#94a3b8';
}
async function loadHistory(period) {
  currentPeriod = period;
  document.querySelectorAll('.period-btns button').forEach(btn => btn.classList.toggle('active', btn.dataset.period === period));
  try {
    const h = await fetch(`/api/history?period=${period}`).then(r => r.json());
    document.getElementById('histTotal').textContent = h.total.toLocaleString('sk-SK');
    document.getElementById('histNearest').textContent = h.nearest_km != null ? `${h.nearest_km} km` : '–';
    document.getElementById('histAvg').textContent = h.avg_km != null ? `${h.avg_km} km` : '–';
    historyChart.data.labels = h.labels;
    historyChart.data.datasets[0].data = h.counts;
    const max = Math.max(...h.counts, 1);
    historyChart.data.datasets[0].backgroundColor = h.counts.map(c => {
      const t = c / max;
      if (t > 0.7) return 'rgba(239, 68, 68, 0.8)';
      if (t > 0.4) return 'rgba(249, 115, 22, 0.75)';
      if (t > 0.15) return 'rgba(234, 179, 8, 0.7)';
      return 'rgba(56, 189, 248, 0.65)';
    });
    historyChart.update('active');
  } catch (e) { console.error('History error', e); }
}
document.querySelectorAll('.period-btns button').forEach(btn => btn.addEventListener('click', () => loadHistory(btn.dataset.period)));
async function refresh() {
  try {
    const [s, st] = await Promise.all([fetch('/api/strikes').then(r => r.json()), fetch('/api/stats').then(r => r.json())]);
    document.getElementById('status').textContent = `${s.count} bleskov za posledných 10 min  ·  ${new Date().toLocaleTimeString()}`;
    const dbEl = document.getElementById('dbInfo');
    if (st.db_since) {
      dbEl.textContent = `Dáta od ${st.db_since}  ·  beží ${st.db_running_for}  ·  ${st.db_total_all.toLocaleString('sk-SK')} záznamov`;
    } else {
      dbEl.textContent = 'Databáza zatiaľ bez záznamov';
    }
    document.getElementById('statTotal').textContent = st.total;
    document.getElementById('statNearest').textContent = st.nearest_km != null ? `${st.nearest_km} km` : '–';
    document.getElementById('statAvg').textContent = st.avg_km != null ? `${st.avg_km} km` : '–';
    document.getElementById('statPeak').textContent = st.peak_per_min;
    markers.clearLayers();
    s.strikes.forEach(p => {
      L.circleMarker([p.lat, p.lon], { radius: 6, color: colorByAge(p.age), fillColor: colorByAge(p.age), fillOpacity: 0.85, weight: 1 })
        .bindPopup(`<b>${p.dist} km od stredu</b><br>${p.time} UTC`).addTo(markers);
    });
    timeChart.data.labels = st.time_labels;
    timeChart.data.datasets[0].data = st.time_counts;
    timeChart.update('active');
    distChart.data.labels = st.distance_labels;
    distChart.data.datasets[0].data = st.distance_bins;
    distChart.update('active');
    if (st.hour_labels) {
      hourChart.data.labels = st.hour_labels;
      hourChart.data.datasets[0].data = st.hour_counts;
      const maxH = Math.max(...st.hour_counts, 1);
      hourChart.data.datasets[0].backgroundColor = st.hour_counts.map(c => {
        const t = c / maxH;
        if (t > 0.7) return 'rgba(239, 68, 68, 0.8)';
        if (t > 0.4) return 'rgba(249, 115, 22, 0.75)';
        if (t > 0.15) return 'rgba(234, 179, 8, 0.7)';
        return 'rgba(56, 189, 248, 0.65)';
      });
      hourChart.update('active');
      const ht = document.getElementById('hourTotalLabel');
      if (ht) ht.textContent = st.hour_total != null ? `(celkom ${st.hour_total})` : '';
    }
  } catch (e) { console.error(e); }
}
refresh();
loadHistory('week');
setInterval(refresh, 15000);
setInterval(() => loadHistory(currentPeriod), 60000);
</script>
</body>
</html>
'''

@app.route("/")
def index():
    return render_template_string(DASHBOARD, title=DASHBOARD_TITLE)

if __name__ == "__main__":
    init_db()
    log.info("Spúšťam MQTT + Web dashboard na porte %d (SR + 20 km)", WEB_PORT)
    t = threading.Thread(target=mqtt_thread, daemon=True)
    t.start()
    app.run(host=WEB_HOST, port=WEB_PORT, debug=False, use_reloader=False)
