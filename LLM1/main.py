import os
import io
import json
import time
import base64
import asyncio
from typing import Optional
from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from PIL import Image
import google.generativeai as genai
from dotenv import load_dotenv

# Load file .env jika ada
load_dotenv()

# Konfigurasi Gemini API Key
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
else:
    print("PERINGATAN: GEMINI_API_KEY tidak ditemukan di environment variables. Silakan atur di file .env")

# Konfigurasi MQTT Topics dari Environment Variables
TOPIC_TELEMETRY = os.getenv("TOPIC_TELEMETRY", "esp32/dht11/telemetry")
TOPIC_SOIL = os.getenv("TOPIC_SOIL", "inianggrek/soil")
TOPIC_MEJA1 = os.getenv("TOPIC_MEJA1", "inianggrek/meja1")
TOPIC_MEJA2 = os.getenv("TOPIC_MEJA2", "inianggrek/meja2")
TOPIC_MEJA3 = os.getenv("TOPIC_MEJA3", "inianggrek/meja3")
TOPIC_TDS = os.getenv("TOPIC_TDS", "inianggrek/tds")
TOPIC_PYRA = os.getenv("TOPIC_PYRA", "inianggrek/pyra")
TOPIC_THPR = os.getenv("TOPIC_THPR", "inianggrek/thpr")

TOPIC_CONTROL_MODE = os.getenv("TOPIC_CONTROL_MODE", "inianggrek/control/mode")
TOPIC_CONTROL_SPRAY = os.getenv("TOPIC_CONTROL_SPRAY", "inianggrek/control/spray")
TOPIC_CONTROL_MURNI = os.getenv("TOPIC_CONTROL_MURNI", "inianggrek/control/murni")
TOPIC_CONTROL_NUTRISI = os.getenv("TOPIC_CONTROL_NUTRISI", "inianggrek/control/nutrisi")
TOPIC_CONTROL_EXHAUST = os.getenv("TOPIC_CONTROL_EXHAUST", "inianggrek/control/exhaust")
TOPIC_THRESHOLDS = os.getenv("TOPIC_THRESHOLDS", "inianggrek/thresholds")

TOPIC_SP_SENSOR_PUB = os.getenv("TOPIC_SP_SENSOR_PUB", "inianggrek/sp/sensor")
TOPIC_SP_SENSOR_SUB = os.getenv("TOPIC_SP_SENSOR_SUB", "inianggrek/sp/sensorweb")
TOPIC_SP_SENSOR_REC = os.getenv("TOPIC_SP_SENSOR_REC", "inianggrek/sp/sensorstatus")

TOPIC_SP_NUTRISI_PUB = os.getenv("TOPIC_SP_NUTRISI_PUB", "inianggrek/sp/nutrisi")
TOPIC_SP_NUTRISI_SUB = os.getenv("TOPIC_SP_NUTRISI_SUB", "inianggrek/sp/nutrisiweb")
TOPIC_SP_NUTRISI_REC = os.getenv("TOPIC_SP_NUTRISI_REC", "inianggrek/sp/nutrisistatus")

TOPIC_SP_DURASI_PUB = os.getenv("TOPIC_SP_DURASI_PUB", "inianggrek/sp/durasi")
TOPIC_SP_DURASI_SUB = os.getenv("TOPIC_SP_DURASI_SUB", "inianggrek/sp/durasiweb")
TOPIC_SP_DURASI_REC = os.getenv("TOPIC_SP_DURASI_REC", "inianggrek/sp/durasistatus")

# Konfigurasi Topik MQTT (Status dari PLC)
TOPIC_STATUS_MODE = os.getenv("TOPIC_STATUS_MODE", "inianggrek/control/modeout")
TOPIC_STATUS_SPRAY = os.getenv("TOPIC_STATUS_SPRAY", "inianggrek/control/outspray")
TOPIC_STATUS_MURNI = os.getenv("TOPIC_STATUS_MURNI", "inianggrek/control/outmurni")
TOPIC_STATUS_NUTRISI = os.getenv("TOPIC_STATUS_NUTRISI", "inianggrek/control/outnutrisi")
TOPIC_STATUS_EXHAUST = os.getenv("TOPIC_STATUS_EXHAUST", "inianggrek/control/outexhaust")

TOPIC_RECEIPT_MODE = os.getenv("TOPIC_RECEIPT_MODE", "inianggrek/control")
TOPIC_RECEIPT_SPRAY = os.getenv("TOPIC_RECEIPT_SPRAY", "inianggrek/control/spraystatus")
TOPIC_RECEIPT_MURNI = os.getenv("TOPIC_RECEIPT_MURNI", "inianggrek/control/murnistatus")
TOPIC_RECEIPT_NUTRISI = os.getenv("TOPIC_RECEIPT_NUTRISI", "inianggrek/control/nutrisistatus")
TOPIC_RECEIPT_EXHAUST = os.getenv("TOPIC_RECEIPT_EXHAUST", "inianggrek/control/exhauststatus")


app = FastAPI(title="Orchid Health Diagnosis API")

LOGGING_INTERVAL_SECONDS = 60

class LogIntervalRequest(BaseModel):
    interval: int

@app.get("/health")
async def health_check():
    return {"status": "ok", "time": time.time()}

@app.get("/log-interval")
async def get_log_interval():
    return {"interval": LOGGING_INTERVAL_SECONDS}

@app.post("/set-log-interval")
async def set_log_interval(req: LogIntervalRequest):
    global LOGGING_INTERVAL_SECONDS
    LOGGING_INTERVAL_SECONDS = req.interval
    return {"status": "success", "interval": LOGGING_INTERVAL_SECONDS}

@app.post("/test-telegram")
async def test_telegram_endpoint():
    try:
        tds = _build_telemetry_payload().get("tds")
        tds_str = f"{tds} ppm" if tds is not None else "-- (PLC Offline)"
        send_telegram_alert(f"[TEST KONEKSI]\nNotifikasi Telegram OrchidCare berfungsi dengan baik!\nNilai TDS saat ini: {tds_str}.")
        return {"status": "success", "message": "Pesan test terkirim"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

# Setup Supabase
from supabase import create_client, Client
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase: Client = None
if SUPABASE_URL and SUPABASE_KEY:
    try:
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception as e:
        print(f"Error initializing Supabase: {e}")

# Setup Telegram Alert
last_tds_alert_time = 0.0

def send_telegram_alert(message: str):
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        return
    import urllib.request
    import urllib.parse
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    data = urllib.parse.urlencode({'chat_id': chat_id, 'text': message}).encode('utf-8')
    try:
        req = urllib.request.Request(url, data=data)
        with urllib.request.urlopen(req, timeout=5) as response:
            pass
    except Exception as e:
        print(f"Gagal mengirim Telegram alert: {e}")

def check_tds_alert(tds_value):
    global last_tds_alert_time
    try:
        if float(tds_value) <= 18:
            now = time.time()
            # Batasi notifikasi maksimal 1 kali setiap 2 jam (7200 detik)
            if now - last_tds_alert_time > 7200:
                send_telegram_alert(f"⚠️ PERINGATAN GREENHOUSE!\nNilai TDS saat ini {tds_value} ppm. Kemungkinan air nutrisi di toren SUDAH HABIS. Segera lakukan pengisian ulang!")
                last_tds_alert_time = now
    except:
        pass

import paho.mqtt.client as mqtt
import threading

# Global state for latest telemetry from ESP32 & PLC
latest_telemetry = {
    "last_update": 0,
    "air_temperature": None,
    "air_humidity": None,
    "lux": None,
    "tds": None,
    "solar": None,
    "rssi": None,
    "meja1": {"suhu": None, "kelembapan": None, "ph": None, "sensors": [{"id": i, "nama": f"SOIL {i}", "suhu": None, "moisture": None, "ph": None, "timestamp": 0, "online": False} for i in range(1, 5)]},
    "meja2": {"suhu": None, "kelembapan": None, "ph": None, "sensors": [{"id": i, "nama": f"SOIL {i}", "suhu": None, "moisture": None, "ph": None, "timestamp": 0, "online": False} for i in range(5, 9)]},
    "meja3": {"suhu": None, "kelembapan": None, "ph": None, "sensors": [{"id": i, "nama": f"SOIL {i}", "suhu": None, "moisture": None, "ph": None, "timestamp": 0, "online": False} for i in range(9, 13)]},
}

# Konfigurasi Validasi, TTL (5 menit), dan Alert Telegram Sensor Soil 1-12
SENSOR_TTL_SECONDS = 300
SENSOR_ALERT_COOLDOWN = 7200  # Anti-spam: ulangi alert maksimal tiap 2 jam
SENSOR_RECOVERY_COOLDOWN = 1800  # Anti-spam: jeda minimal 30 menit antar notifikasi pemulihan
CHANNEL_FAULT_STREAK_LIMIT = 3  # Minimal 3 paket error berturut-turut sebelum alert parameter rusak
CHANNEL_RECOVERY_STREAK_LIMIT = 5  # Minimal 5 paket valid berturut-turut sebelum dianggap pulih

SOIL_CHANNEL_BOUNDS = {
    "suhu": (10.0, 50.0, "Suhu", "C"),
    "moisture": (0.5, 100.0, "Moisture", "%"),
    "ph": (3.0, 9.5, "pH", ""),
}

soil_sensor_health = {
    i: {
        "ever_seen": False,
        "last_valid_ts": 0.0,
        "channels": {
            "suhu": {"val": None, "ts": 0.0, "bad_streak": 0, "good_streak": 0, "last_bad": None},
            "moisture": {"val": None, "ts": 0.0, "bad_streak": 0, "good_streak": 0, "last_bad": None},
            "ph": {"val": None, "ts": 0.0, "bad_streak": 0, "good_streak": 0, "last_bad": None},
        },
    }
    for i in range(1, 13)
}
first_meja_mqtt_ts = 0.0
active_sensor_alerts: set[str] = set()
sensor_alert_last_sent: dict[str, float] = {}
sensor_recovery_last_sent: dict[str, float] = {}
telemetry_version = 0

def is_valid_soil_channel(ch_name: str, val) -> bool:
    if val is None:
        return False
    try:
        fval = float(val)
    except (ValueError, TypeError):
        return False
    lo, hi, _, _ = SOIL_CHANNEL_BOUNDS[ch_name]
    return lo <= fval <= hi

def build_sensor_snapshot_with_ttl(s_num: int, now_s: float) -> dict:
    h = soil_sensor_health[s_num]
    ch = h["channels"]
    eff_s = ch["suhu"]["val"] if (ch["suhu"]["val"] is not None and (now_s - ch["suhu"]["ts"]) <= SENSOR_TTL_SECONDS) else None
    eff_m = ch["moisture"]["val"] if (ch["moisture"]["val"] is not None and (now_s - ch["moisture"]["ts"]) <= SENSOR_TTL_SECONDS) else None
    eff_p = ch["ph"]["val"] if (ch["ph"]["val"] is not None and (now_s - ch["ph"]["ts"]) <= SENSOR_TTL_SECONDS) else None
    is_online = (
        h["last_valid_ts"] > 0
        and (now_s - h["last_valid_ts"]) <= SENSOR_TTL_SECONDS
        and (eff_s is not None or eff_m is not None or eff_p is not None)
    )
    return {
        "id": s_num,
        "nama": f"SOIL {s_num}",
        "suhu": eff_s if is_online else None,
        "moisture": eff_m if is_online else None,
        "ph": eff_p if is_online else None,
        "timestamp": int(h["last_valid_ts"] * 1000) if h["last_valid_ts"] > 0 else 0,
        "online": is_online,
    }

latest_setpoints = {
    "sensor": {},
    "nutrisi": {},
    "durasi": {}
}

latest_actuators = {
    "exhaust_fan": 0,
    "penyiraman_air": 0,
    "penyiraman_pupuk": 0,
    "mist_ruangan": 0,
    "mode": "unknown"
}

# Buffer & Rekap per Menit
telemetry_minute_buffer = []
last_snapshot_time = 0.0  # Timestamp snapshot terakhir (untuk debouncing)

actuator_recap_minute = {
    "exhaust_fan": 0,
    "penyiraman_air": 0,
    "penyiraman_pupuk": 0,
    "mist_ruangan": 0,
    "manual_triggered": False
}

def _current_live_snapshot() -> dict:
    """Ambil snapshot hanya untuk key yang sudah benar-benar pernah diterima dari MQTT."""
    def _val(key: str, val):
        return val if key in mqtt_received_keys else None

    return {
        "air_temperature": _val("air_temperature", latest_telemetry.get("air_temperature")),
        "air_humidity": _val("air_humidity", latest_telemetry.get("air_humidity")),
        "lux": _val("lux", latest_telemetry.get("lux")),
        "tds": _val("tds", latest_telemetry.get("tds")),
        "m1_suhu": _val("m1_suhu", latest_telemetry.get("meja1", {}).get("suhu")),
        "m1_humid": _val("m1_humid", latest_telemetry.get("meja1", {}).get("kelembapan")),
        "m1_ph": _val("m1_ph", latest_telemetry.get("meja1", {}).get("ph")),
        "m2_suhu": _val("m2_suhu", latest_telemetry.get("meja2", {}).get("suhu")),
        "m2_humid": _val("m2_humid", latest_telemetry.get("meja2", {}).get("kelembapan")),
        "m2_ph": _val("m2_ph", latest_telemetry.get("meja2", {}).get("ph")),
        "m3_suhu": _val("m3_suhu", latest_telemetry.get("meja3", {}).get("suhu")),
        "m3_humid": _val("m3_humid", latest_telemetry.get("meja3", {}).get("kelembapan")),
        "m3_ph": _val("m3_ph", latest_telemetry.get("meja3", {}).get("ph"))
    }

def record_telemetry_snapshot():
    """Catat snapshot ke buffer dengan debouncing 5 detik.
    Satu burst MQTT (beberapa topik datang bersamaan) hanya menghasilkan 1 snapshot.
    """
    global last_snapshot_time
    now = time.time()
    if now - last_snapshot_time < 5.0:  # Debounce: abaikan jika <5 detik dari snapshot terakhir
        return
    last_snapshot_time = now
    telemetry_minute_buffer.append(_current_live_snapshot())

# Batas toleransi wajar dan batas fisik sensor greenhouse
SENSOR_VALID_RANGES = {
    "air_temperature": {"min": 10.0, "max": 60.0, "max_step": 6.0, "allow_zero": False},
    "air_humidity":    {"min": 5.0,  "max": 100.0, "max_step": 25.0, "allow_zero": False},
    "lux":             {"min": 0.0,  "max": 120000.0, "max_step": 30000.0, "allow_zero": True},
    "tds":             {"min": 0.0,  "max": 3000.0, "max_step": 200.0, "allow_zero": True},
    "m1_suhu":         {"min": 10.0, "max": 50.0, "max_step": 6.0, "allow_zero": False},
    "m1_humid":        {"min": 1.0,  "max": 100.0, "max_step": 25.0, "allow_zero": False},
    "m1_ph":           {"min": 3.0,  "max": 9.5,   "max_step": 2.0, "allow_zero": False},
    "m2_suhu":         {"min": 10.0, "max": 50.0, "max_step": 6.0, "allow_zero": False},
    "m2_humid":        {"min": 1.0,  "max": 100.0, "max_step": 25.0, "allow_zero": False},
    "m2_ph":           {"min": 3.0,  "max": 9.5,   "max_step": 2.0, "allow_zero": False},
    "m3_suhu":         {"min": 10.0, "max": 50.0, "max_step": 6.0, "allow_zero": False},
    "m3_humid":        {"min": 1.0,  "max": 100.0, "max_step": 25.0, "allow_zero": False},
    "m3_ph":           {"min": 3.0,  "max": 9.5,   "max_step": 2.0, "allow_zero": False}
}

# Menyimpan nilai sensor menit sebelumnya yang terverifikasi normal sebagai fallback
last_valid_telemetry = {}
mqtt_received_keys: set[str] = set()
consecutive_spike_rejections: dict[str, int] = {}

def is_valid_sensor_value(key: str, val) -> bool:
    """Memvalidasi apakah suatu nilai sensor berada dalam rentang fisik yang realistis."""
    if val is None:
        return False
    try:
        fval = float(val)
    except (ValueError, TypeError):
        return False

    spec = SENSOR_VALID_RANGES.get(key)
    if not spec:
        return True

    # Jika nilai 0 tapi sensor ini tidak memperbolehkan 0 (misal pH, Suhu, Humid) -> anomali / error pembacaan
    if fval == 0 and not spec.get("allow_zero", False):
        return False

    # Cek batas absolut min & max
    if fval < spec["min"] or fval > spec["max"]:
        return False

    return True

def process_minute_telemetry():
    global telemetry_minute_buffer, last_valid_telemetry, consecutive_spike_rejections
    
    keys = [
        "air_temperature", "air_humidity", "lux", "tds",
        "m1_suhu", "m1_humid", "m1_ph",
        "m2_suhu", "m2_humid", "m2_ph",
        "m3_suhu", "m3_humid", "m3_ph"
    ]

    # Ambil sumber data: jika buffer ada gunakan buffer, jika kosong ambil snapshot live saat ini
    raw_source = telemetry_minute_buffer if telemetry_minute_buffer else [_current_live_snapshot()]

    aggregated = {}

    for k in keys:
        spec = SENSOR_VALID_RANGES.get(k, {})
        max_step = spec.get("max_step")
        prev_valid = last_valid_telemetry.get(k)

        # 1. Filter awal: buang nilai None, out-of-range, atau 0 error
        valid_candidates = []
        for item in raw_source:
            v = item.get(k)
            if is_valid_sensor_value(k, v):
                valid_candidates.append(float(v))

        # 2. Filter lonjakan drastis (Spike Filter) relatif terhadap nilai normal menit sebelumnya
        filtered_vals = []
        for v in valid_candidates:
            if prev_valid is not None and max_step is not None:
                # Jika lonjakan melampaui batas wajar per 1 menit (misal suhu naik >6C atau pH naik >2) -> anggap spike
                if abs(v - prev_valid) > max_step:
                    print(f"[SPIKE FILTER] Abort spike pada '{k}': {v} (baseline menit sebelumnya: {prev_valid}, max_step: {max_step})")
                    continue
            filtered_vals.append(v)

        # 3. Hitung agregat rata-rata jika ada nilai normal (dengan anti-deadlock bila konsisten >= 2 menit)
        candidate_avg = None
        if filtered_vals:
            consecutive_spike_rejections[k] = 0
            candidate_avg = sum(filtered_vals) / len(filtered_vals)
        elif valid_candidates and prev_valid is None:
            consecutive_spike_rejections[k] = 0
            candidate_avg = sum(valid_candidates) / len(valid_candidates)
        elif valid_candidates and prev_valid is not None:
            streak = consecutive_spike_rejections.get(k, 0) + 1
            consecutive_spike_rejections[k] = streak
            if streak >= 2:
                candidate_avg = sum(valid_candidates) / len(valid_candidates)
                consecutive_spike_rejections[k] = 0
                print(f"[SPIKE RECOVERY] Baseline '{k}' diperbarui ke {candidate_avg:.1f} setelah konsisten {streak} menit")

        # 4. Fallback ke data 1 menit sebelumnya jika data saat ini 0, error, atau spike sesaat
        if candidate_avg is not None:
            if k in ["lux", "tds"]:
                final_val = round(candidate_avg, 0)
            else:
                final_val = round(candidate_avg, 1)
            last_valid_telemetry[k] = final_val
            aggregated[k] = final_val
        else:
            if prev_valid is not None:
                print(f"[SENSOR FALLBACK] Data '{k}' 0/error/spike. Menggunakan data 1 menit sebelumnya: {prev_valid}")
                aggregated[k] = prev_valid
            elif k == "lux":
                import datetime as dt
                wib_hour = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=7)).hour
                if wib_hour >= 18 or wib_hour < 6:
                    last_valid_telemetry["lux"] = 0
                    aggregated[k] = 0
                else:
                    aggregated[k] = None
            else:
                aggregated[k] = None

    telemetry_minute_buffer.clear()
    return aggregated

def process_minute_actuators():
    global actuator_recap_minute
    recap = {
        "exhaust_fan": 1 if (actuator_recap_minute.get("exhaust_fan", 0) == 1 or latest_actuators.get("exhaust_fan", 0) == 1) else 0,
        "penyiraman_air": 1 if (actuator_recap_minute.get("penyiraman_air", 0) == 1 or latest_actuators.get("penyiraman_air", 0) == 1) else 0,
        "penyiraman_pupuk": 1 if (actuator_recap_minute.get("penyiraman_pupuk", 0) == 1 or latest_actuators.get("penyiraman_pupuk", 0) == 1) else 0,
        "mist_ruangan": 1 if (actuator_recap_minute.get("mist_ruangan", 0) == 1 or latest_actuators.get("mist_ruangan", 0) == 1) else 0,
        "mode": "manual" if (actuator_recap_minute.get("manual_triggered") or latest_actuators.get("mode") == "manual") else "auto"
    }
    # Reset recap status ke status terkini untuk menit berikutnya
    actuator_recap_minute = {
        "exhaust_fan": latest_actuators.get("exhaust_fan", 0),
        "penyiraman_air": latest_actuators.get("penyiraman_air", 0),
        "penyiraman_pupuk": latest_actuators.get("penyiraman_pupuk", 0),
        "mist_ruangan": latest_actuators.get("mist_ruangan", 0),
        "manual_triggered": False
    }
    return recap


def on_mqtt_connect(client, userdata, flags, reason_code, properties=None):
    if reason_code == 0:
        print("Connected to HiveMQ Cloud!")
        # ----------------------------------------------------------------------------------
        # UBAH NAMA TOPIK DI SINI: Sesuaikan dengan topik MQTT yang dipublish oleh PLC Anda
        # ----------------------------------------------------------------------------------
        client.subscribe(TOPIC_TELEMETRY)
        client.subscribe(TOPIC_SOIL)
        client.subscribe(TOPIC_MEJA1)
        client.subscribe(TOPIC_MEJA2)
        client.subscribe(TOPIC_MEJA3)
        client.subscribe(TOPIC_TDS)
        client.subscribe(TOPIC_PYRA)
        client.subscribe(TOPIC_THPR)
        
        # Subscribe ke status setpoint dari PLC
        client.subscribe(TOPIC_SP_SENSOR_PUB)
        client.subscribe(TOPIC_SP_SENSOR_REC)
        client.subscribe(TOPIC_SP_NUTRISI_PUB)
        client.subscribe(TOPIC_SP_NUTRISI_REC)
        client.subscribe(TOPIC_SP_DURASI_PUB)
        client.subscribe(TOPIC_SP_DURASI_REC)
        
        # Subscribe ke status aktuator
        client.subscribe(TOPIC_STATUS_MODE)
        client.subscribe(TOPIC_STATUS_SPRAY)
        client.subscribe(TOPIC_STATUS_MURNI)
        client.subscribe(TOPIC_STATUS_NUTRISI)
        client.subscribe(TOPIC_STATUS_EXHAUST)
        
        client.subscribe(TOPIC_RECEIPT_MODE)
        client.subscribe(TOPIC_RECEIPT_SPRAY)
        client.subscribe(TOPIC_RECEIPT_MURNI)
        client.subscribe(TOPIC_RECEIPT_NUTRISI)
        client.subscribe(TOPIC_RECEIPT_EXHAUST)
    else:
        print(f"Failed to connect to MQTT broker. Return code: {reason_code}")

def on_mqtt_message(client, userdata, msg):
    global latest_telemetry
    global latest_setpoints
    global latest_actuators
    global telemetry_version
    try:
        topic = msg.topic
        payload = json.loads(msg.payload.decode())
        print(f"MQTT Message received on {topic}: {payload}")
        latest_telemetry["last_update"] = time.time()
        telemetry_version += 1
        
        if topic == TOPIC_TELEMETRY:
            if "suhu" in payload:
                latest_telemetry["air_temperature"] = float(payload["suhu"])
                mqtt_received_keys.add("air_temperature")
            if "kelembapan" in payload:
                latest_telemetry["air_humidity"] = float(payload["kelembapan"])
                mqtt_received_keys.add("air_humidity")
            if "lux" in payload:
                latest_telemetry["lux"] = max(0.0, float(payload["lux"]))
                mqtt_received_keys.add("lux")
            elif "solar" in payload:
                latest_telemetry["lux"] = max(0.0, float(payload["solar"]))
                mqtt_received_keys.add("lux")
            if "tds" in payload:
                latest_telemetry["tds"] = round(float(payload["tds"]) / 10.0, 1)
                mqtt_received_keys.add("tds")
                check_tds_alert(latest_telemetry["tds"])
            if "rssi" in payload: latest_telemetry["rssi"] = int(payload["rssi"])
            record_telemetry_snapshot()
            
        elif topic == TOPIC_TDS:
            if "TDS" in payload:
                latest_telemetry["tds"] = round(float(payload["TDS"]) / 10.0, 1)
                mqtt_received_keys.add("tds")
                check_tds_alert(latest_telemetry["tds"])
            record_telemetry_snapshot()
            
        elif topic == TOPIC_PYRA:
            if "Pyrano" in payload:
                latest_telemetry["lux"] = max(0.0, float(payload["Pyrano"]))
                mqtt_received_keys.add("lux")
            record_telemetry_snapshot()
            
        elif topic == TOPIC_THPR:
            if "thp_suhu" in payload:
                latest_telemetry["air_temperature"] = round(float(payload["thp_suhu"]) / 10.0, 1)
                mqtt_received_keys.add("air_temperature")
            if "thp_hum" in payload:
                latest_telemetry["air_humidity"] = round(float(payload["thp_hum"]) / 10.0, 1)
                mqtt_received_keys.add("air_humidity")
            record_telemetry_snapshot()
            
        elif topic == TOPIC_SOIL:
            # Parsing Data Meja 1
            if "m1_suhu" in payload:
                v = round(float(payload["m1_suhu"]) / 10.0, 1)
                if is_valid_sensor_value("m1_suhu", v):
                    latest_telemetry["meja1"]["suhu"] = v
                    mqtt_received_keys.add("m1_suhu")
            if "m1_kelembapan" in payload:
                v = round(float(payload["m1_kelembapan"]) / 10.0, 1)
                if is_valid_sensor_value("m1_humid", v):
                    latest_telemetry["meja1"]["kelembapan"] = v
                    mqtt_received_keys.add("m1_humid")
            if "m1_pH" in payload:
                v = round(float(payload["m1_pH"]) / 10.0, 1)
                if is_valid_sensor_value("m1_ph", v):
                    latest_telemetry["meja1"]["ph"] = v
                    mqtt_received_keys.add("m1_ph")
            
            # Parsing Data Meja 2
            if "m2_Suhu" in payload:
                v = round(float(payload["m2_Suhu"]) / 10.0, 1)
                if is_valid_sensor_value("m2_suhu", v):
                    latest_telemetry["meja2"]["suhu"] = v
                    mqtt_received_keys.add("m2_suhu")
            if "m2_Moist" in payload:
                v = round(float(payload["m2_Moist"]) / 10.0, 1)
                if is_valid_sensor_value("m2_humid", v):
                    latest_telemetry["meja2"]["kelembapan"] = v
                    mqtt_received_keys.add("m2_humid")
            if "m2_pH" in payload:
                v = round(float(payload["m2_pH"]) / 10.0, 1)
                if is_valid_sensor_value("m2_ph", v):
                    latest_telemetry["meja2"]["ph"] = v
                    mqtt_received_keys.add("m2_ph")
            
            # Parsing Data Meja 3
            if "m3_Suhu" in payload:
                v = round(float(payload["m3_Suhu"]) / 10.0, 1)
                if is_valid_sensor_value("m3_suhu", v):
                    latest_telemetry["meja3"]["suhu"] = v
                    mqtt_received_keys.add("m3_suhu")
            if "m3_Moist" in payload:
                v = round(float(payload["m3_Moist"]) / 10.0, 1)
                if is_valid_sensor_value("m3_humid", v):
                    latest_telemetry["meja3"]["kelembapan"] = v
                    mqtt_received_keys.add("m3_humid")
            if "m3_pH" in payload:
                v = round(float(payload["m3_pH"]) / 10.0, 1)
                if is_valid_sensor_value("m3_ph", v):
                    latest_telemetry["meja3"]["ph"] = v
                    mqtt_received_keys.add("m3_ph")
            record_telemetry_snapshot()
            
        elif topic in [TOPIC_MEJA1, TOPIC_MEJA2, TOPIC_MEJA3]:
            global first_meja_mqtt_ts
            now_s = time.time()
            if first_meja_mqtt_ts == 0.0:
                first_meja_mqtt_ts = now_s
            if topic == TOPIC_MEJA1:
                meja_key, start_idx = "meja1", 1
            elif topic == TOPIC_MEJA2:
                meja_key, start_idx = "meja2", 5
            else:
                meja_key, start_idx = "meja3", 9

            sensors_list = []
            for idx in range(4):
                s_num = start_idx + idx
                raw_suhu = payload.get(f"Suhu{s_num}")
                raw_moist = payload.get(f"Kelembapan{s_num}")
                raw_ph = payload.get(f"pH{s_num}")
                h = soil_sensor_health[s_num]

                if raw_suhu is not None or raw_moist is not None or raw_ph is not None:
                    parsed_map = {
                        "suhu": round(float(raw_suhu) / 10.0, 1) if raw_suhu is not None else None,
                        "moisture": round(float(raw_moist) / 10.0, 1) if raw_moist is not None else None,
                        "ph": round(float(raw_ph) / 10.0, 2) if raw_ph is not None else None,
                    }
                    any_ch_valid = False
                    for ch_key, val in parsed_map.items():
                        ch_state = h["channels"][ch_key]
                        if is_valid_soil_channel(ch_key, val):
                            ch_state["val"] = val
                            ch_state["ts"] = now_s
                            ch_state["bad_streak"] = 0
                            ch_state["good_streak"] = ch_state.get("good_streak", 0) + 1
                            ch_state["last_bad"] = None
                            any_ch_valid = True
                        else:
                            ch_state["bad_streak"] += 1
                            ch_state["good_streak"] = 0
                            ch_state["last_bad"] = val
                    if any_ch_valid:
                        h["ever_seen"] = True
                        h["last_valid_ts"] = now_s

                sensors_list.append(build_sensor_snapshot_with_ttl(s_num, now_s))
            latest_telemetry[meja_key]["sensors"] = sensors_list

        elif topic in [TOPIC_SP_SENSOR_PUB, TOPIC_SP_SENSOR_REC]:
            latest_setpoints["sensor"] = payload
            
        elif topic in [TOPIC_SP_NUTRISI_PUB, TOPIC_SP_NUTRISI_REC]:
            latest_setpoints["nutrisi"] = payload
            
        elif topic in [TOPIC_SP_DURASI_PUB, TOPIC_SP_DURASI_REC]:
            latest_setpoints["durasi"] = payload
            
        elif topic in [TOPIC_STATUS_MODE, TOPIC_RECEIPT_MODE]:
            val = payload.get("Mode", payload.get("mode", False))
            if isinstance(val, str):
                val = val.strip().lower() in ["true", "1", "on"]
            mode_val = "manual" if val else "auto"
            latest_actuators["mode"] = mode_val
            if mode_val == "manual":
                actuator_recap_minute["manual_triggered"] = True
            
        elif topic in [TOPIC_STATUS_SPRAY, TOPIC_RECEIPT_SPRAY]:
            val_raw = payload.get("Spray", False)
            if isinstance(val_raw, str):
                val = 1 if val_raw.strip().lower() in ["true", "1", "on"] else 0
            else:
                val = 1 if val_raw else 0
            latest_actuators["mist_ruangan"] = val
            if val == 1:
                actuator_recap_minute["mist_ruangan"] = 1
            
        elif topic in [TOPIC_STATUS_MURNI, TOPIC_RECEIPT_MURNI]:
            val_raw = payload.get("Murni", False)
            if isinstance(val_raw, str):
                val = 1 if val_raw.strip().lower() in ["true", "1", "on"] else 0
            else:
                val = 1 if val_raw else 0
            latest_actuators["penyiraman_air"] = val
            if val == 1:
                actuator_recap_minute["penyiraman_air"] = 1
            
        elif topic in [TOPIC_STATUS_NUTRISI, TOPIC_RECEIPT_NUTRISI]:
            val_raw = payload.get("Nutrisi", False)
            if isinstance(val_raw, str):
                val = 1 if val_raw.strip().lower() in ["true", "1", "on"] else 0
            else:
                val = 1 if val_raw else 0
            latest_actuators["penyiraman_pupuk"] = val
            if val == 1:
                actuator_recap_minute["penyiraman_pupuk"] = 1
            
        elif topic in [TOPIC_STATUS_EXHAUST, TOPIC_RECEIPT_EXHAUST]:
            val_raw = payload.get("Fan", False)
            if isinstance(val_raw, str):
                val = 1 if val_raw.strip().lower() in ["true", "1", "on"] else 0
            else:
                val = 1 if val_raw else 0
            latest_actuators["exhaust_fan"] = val
            if val == 1:
                actuator_recap_minute["exhaust_fan"] = 1
            
    except Exception as e:
        print(f"Error parsing MQTT message: {e}")

mqtt_client_instance = None

def start_mqtt_client():
    global mqtt_client_instance
    mqtt_host = os.getenv("MQTT_HOST")
    mqtt_port = int(os.getenv("MQTT_PORT", 8883))
    mqtt_user = os.getenv("MQTT_USERNAME")
    mqtt_pass = os.getenv("MQTT_PASSWORD")

    if not mqtt_host:
        print("MQTT_HOST not configured in .env")
        return

    # Use paho-mqtt v2 callback style compatible
    import uuid
    client_id = f"fastapi_backend_{uuid.uuid4().hex[:8]}"
    client = mqtt.Client(client_id=client_id, callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    
    # Gunakan enkripsi TLS (SSL) hanya jika port menggunakan 8883
    if mqtt_port == 8883:
        client.tls_set() 
        
    # Gunakan username/password hanya jika didefinisikan di .env
    if mqtt_user and mqtt_pass:
        client.username_pw_set(mqtt_user, mqtt_pass)
        
    client.on_connect = on_mqtt_connect
    client.on_message = on_mqtt_message
    
    try:
        client.connect(mqtt_host, mqtt_port, 60)
        client.loop_start()
        mqtt_client_instance = client
    except Exception as e:
        print(f"Error connecting to MQTT: {e}")

async def log_telemetry_to_supabase():
    """
    Scheduler log 1-menit berbasis WALL CLOCK (bukan elapsed time).
    Setiap iterasi menghitung ulang sisa waktu ke batas menit berikutnya
    langsung dari jam sistem. Ini menghilangkan drift permanen.
    """
    import datetime as dt

    # Tentukan target menit pertama (awal menit berikutnya)
    now_utc = dt.datetime.now(dt.timezone.utc)
    target_minute_utc = (now_utc + dt.timedelta(minutes=1)).replace(second=0, microsecond=0)

    while True:
        now_utc = dt.datetime.now(dt.timezone.utc)
        secs_to_sleep = (target_minute_utc - now_utc).total_seconds()
        
        if secs_to_sleep > 0:
            print(f"[LOG SCHEDULER] Menunggu {secs_to_sleep:.1f}s hingga {target_minute_utc.strftime('%H:%M:00Z')}...")
            await asyncio.sleep(secs_to_sleep)

        # Target ISO persis menggunakan jadwal, sehingga tidak peduli bangun sepersekian detik lebih awal/lambat
        target_iso = target_minute_utc.strftime("%Y-%m-%dT%H:%M:00Z")

        # Majukan jadwal ke menit berikutnya (TEPAT 60 detik)
        target_minute_utc += dt.timedelta(minutes=1)

        # --- Eksekusi log ---
        try:
            last_upd = latest_telemetry.get("last_update", 0)
            mqtt_active = last_upd > 0 and (time.time() - last_upd) < 300

            if supabase and mqtt_active:
                telemetry_data = process_minute_telemetry()
                actuator_data = process_minute_actuators()

                telemetry_data["created_at"] = target_iso
                actuator_data["created_at"] = target_iso

                def _insert_minute_logs():
                    check_exist = supabase.table("sensor_logs").select("id").eq("created_at", target_iso).limit(1).execute()
                    if check_exist.data:
                        return False
                    supabase.table("sensor_logs").insert(telemetry_data).execute()
                    supabase.table("actuator_logs").insert(actuator_data).execute()
                    return True

                inserted = await asyncio.to_thread(_insert_minute_logs)
                if not inserted:
                    print(f"[LOG SCHEDULER] Skip duplikasi: {target_iso}")
                else:
                    _logs_cache.clear()
                    print(f"[LOG SCHEDULER] OK - {target_iso}")
            else:
                secs_since = int(time.time() - last_upd) if last_upd > 0 else -1
                print(f"[LOG SCHEDULER] Skip: MQTT tidak aktif ({secs_since}s lalu)")

        except Exception as e:
            print(f"[LOG SCHEDULER] ERROR: {e}")

background_tasks_set = set()

async def render_keep_alive():
    url = os.getenv("RENDER_EXTERNAL_URL")
    if not url:
        return
    ping_url = f"{url.rstrip('/')}/health"
    import urllib.request
    while True:
        await asyncio.sleep(600)  # Ping tiap 10 menit
        try:
            req = urllib.request.Request(ping_url, headers={"User-Agent": "RenderKeepAlive/1.0"})
            with urllib.request.urlopen(req, timeout=15) as response:
                pass
            print(f"[KEEP-ALIVE] Ping sent to {ping_url}")
        except Exception as e:
            print(f"[KEEP-ALIVE] Ping error: {e}")

def _wib_now_str() -> str:
    import datetime as dt
    now_wib = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=7)
    return now_wib.strftime("%d-%m-%Y %H:%M:%S WIB")

def _can_send_alert(key: str, now_s: float) -> bool:
    last_sent = sensor_alert_last_sent.get(key)
    return last_sent is None or (now_s - last_sent) >= SENSOR_ALERT_COOLDOWN

def _can_send_recovery(key: str, now_s: float) -> bool:
    last_rec = sensor_recovery_last_sent.get(key)
    return last_rec is None or (now_s - last_rec) >= SENSOR_RECOVERY_COOLDOWN

def _evaluate_sensor_health_alerts(now_s: float) -> tuple[list[str], list[str]]:
    new_alerts: list[str] = []
    recoveries: list[str] = []

    last_upd = latest_telemetry.get("last_update", 0)
    # 1. Cek status PLC / Gateway MQTT utama
    if last_upd > 0 and (now_s - last_upd) > SENSOR_TTL_SECONDS:
        if _can_send_alert("plc_offline", now_s):
            mins = int((now_s - last_upd) // 60)
            new_alerts.append(f"- Gateway PLC / MQTT: Tidak mengirim data selama {mins} menit")
            active_sensor_alerts.add("plc_offline")
            sensor_alert_last_sent["plc_offline"] = now_s
        return new_alerts, recoveries
    else:
        if "plc_offline" in active_sensor_alerts and last_upd > 0 and (now_s - last_upd) <= 60:
            active_sensor_alerts.discard("plc_offline")
            if _can_send_recovery("plc_offline", now_s):
                recoveries.append("- Gateway PLC / MQTT kembali terhubung")
                sensor_recovery_last_sent["plc_offline"] = now_s

    # Jika topik meja belum pernah masuk sama sekali, tunda pengecekan per-probe
    if first_meja_mqtt_ts == 0.0:
        return new_alerts, recoveries

    # 2. Cek masing-masing sensor SOIL 1..12
    for s_num in range(1, 13):
        meja_num = (s_num - 1) // 4 + 1
        h = soil_sensor_health[s_num]
        ch = h["channels"]
        dead_key = f"soil_{s_num}_dead"
        err_key = f"soil_{s_num}_err"

        ttl_expired = h["ever_seen"] and ((now_s - h["last_valid_ts"]) > SENSOR_TTL_SECONDS)
        all_channels_faulty = (
            not h["ever_seen"]
            and all(ch[k]["bad_streak"] >= CHANNEL_FAULT_STREAK_LIMIT for k in ("suhu", "moisture", "ph"))
        )
        never_seen_timeout = (
            not h["ever_seen"]
            and ((now_s - first_meja_mqtt_ts) > SENSOR_TTL_SECONDS)
        )

        if ttl_expired or all_channels_faulty or never_seen_timeout:
            if _can_send_alert(dead_key, now_s):
                if ttl_expired:
                    mins = int((now_s - h["last_valid_ts"]) // 60)
                    reason = f"Sensor mati / tidak ada data valid selama {mins} menit"
                elif all_channels_faulty:
                    reason = "Sensor mati / seluruh parameter membaca 0 atau error"
                else:
                    reason = "Sensor tidak mengirim data > 5 menit"
                new_alerts.append(f"- Meja {meja_num} / SOIL {s_num}: {reason}")
                active_sensor_alerts.add(dead_key)
                sensor_alert_last_sent[dead_key] = now_s
            continue

        # Pemulihan dari kondisi mati total (butuh minimal CHANNEL_RECOVERY_STREAK_LIMIT paket valid beruntun)
        any_ch_recovered = any(ch[k].get("good_streak", 0) >= CHANNEL_RECOVERY_STREAK_LIMIT for k in ("suhu", "moisture", "ph"))
        if dead_key in active_sensor_alerts and h["ever_seen"] and (now_s - h["last_valid_ts"]) <= 60 and any_ch_recovered:
            active_sensor_alerts.discard(dead_key)
            if _can_send_recovery(dead_key, now_s):
                recoveries.append(f"- Meja {meja_num} / SOIL {s_num} kembali aktif")
                sensor_recovery_last_sent[dead_key] = now_s

        # Cek kerusakan sebagian parameter (misal Suhu=0 atau Moisture negatif 3x berturut-turut)
        faulty_parts = []
        for ch_key in ("suhu", "moisture", "ph"):
            if ch[ch_key]["bad_streak"] >= CHANNEL_FAULT_STREAK_LIMIT:
                _, _, label, unit = SOIL_CHANNEL_BOUNDS[ch_key]
                bad_v = ch[ch_key]["last_bad"]
                bad_str = f"{bad_v}{unit}" if bad_v is not None else "null"
                faulty_parts.append(f"{label} ({bad_str})")

        if faulty_parts:
            if _can_send_alert(err_key, now_s):
                new_alerts.append(f"- Meja {meja_num} / SOIL {s_num}: Pembacaan tidak valid pada {', '.join(faulty_parts)}")
                active_sensor_alerts.add(err_key)
                sensor_alert_last_sent[err_key] = now_s
        else:
            all_ch_recovered = all(
                ch[k]["bad_streak"] == 0 and ch[k].get("good_streak", 0) >= CHANNEL_RECOVERY_STREAK_LIMIT
                for k in ("suhu", "moisture", "ph")
            )
            if err_key in active_sensor_alerts and all_ch_recovered:
                active_sensor_alerts.discard(err_key)
                if _can_send_recovery(err_key, now_s):
                    recoveries.append(f"- Meja {meja_num} / SOIL {s_num} (parameter kembali normal)")
                    sensor_recovery_last_sent[err_key] = now_s

    return new_alerts, recoveries

async def monitor_sensor_health_loop():
    while True:
        await asyncio.sleep(30)
        try:
            if not os.getenv("TELEGRAM_BOT_TOKEN") or not os.getenv("TELEGRAM_CHAT_ID"):
                continue
            now_s = time.time()
            alerts, recoveries = _evaluate_sensor_health_alerts(now_s)
            if alerts:
                msg = (
                    f"[!] PERINGATAN SENSOR GREENHOUSE\n"
                    f"Waktu: {_wib_now_str()}\n\n"
                    f"Terdeteksi gangguan sensor:\n"
                    + "\n".join(alerts)
                    + "\n\nSegera periksa koneksi kabel probe RS485 atau catu daya sensor terkait."
                )
                await asyncio.to_thread(send_telegram_alert, msg)
            if recoveries:
                rec_msg = (
                    f"[OK] PEMULIHAN SENSOR GREENHOUSE\n"
                    f"Waktu: {_wib_now_str()}\n\n"
                    f"Sensor kembali normal:\n"
                    + "\n".join(recoveries)
                )
                await asyncio.to_thread(send_telegram_alert, rec_msg)
        except Exception as e:
            print(f"[SENSOR MONITOR] Error: {e}")

@app.on_event("startup")
async def startup_event():
    start_mqtt_client()
    task = asyncio.create_task(log_telemetry_to_supabase())
    background_tasks_set.add(task)
    task.add_done_callback(background_tasks_set.discard)

    monitor_task = asyncio.create_task(monitor_sensor_health_loop())
    background_tasks_set.add(monitor_task)
    monitor_task.add_done_callback(background_tasks_set.discard)
    
    keepalive_task = asyncio.create_task(render_keep_alive())
    background_tasks_set.add(keepalive_task)
    keepalive_task.add_done_callback(background_tasks_set.discard)

async def auto_off_actuator(payload_data: dict, device: str, delay: int = 3):
    await asyncio.sleep(delay)
    if mqtt_client_instance:
        try:
            if device == "mist_ruangan":
                topic = TOPIC_CONTROL_SPRAY
                payload = {"Spray": False}
                latest_actuators["mist_ruangan"] = 0
            elif device == "penyiraman_air":
                topic = TOPIC_CONTROL_MURNI
                payload = {"Murni": False}
                latest_actuators["penyiraman_air"] = 0
            elif device == "penyiraman_pupuk":
                topic = TOPIC_CONTROL_NUTRISI
                payload = {"Nutrisi": False}
                latest_actuators["penyiraman_pupuk"] = 0
            else:
                return
                
            mqtt_client_instance.publish(topic, json.dumps(payload))
            print(f"Auto-OFF sent for {device} after {delay}s")
        except Exception as e:
            print(f"Error publishing auto-OFF for {device}: {e}")

# Middleware CORS agar frontend bisa mengakses API secara eksternal jika dideploy terpisah
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files (gambar background, dll) dari direktori project
app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")), name="static")

# Route untuk menampilkan halaman utama (Frontend)
@app.get("/", response_class=HTMLResponse)
async def read_index():
    index_path = os.path.join(os.path.dirname(__file__), "public", "index.html")
    if not os.path.exists(index_path):
        return "<h3>File index.html tidak ditemukan.</h3>"
    with open(index_path, "r", encoding="utf-8") as f:
        return f.read()

# Endpoint untuk mendiagnosis gambar anggrek
@app.post("/diagnose")
async def diagnose_orchid(file: UploadFile = File(...)):
    # 1. Validasi tipe file
    if file.content_type not in ["image/jpeg", "image/png", "image/webp"]:
        raise HTTPException(status_code=400, detail="Format gambar harus JPEG, PNG, atau WebP")
    
    # 2. Pastikan API key sudah diatur
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(
            status_code=500, 
            detail="API Key Gemini belum dikonfigurasi. Silakan buat file .env dan isi GEMINI_API_KEY."
        )

    try:
        # 3. Baca data gambar ke PIL Image
        image_data = await file.read()
        image = Image.open(io.BytesIO(image_data))
        
        # 4. Inisialisasi model Gemini 3.5 Flash Lite (tersedia & berjalan di API key ini)
        model = genai.GenerativeModel('gemini-3.5-flash-lite')
        
        prompt = (
            "Anda adalah pakar botani spesialis tanaman anggrek. Analisis foto anggrek ini.\n"
            "Tentukan apakah tanaman tersebut sehat atau sakit.\n"
            "Jika terdeteksi penyakit/hama:\n"
            "- Sebutkan nama penyakit/masalahnya\n"
            "- Sebutkan gejala visual yang Anda lihat di foto\n"
            "- Berikan penjelasan penyebabnya secara singkat\n"
            "- Berikan langkah penanganan/solusi praktis dan obat yang direkomendasikan.\n\n"
            "Gunakan bahasa Indonesia yang jelas, sopan, dan terstruktur dengan baik (gunakan bullet points)."
        )
        
        # Kirim ke model
        response = model.generate_content([prompt, image])
        
        return {
            "status": "success",
            "diagnosis": response.text
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Terjadi kesalahan saat memproses gambar: {str(e)}")

import datetime

class SetpointSensor(BaseModel):
    Suhu_Siang: float
    Suhu_Malam: float
    Hum_Low: float
    TDS_Sp: float
    Soil_Temp: float
    Soil_moist: float

class SetpointNutrisi(BaseModel):
    Senin: bool
    Selasa: bool
    Rabu: bool
    Kamis: bool
    Jumat: bool
    Sabtu: bool
    Minggu: bool
    Jam: int

class SetpointDurasi(BaseModel):
    mist_on: int
    mist_off: int
    murni_on: int
    murni_off: int
    nutrisi_on: int
    nutrisi_off: int

# Model Input untuk Data Sensor Greenhouse yang Lengkap
class SoilSensor(BaseModel):
    suhu: float
    kelembapan: float
    ph: float

class ActuatorActions(BaseModel):
    exhaust_fan: int
    penyiraman_air: int
    penyiraman_pupuk: int
    mist_ruangan: int

class GreenhouseMetrics(BaseModel):
    air_temperature: float
    air_humidity: float
    lux: float             # Lux Light Level
    tds: float             # Total Dissolved Solids (ppm)
    meja1: SoilSensor
    meja2: SoilSensor
    meja3: SoilSensor
    mode: str = "auto"     # "auto" atau "manual"
    manual_actions: Optional[ActuatorActions] = None

# Model untuk Obrolan Chat Dokter Anggrek
class ChatMessage(BaseModel):
    role: str              # "user" atau "model"
    content: str

class ChatRequest(BaseModel):
    session_id: Optional[str] = None
    message: str
    image: Optional[str] = None
    history: list[ChatMessage] = []

# Penyimpanan Data Logger di memori (kosong secara default, tanpa data fiktif)
sensor_logs = []

# Endpoint untuk menganalisis data sensor klimatologi lengkap greenhouse
@app.post("/analyze-metrics")
async def analyze_greenhouse_metrics(metrics: GreenhouseMetrics):
    # Pastikan API key sudah diatur
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(
            status_code=500, 
            detail="API Key Gemini belum dikonfigurasi. Silakan buat file .env dan isi GEMINI_API_KEY."
        )

    try:
        model = genai.GenerativeModel('gemini-3.5-flash-lite')
        
        prompt = (
            f"Anda adalah sistem analisis klimatologi & nutrisi otomatis untuk greenhouse budidaya tanaman anggrek.\n"
            f"Berikut adalah data sensor saat ini:\n"
            f"- Suhu Udara: {metrics.air_temperature}°C\n"
            f"- Kelembapan Udara: {metrics.air_humidity}%\n"
            f"- Intensitas Cahaya (Lux): {metrics.lux} Lux\n"
            f"- TDS Air Penyiraman: {metrics.tds} ppm\n"
            f"- Meja 1 (Tanah): Suhu {metrics.meja1.suhu}°C, Moisture {metrics.meja1.kelembapan}%, pH {metrics.meja1.ph}\n"
            f"- Meja 2 (Tanah): Suhu {metrics.meja2.suhu}°C, Moisture {metrics.meja2.kelembapan}%, pH {metrics.meja2.ph}\n"
            f"- Meja 3 (Tanah): Suhu {metrics.meja3.suhu}°C, Moisture {metrics.meja3.kelembapan}%, pH {metrics.meja3.ph}\n\n"
            f"Aturan Kondisi Optimal Anggrek:\n"
            f"1. Iklim Udara: Suhu udara optimal ~25°C. Jika suhu > 27°C, nyalakan Kipas Exhaust (1).\n"
            f"2. Kelembapan Tanah (Moisture): Optimal 60% - 80%.\n"
            f"3. pH Tanah: Optimal 5.5 - 6.5.\n"
            f"4. Kualitas Air (TDS): Optimal 150-300 ppm. Jika >400 ppm (terlalu pekat); jika <100 ppm (kurang nutrisi).\n"
            f"5. Cahaya (Lux): Optimal 2000-5000 Lux.\n"
            f"6. Sistem Otomasi Aktuator:\n"
            f"   - exhaust_fan (Kipas Sirkulasi Udara): 1 jika suhu > 27°C, selain itu 0.\n"
            f"   - penyiraman_air (Pompa Siram Air): 1 jika Moisture tanah < 60%, selain itu 0.\n"
            f"   - penyiraman_pupuk (Pompa Nutrisi): 1 jika TDS Air < 100 ppm, selain itu 0.\n"
            f"   - mist_ruangan (Pelembap Ruangan): 1 jika Kelembapan Udara < 70% ATAU Suhu Udara > 29°C, selain itu 0.\n\n"
            f"Tugas Anda:\n"
            f"1. Analisis kondisi suhu & kelembapan udara secara singkat.\n"
            f"2. Analisis kondisi tanah (suhu, moisture, pH) pada ketiga meja secara singkat.\n"
            f"3. Analisis nilai TDS dan ketersediaan air (Water Level).\n"
            f"4. Analisis intensitas cahaya (Lux) secara singkat.\n"
            f"5. Berikan rekomendasi perawatan tanaman anggrek yang sesuai secara terpadu.\n"
            f"6. Tentukan status aktuator (1 atau 0) untuk 'exhaust_fan', 'penyiraman_air', 'penyiraman_pupuk', dan 'mist_ruangan'.\n\n"
            f"Anda WAJIB mengembalikan respon dalam format JSON yang valid dengan struktur berikut:\n"
            f"{{\n"
            f"  \"status_udara\": \"analisis udara\",\n"
            f"  \"status_tanah\": \"analisis kondisi tanah meja 1-3\",\n"
            f"  \"status_nutrisi\": \"analisis air (TDS & Level)\",\n"
            f"  \"status_cahaya\": \"analisis cahaya (Lux)\",\n"
            f"  \"rekomendasi\": \"rekomendasi perawatan terpadu\",\n"
            f"  \"actions\": {{\n"
            f"    \"exhaust_fan\": 1 atau 0,\n"
            f"    \"penyiraman_air\": 1 atau 0,\n"
            f"    \"penyiraman_pupuk\": 1 atau 0,\n"
            f"    \"mist_ruangan\": 1 atau 0\n"
            f"  }}\n"
            f"}}\n"
            f"Pastikan respon adalah JSON murni, jangan sertakan markdown block (seperti ```json ... ```)."
        )
        
        # Panggil Gemini dengan response_mime_type untuk memastikan keluaran berupa JSON valid
        response = model.generate_content(
            prompt,
            generation_config={"response_mime_type": "application/json"}
        )
        
        result_json = json.loads(response.text)
        
        # Tentukan tindakan akhir yang dicatat (berdasarkan mode)
        final_actions = {}
        if metrics.mode == "manual" and metrics.manual_actions:
            final_actions = {
                "exhaust_fan": metrics.manual_actions.exhaust_fan,
                "penyiraman_air": metrics.manual_actions.penyiraman_air,
                "penyiraman_pupuk": metrics.manual_actions.penyiraman_pupuk,
                "mist_ruangan": metrics.manual_actions.mist_ruangan
            }
        else:
            final_actions = result_json.get("actions", {})

        # Update latest telemetry global state agar data dashboard sinkron dengan custom dummy
        latest_telemetry["air_temperature"] = metrics.air_temperature
        latest_telemetry["air_humidity"] = metrics.air_humidity
        latest_telemetry["tds"] = metrics.tds
        latest_telemetry["lux"] = metrics.lux
        latest_telemetry["meja1"]["suhu"] = metrics.meja1.suhu
        latest_telemetry["meja1"]["kelembapan"] = metrics.meja1.kelembapan
        latest_telemetry["meja1"]["ph"] = metrics.meja1.ph
        latest_telemetry["meja2"]["suhu"] = metrics.meja2.suhu
        latest_telemetry["meja2"]["kelembapan"] = metrics.meja2.kelembapan
        latest_telemetry["meja2"]["ph"] = metrics.meja2.ph
        latest_telemetry["meja3"]["suhu"] = metrics.meja3.suhu
        latest_telemetry["meja3"]["kelembapan"] = metrics.meja3.kelembapan
        latest_telemetry["meja3"]["ph"] = metrics.meja3.ph

        # Catat ke dalam Data Logger (Hanya untuk UI/Sensor_logs internal, bukan Supabase)
        new_log = {
            "timestamp": datetime.datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
            "air_temperature": metrics.air_temperature,
            "air_humidity": metrics.air_humidity,
            "lux": metrics.lux,
            "tds": metrics.tds,
            "meja1": {"suhu": metrics.meja1.suhu, "kelembapan": metrics.meja1.kelembapan, "ph": metrics.meja1.ph},
            "meja2": {"suhu": metrics.meja2.suhu, "kelembapan": metrics.meja2.kelembapan, "ph": metrics.meja2.ph},
            "meja3": {"suhu": metrics.meja3.suhu, "kelembapan": metrics.meja3.kelembapan, "ph": metrics.meja3.ph},
            "actions": final_actions,
            "rekomendasi": result_json.get("rekomendasi", "Hasil analisis klimatologi greenhouse.")
        }
        sensor_logs.append(new_log)
        
        # Batasi log maksimal 100 entri terakhir
        if len(sensor_logs) > 100:
            sensor_logs.pop(0)

        return result_json
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Terjadi kesalahan saat menganalisis data sensor: {str(e)}")

# Cache in-memory untuk /get-logs (TTL 30 detik, otomatis di-clear saat insert menit baru)
_logs_cache: dict[str, tuple[float, dict]] = {}
_logs_cache_lock = asyncio.Lock()
LOGS_CACHE_TTL = 30.0

PERIOD_LIMIT_MAP = {
    "1h": 60,
    "3h": 180,
    "6h": 360,
    "1d": 1440,
    "3d": 4320,
    "1w": 10080,
    "1m": 43200,
}

def _format_iso_to_wib(ts_str: str) -> str:
    if not ts_str or "T" not in ts_str:
        return ts_str
    import datetime
    try:
        utc_dt = datetime.datetime.fromisoformat(ts_str[:19])
        local_dt = utc_dt + datetime.timedelta(hours=7)
        return local_dt.strftime("%d-%m-%Y %H:%M:%S")
    except Exception:
        return ts_str

def _fetch_and_build_logs_sync(limit_val: int) -> dict:
    raw_data = []
    act_list = []
    page_size = 1000

    for offset in range(0, limit_val, page_size):
        chunk_limit = min(page_size, limit_val - offset)
        resp = supabase.table("sensor_logs").select("*").order("created_at", desc=True).range(offset, offset + chunk_limit - 1).execute()
        act_resp = supabase.table("actuator_logs").select("*").order("created_at", desc=True).range(offset, offset + chunk_limit - 1).execute()

        if not resp.data:
            break

        raw_data.extend(resp.data)
        if act_resp.data:
            act_list.extend(act_resp.data)

        if len(resp.data) < chunk_limit:
            break

    # O(1) dictionary lookup berdasarkan prefix menit YYYY-MM-DDTHH:MM
    act_by_prefix: dict[str, dict] = {}
    for a in act_list:
        ca = a.get("created_at") or ""
        if ca:
            p = ca[:16]
            if p not in act_by_prefix:
                act_by_prefix[p] = a

    def format_row(row: dict):
        ts_str = row.get("created_at") or ""
        prefix = ts_str[:16] if ts_str else ""
        act_row = act_by_prefix.get(prefix, {})
        ts = _format_iso_to_wib(ts_str)
        return ts, {
            "timestamp": ts,
            "air_temperature": row.get("air_temperature"),
            "air_humidity": row.get("air_humidity"),
            "lux": row.get("lux"),
            "tds": row.get("tds"),
            "meja1": {"suhu": row.get("m1_suhu"), "kelembapan": row.get("m1_humid"), "ph": row.get("m1_ph")},
            "meja2": {"suhu": row.get("m2_suhu"), "kelembapan": row.get("m2_humid"), "ph": row.get("m2_ph")},
            "meja3": {"suhu": row.get("m3_suhu"), "kelembapan": row.get("m3_humid"), "ph": row.get("m3_ph")},
            "actions": {
                "exhaust_fan": act_row.get("exhaust_fan", 0),
                "penyiraman_air": act_row.get("penyiraman_air", 0),
                "penyiraman_pupuk": act_row.get("penyiraman_pupuk", 0),
                "mist_ruangan": act_row.get("mist_ruangan", 0),
                "mode": act_row.get("mode", "auto")
            }
        }

    # 1. Data khusus Tabel: 60 entri terbaru tanpa downsampling
    formatted_table_logs = []
    seen_table_ts = set()
    for row in raw_data:
        ts, item = format_row(row)
        if ts not in seen_table_ts:
            seen_table_ts.add(ts)
            formatted_table_logs.append(item)
        if len(formatted_table_logs) >= 60:
            break

    # 2. Data khusus Grafik: Downsampling jika >150 titik
    chart_raw = raw_data
    if len(chart_raw) > 150:
        step_val = len(chart_raw) // 150
        chart_raw = chart_raw[::step_val]

    formatted_chart_logs = []
    seen_chart_ts = set()
    for row in reversed(chart_raw):
        ts, item = format_row(row)
        if ts not in seen_chart_ts:
            seen_chart_ts.add(ts)
            formatted_chart_logs.append(item)

    # 3. Data khusus Timeline Aktuator (Raw per-menit tanpa downsampling)
    formatted_actuator_logs = []
    for a in reversed(act_list):
        ts_a = _format_iso_to_wib(a.get("created_at") or "")
        formatted_actuator_logs.append({
            "timestamp": ts_a,
            "exhaust_fan": a.get("exhaust_fan", 0),
            "penyiraman_air": a.get("penyiraman_air", 0),
            "penyiraman_pupuk": a.get("penyiraman_pupuk", 0),
            "mist_ruangan": a.get("mist_ruangan", 0),
            "mode": a.get("mode", "auto")
        })

    return {
        "status": "success",
        "logs": formatted_chart_logs,
        "table_logs": formatted_table_logs,
        "actuator_logs": formatted_actuator_logs
    }

# Endpoint untuk mengambil data log riwayat parameter greenhouse
@app.get("/get-logs")
async def get_logs(period: str = "1h"):
    if supabase:
        cache_key = period if period in PERIOD_LIMIT_MAP else "1h"
        now = time.time()
        cached = _logs_cache.get(cache_key)
        if cached and (now - cached[0]) < LOGS_CACHE_TTL:
            return cached[1]

        async with _logs_cache_lock:
            cached = _logs_cache.get(cache_key)
            if cached and (time.time() - cached[0]) < LOGS_CACHE_TTL:
                return cached[1]
            try:
                limit_val = PERIOD_LIMIT_MAP[cache_key]
                payload = await asyncio.to_thread(_fetch_and_build_logs_sync, limit_val)
                _logs_cache[cache_key] = (time.time(), payload)
                return payload
            except Exception as e:
                print(f"Error fetching logs from Supabase: {e}")

    return {"status": "success", "logs": sensor_logs, "table_logs": sensor_logs, "actuator_logs": []}

# Endpoint untuk obrolan interaktif konsultasi anggrek (chatbot terbatas konteks anggrek)

def set_greenhouse_thresholds(
    suhu_siang: float, 
    suhu_malam: float, 
    hum_low: float, 
    tds_sp: float, 
    soil_temp: float, 
    soil_moist: float
) -> str:
    """Mengatur atau mengubah nilai batas (threshold) aktuator otomatis (suhu, kelembapan, tds, dll).
    Panggil fungsi ini secara otomatis JIKA pengguna secara tersurat meminta bantuan untuk mengubah, mengatur, atau menyetel parameter/threshold greenhouse.
    """
    global mqtt_client_instance
    if not mqtt_client_instance:
        return "Gagal: MQTT Client belum terhubung ke broker."
    
    payload_dict = {
        "Suhu_Siang": suhu_siang,
        "Suhu_Malam": suhu_malam,
        "Hum_Low": hum_low,
        "TDS_Sp": tds_sp,
        "Soil_Temp": soil_temp,
        "Soil_moist": soil_moist
    }
    try:
        mqtt_client_instance.publish(TOPIC_SP_SENSOR_SUB, json.dumps(payload_dict))
        return f"Berhasil mengirim pengaturan threshold ke sistem IoT: {json.dumps(payload_dict)}"
    except Exception as e:
        return f"Gagal mengatur threshold karena error: {str(e)}"

def query_database_stats(
    hours: Optional[int] = None,
    target_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None
) -> str:
    """Mengambil dan menghitung statistik sensor (suhu, kelembapan, lux, TDS) serta riwayat dan durasi aktif aktuator (kipas exhaust, pompa air, pompa pupuk, mist) dari database Supabase.
    
    Argumen:
    - hours: Rentang jam terakhir dari sekarang (misal 24 untuk 1 hari terakhir, 48 untuk 2 hari terakhir). Gunakan jika pengguna bertanya tentang X jam terakhir atau tidak menyebutkan tanggal spesifik.
    - target_date: Tanggal spesifik dalam format YYYY-MM-DD (contoh: '2026-10-07' untuk hari Rabu tanggal 7 Oktober 2026). Gunakan jika pengguna menanyakan hari/tanggal tertentu (seperti 'hari ini', 'kemarin', 'rabu lalu', 'tanggal 7').
    - start_date: Tanggal awal (YYYY-MM-DD) jika pengguna menanyakan rentang tanggal.
    - end_date: Tanggal akhir (YYYY-MM-DD) jika pengguna menanyakan rentang tanggal.
    """
    global supabase
    if not supabase:
        return "Gagal: Database Supabase tidak terhubung."
    try:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        now_wib = now_utc + datetime.timedelta(hours=7)
        
        periode_label = ""
        
        if target_date:
            target_clean = target_date.strip().lower()
            if target_clean in ["hari_ini", "today", "sekarang"]:
                dt_target = now_wib.date()
            elif target_clean in ["kemarin", "yesterday"]:
                dt_target = (now_wib - datetime.timedelta(days=1)).date()
            else:
                try:
                    dt_target = datetime.datetime.strptime(target_clean, "%Y-%m-%d").date()
                except ValueError:
                    return f"Format tanggal target_date '{target_date}' salah. Gunakan format YYYY-MM-DD (contoh: 2026-10-07)."
            
            # Rentang WIB (00:00:00 WIB s/d 23:59:59 WIB) dikonversi ke UTC (-7 jam)
            start_dt_wib = datetime.datetime.combine(dt_target, datetime.time.min, tzinfo=datetime.timezone(datetime.timedelta(hours=7)))
            end_dt_wib = datetime.datetime.combine(dt_target, datetime.time.max, tzinfo=datetime.timezone(datetime.timedelta(hours=7)))
            start_iso = start_dt_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            end_iso = end_dt_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            periode_label = f"Tanggal {dt_target.strftime('%d %B %Y')} (WIB)"
            
        elif start_date:
            try:
                dt_s = datetime.datetime.strptime(start_date.strip(), "%Y-%m-%d").date()
                dt_e = datetime.datetime.strptime(end_date.strip(), "%Y-%m-%d").date() if end_date else dt_s
            except ValueError:
                return "Format start_date/end_date salah. Gunakan YYYY-MM-DD."
            start_dt_wib = datetime.datetime.combine(dt_s, datetime.time.min, tzinfo=datetime.timezone(datetime.timedelta(hours=7)))
            end_dt_wib = datetime.datetime.combine(dt_e, datetime.time.max, tzinfo=datetime.timezone(datetime.timedelta(hours=7)))
            start_iso = start_dt_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            end_iso = end_dt_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            periode_label = f"Periode {dt_s.strftime('%d %b %Y')} s/d {dt_e.strftime('%d %b %Y')}"
            
        else:
            limit_hours = max(1, min(hours if hours is not None else 24, 168))
            start_iso = (now_utc - datetime.timedelta(hours=limit_hours)).isoformat().replace("+00:00", "Z")
            end_iso = now_utc.isoformat().replace("+00:00", "Z")
            periode_label = f"{limit_hours} Jam Terakhir"

        # Paginasi ambil data actuator_logs (maks 10.000 baris = ~7 hari per-menit)
        act_data = []
        offset = 0
        page_size = 1000
        max_limit = 10000
        
        while offset < max_limit:
            query = supabase.table("actuator_logs") \
                .select("created_at, exhaust_fan, penyiraman_air, penyiraman_pupuk, mist_ruangan, mode") \
                .gte("created_at", start_iso) \
                .lte("created_at", end_iso) \
                .order("created_at", desc=False) \
                .range(offset, offset + page_size - 1)
            
            res = query.execute()
            rows = res.data or []
            act_data.extend(rows)
            if len(rows) < page_size:
                break
            offset += page_size

        # Paginasi ambil data sensor_logs (suhu, kelembapan, lux, tds)
        sensor_data = []
        offset = 0
        while offset < max_limit:
            s_query = supabase.table("sensor_logs") \
                .select("air_temperature, air_humidity, lux, tds") \
                .gte("created_at", start_iso) \
                .lte("created_at", end_iso) \
                .range(offset, offset + page_size - 1)
            s_res = s_query.execute()
            s_rows = s_res.data or []
            sensor_data.extend(s_rows)
            if len(s_rows) < page_size:
                break
            offset += page_size

        act_count = len(act_data)
        sensor_count = len(sensor_data)
        
        if act_count == 0 and sensor_count == 0:
            return f"Tidak ada data log yang tercatat di database untuk {periode_label}."

        # Rata-rata sensor
        avg_temp = (sum((d.get("air_temperature") or 0) for d in sensor_data) / sensor_count) if sensor_count else 0
        avg_hum = (sum((d.get("air_humidity") or 0) for d in sensor_data) / sensor_count) if sensor_count else 0
        avg_lux = (sum((d.get("lux") or 0) for d in sensor_data) / sensor_count) if sensor_count else 0
        avg_tds = (sum((d.get("tds") or 0) for d in sensor_data) / sensor_count) if sensor_count else 0

        # Analisis streak dan durasi aktif tiap aktuator
        def get_streak_info(device_key, display_name):
            max_streak = 0
            curr_streak = 0
            best_start = ""
            curr_start = ""
            total_on = 0
            
            for row in act_data:
                val = row.get(device_key)
                is_on = val in [1, True, "1", "true"]
                if is_on:
                    if curr_streak == 0:
                        curr_start = row.get("created_at", "")
                    curr_streak += 1
                    total_on += 1
                else:
                    if curr_streak > max_streak:
                        max_streak = curr_streak
                        best_start = curr_start
                    curr_streak = 0
            
            if curr_streak > max_streak:
                max_streak = curr_streak
                best_start = curr_start
                
            if total_on == 0:
                return f"  * {display_name}: 0 menit (Tidak pernah menyala)", 0
            
            try:
                dt_utc = datetime.datetime.fromisoformat(best_start.replace("Z", "+00:00"))
                dt_wib = dt_utc + datetime.timedelta(hours=7)
                str_start = dt_wib.strftime("%A, %H:%M WIB")
                streak_text = f" (Durasi menyala berurutan terlama: {max_streak} menit dimulai {str_start})" if max_streak > 1 else ""
                return f"  * {display_name}: Total {total_on} menit{streak_text}", total_on
            except Exception:
                return f"  * {display_name}: Total {total_on} menit", total_on

        fan_str, _ = get_streak_info("exhaust_fan", "Kipas Exhaust")
        air_str, air_total = get_streak_info("penyiraman_air", "Pompa Air (Penyiraman)")
        pupuk_str, pupuk_total = get_streak_info("penyiraman_pupuk", "Pompa Pupuk (Nutrisi)")
        mist_str, mist_total = get_streak_info("mist_ruangan", "Mist Ruangan")

        # Kalkulasi konsumsi air dan pupuk (50 ml per 45 detik per pot x 60 pot = 4 Liter/menit)
        ml_per_minute_pompa = (50 / 45) * 60 * 60
        air_volume = air_total * ml_per_minute_pompa / 1000  # Liter
        pupuk_volume = pupuk_total * ml_per_minute_pompa / 1000 # Liter
        mist_volume = mist_total * 100 / 1000 # Liter

        res = [
            f"=== Laporan Database: {periode_label} ===",
            f"Total Sampel Log: {act_count} menit tercatat",
            f"- Rata-rata Suhu Udara: {avg_temp:.1f}°C",
            f"- Rata-rata Kelembapan: {avg_hum:.1f}%",
            f"- Rata-rata Intensitas Cahaya: {avg_lux:.0f} Lux",
            f"- Rata-rata TDS: {avg_tds:.0f} ppm",
            f"- Estimasi Konsumsi Air Murni: {air_volume:.1f} Liter",
            f"- Estimasi Konsumsi Air Nutrisi/Pupuk: {pupuk_volume:.1f} Liter",
            f"- Estimasi Konsumsi Air Mist: {mist_volume:.1f} Liter",
            "- Riwayat & Durasi Operasional Aktuator:",
            fan_str,
            air_str,
            pupuk_str,
            mist_str
        ]
        return "\n".join(res)
    except Exception as e:
        return f"Terjadi kesalahan saat membaca database: {e}"

def get_weather_forecast(lat: float = -6.2088, lon: float = 106.8456) -> str:
    """Mengambil prakiraan cuaca (suhu, curah hujan) untuk 3 hari ke depan menggunakan Open-Meteo API.
    Panggil fungsi ini saat pengguna menanyakan prediksi cuaca, ramalan cuaca besok, atau jika Anda (AI) membutuhkan konteks cuaca untuk memberikan saran perawatan preventif yang proaktif.
    """
    import urllib.request
    import json
    try:
        url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,rain_sum&timezone=auto"
        # Gunakan User-Agent spesifik agar tidak diblokir (429 Too Many Requests) oleh penyedia API
        req = urllib.request.Request(url, headers={'User-Agent': 'OrchidCare-Greenhouse-IoT-App/1.0'})
        with urllib.request.urlopen(req, timeout=10) as response:
            if response.status == 200:
                data = json.loads(response.read().decode())
                daily = data.get("daily", {})
                times = daily.get("time", [])
                t_max = daily.get("temperature_2m_max", [])
                t_min = daily.get("temperature_2m_min", [])
                rain_prob = daily.get("precipitation_probability_max", [])
                rain_sum = daily.get("rain_sum", [])
                
                res_str = "=== PRAKIRAAN CUACA 3 HARI KE DEPAN ===\n"
                for i in range(min(3, len(times))):
                    res_str += f"- Tanggal: {times[i]}\n"
                    res_str += f"  Suhu: {t_min[i]}°C - {t_max[i]}°C\n"
                    res_str += f"  Peluang Hujan: {rain_prob[i]}%\n"
                    res_str += f"  Total Hujan: {rain_sum[i]} mm\n"
                
                res_str += "\nAnalisis AI: Jadikan acuan data ini untuk saran preventif (misal: kurangi batas/threshold air jika besok hujan lebat, tingkatkan jika besok panas terik)."
                return res_str
            else:
                return "Gagal mengambil data cuaca dari API satelit."
    except Exception as e:
        return f"Terjadi kesalahan saat memanggil API Cuaca: {e}"

@app.post("/chat")
async def chat_orchid(request: ChatRequest):
    # Pastikan API key sudah diatur
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(
            status_code=500, 
            detail="API Key Gemini belum dikonfigurasi. Silakan buat file .env dan isi GEMINI_API_KEY."
        )

    try:
        # Gunakan system_instruction untuk membatasi ke topik anggrek saja
        # Injeksi kondisi live
        live_telemetry_str = json.dumps(_build_telemetry_payload())
        live_actuator_str = json.dumps(latest_actuators)
        
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        now_wib = now_utc + datetime.timedelta(hours=7)
        wib_str = now_wib.strftime("%A, %d %B %Y %H:%M WIB")

        system_instruction = (
            "Anda adalah Dokter Anggrek AI, pakar botani spesialis tanaman anggrek terintegrasi dengan sistem IoT Greenhouse.\n\n"
            f"WAKTU SEKARANG (REAL-TIME): {wib_str}\n"
            f"KONDISI GREENHOUSE SAAT INI (REAL-TIME):\n- Data Sensor: {live_telemetry_str}\n- Status Aktuator: {live_actuator_str}\n\n"
            "Tugas Anda:\n"
            "1. Menjawab pertanyaan pengguna tentang anggrek (perawatan, penyakit, hama, pemupukan, dll).\n"
            "2. Anda BOLEH membaca dan menganalisis KONDISI GREENHOUSE SAAT INI di atas jika pengguna bertanya tentang keadaan greenhouse saat ini (contoh: 'Berapa suhu sekarang?', 'Apakah GH aman?', 'Apakah kipas sekarang menyala?').\n"
            "3. Jika Anda menilai kondisinya tidak wajar (misal suhu >35C atau <20C, kelembapan terlalu rendah), sarankan solusi atau perubahan batas suhu.\n"
            "4. Jika pengguna meminta Anda untuk menyetel, mengubah, atau menerapkan parameter (misalnya 'atur parameter ke suhu 28', 'bantu setel parameter yang ideal'), Anda memiliki ALAT (Function Calling) bernama `set_greenhouse_thresholds` untuk mengubahnya secara langsung! Eksekusi alat tersebut dengan angka yang tepat untuk Suhu Siang, Suhu Malam, Hum low, TDS, dll sesuai standar anggrek (seperti Phalaenopsis atau Dendrobium) atau sesuai angka permintaan pengguna.\n"
            "5. Jika pengguna menanyakan riwayat/statistik aktuator (kipas exhaust, pompa air, pompa nutrisi, mist), rekor menyala, atau ESTIMASI KONSUMSI AIR & PUPUK (contoh: 'ada riwayat pompa air hari rabu 7 oktober', 'berapa jam kipas menyala hari ini', 'konsumsi air kemarin'): JANGAN MENEBAK atau menolak! Selalu gunakan alat `query_database_stats` dengan argumen `target_date` (misal '2026-10-07'), `hours`, atau `start_date` yang tepat sesuai tanggal yang dimaksud pengguna.\n"
            "6. Jika pengguna menanyakan prakiraan cuaca atau Anda butuh data cuaca untuk merencanakan perawatan hari esok, gunakan alat `get_weather_forecast`.\n\n"
            "PENTING: Anda hanya boleh membahas hal seputar anggrek dan kendali Greenhouse. Tolak pertanyaan di luar itu dengan sopan."
        )
        
        model = genai.GenerativeModel(
            model_name='gemini-3.5-flash-lite',
            system_instruction=system_instruction,
            tools=[set_greenhouse_thresholds, query_database_stats, get_weather_forecast]
        )
        
        # Konversi history ke format API SDK Gemini
        gemini_history = []
        for msg in request.history:
            gemini_history.append({
                "role": "user" if msg.role == "user" else "model",
                "parts": [msg.content]
            })
            
        chat = model.start_chat(history=gemini_history, enable_automatic_function_calling=True)

        # Siapkan payload pesan (bisa berupa teks saja atau multimodal dengan gambar PIL)
        message_parts = []
        pil_image = None
        if request.image:
            try:
                # Format request.image bisa berupa data URI: data:image/png;base64,... atau raw base64
                img_data_str = request.image
                if "," in img_data_str:
                    img_data_str = img_data_str.split(",", 1)[1]
                img_bytes = base64.b64decode(img_data_str)
                pil_image = Image.open(io.BytesIO(img_bytes))
                message_parts.append(pil_image)
            except Exception as img_err:
                print(f"Error decoding chat image: {img_err}")

        text_prompt = request.message.strip() if request.message else ""
        if not text_prompt and pil_image:
            text_prompt = "Tolong periksa dan analisis kondisi tanaman anggrek pada foto ini. Apakah tanaman ini sehat atau mengalami penyakit/hama? Berikan penjelasan gejala dan solusi penanganannya."

        if text_prompt:
            message_parts.append(text_prompt)

        # Kirim ke Gemini Chat
        if len(message_parts) == 1 and isinstance(message_parts[0], str):
            response = chat.send_message(message_parts[0])
        else:
            response = chat.send_message(message_parts)
        
        if supabase:
            try:
                sid = request.session_id if request.session_id else "default"
                # Coba simpan dengan kolom session_id asli
                log_user_msg = request.message if request.message else "[Foto Anggrek Terlampir]"
                try:
                    supabase.table("chat_logs").insert({"session_id": sid, "role": "user", "message": log_user_msg}).execute()
                    supabase.table("chat_logs").insert({"session_id": sid, "role": "model", "message": response.text}).execute()
                except Exception:
                    # Fallback jika kolom session_id belum dibuat di tabel: encode session_id di dalam JSON message
                    u_msg = json.dumps({"sid": sid, "text": log_user_msg})
                    m_msg = json.dumps({"sid": sid, "text": response.text})
                    supabase.table("chat_logs").insert({"role": "user", "message": u_msg}).execute()
                    supabase.table("chat_logs").insert({"role": "model", "message": m_msg}).execute()
            except Exception as e:
                print(f"Error logging chat to Supabase: {e}")
        
        return {
            "status": "success",
            "response": response.text
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Terjadi kesalahan pada chatbot: {str(e)}")

@app.delete("/chat-history/{session_id}")
async def delete_chat_history(session_id: str):
    if not supabase:
        raise HTTPException(status_code=500, detail="Database tidak tersedia")
    try:
        try:
            supabase.table("chat_logs").delete().eq("session_id", session_id).execute()
            return {"status": "success", "message": "Riwayat chat berhasil dihapus"}
        except Exception:
            pass
            
        res = supabase.table("chat_logs").select("id, message").execute()
        ids_to_delete = []
        for row in res.data:
            msg_raw = row.get("message", "")
            if msg_raw.startswith('{"sid":'):
                try:
                    parsed = json.loads(msg_raw)
                    if parsed.get("sid") == session_id:
                        ids_to_delete.append(row["id"])
                except Exception:
                    pass
        
        if ids_to_delete:
            for row_id in ids_to_delete:
                supabase.table("chat_logs").delete().eq("id", row_id).execute()
                
        return {"status": "success", "message": "Riwayat chat berhasil dihapus (fallback)"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal menghapus riwayat chat: {str(e)}")

@app.get("/recent-chats")
async def get_recent_chats(client_id: str = None):
    if not supabase:
        return {"status": "success", "data": []}
    
    try:
        # Coba query dengan kolom session_id jika ada
        try:
            query = supabase.table("chat_logs").select("session_id, message, created_at").eq("role", "user")
            if client_id:
                query = query.like("session_id", f"{client_id}%")
            res = query.order("created_at", desc=False).execute()
            sessions = {}
            for row in res.data:
                sid = row.get("session_id")
                if sid and sid not in sessions:
                    title = row.get("message", "")[:32]
                    if len(row.get("message", "")) > 32: title += "..."
                    sessions[sid] = {
                        "session_id": sid,
                        "title": title,
                        "created_at": row.get("created_at")
                    }
            if sessions:
                sorted_sessions = sorted(list(sessions.values()), key=lambda x: x.get("created_at", ""), reverse=True)
                return {"status": "success", "data": sorted_sessions}
        except Exception:
            pass

        # Fallback: Ambil pesan dari chat_logs dan parse sesi terkelompok
        res = supabase.table("chat_logs").select("id, role, message, created_at").order("created_at", desc=False).limit(200).execute()
        sessions = {}
        for row in res.data:
            msg_raw = row.get("message", "")
            role = row.get("role", "")
            created_at = row.get("created_at", "")
            
            sid = None
            text = msg_raw
            # Deteksi apakah pesan ter-encode dengan session JSON
            if msg_raw.startswith('{"sid":'):
                try:
                    parsed = json.loads(msg_raw)
                    sid = parsed.get("sid")
                    text = parsed.get("text", "")
                except Exception:
                    pass

            if sid:
                # Sesi modern berbasis session_id
                if client_id and not sid.startswith(client_id):
                    continue # Lewati jika bukan milik client ini
                if role == "user" and sid not in sessions:
                    title = text[:32]
                    if len(text) > 32: title += "..."
                    sessions[sid] = {
                        "session_id": sid,
                        "title": title,
                        "created_at": created_at
                    }
            else:
                # Pesan lama legacy tanpa session_id
                if not client_id: # Hanya tampilkan legacy jika client_id tidak difilter (atau untuk retro-compatibility)
                    if role == "user" and "legacy-session" not in sessions:
                        title = text[:32]
                        if len(text) > 32: title += "..."
                        sessions["legacy-session"] = {
                            "session_id": "legacy-session",
                            "title": title,
                            "created_at": created_at
                        }

        sorted_sessions = sorted(list(sessions.values()), key=lambda x: x.get("created_at", ""), reverse=True)
        return {"status": "success", "data": sorted_sessions}
    except Exception as e:
        print(f"Error fetching recent chats: {e}")
        return {"status": "success", "data": []}

@app.get("/chat-history/{session_id}")
async def get_chat_history(session_id: str):
    if not supabase:
        return {"status": "success", "data": []}
    
    try:
        # Coba query dengan kolom session_id asli
        try:
            res = supabase.table("chat_logs").select("role, message").eq("session_id", session_id).order("created_at", desc=False).execute()
            if res.data:
                return {"status": "success", "data": res.data}
        except Exception:
            pass

        # Fallback query: filter pesan berdasarkan session_id yang ter-encode di JSON message
        res = supabase.table("chat_logs").select("id, role, message, created_at").order("created_at", desc=False).limit(300).execute()
        history = []
        for row in res.data:
            msg_raw = row.get("message", "")
            role = row.get("role", "")
            if msg_raw.startswith('{"sid":'):
                try:
                    parsed = json.loads(msg_raw)
                    if parsed.get("sid") == session_id:
                        history.append({"role": role, "message": parsed.get("text", "")})
                except Exception:
                    pass
            elif session_id == "legacy-session":
                history.append({"role": role, "message": msg_raw})

        return {"status": "success", "data": history}
    except Exception as e:
        print(f"Error fetching chat history: {e}")
        return {"status": "success", "data": []}

class ControlRequest(BaseModel):
    device: str
    state: int
    payload_data: dict

@app.post("/control-actuator")
async def control_actuator(req: ControlRequest, background_tasks: BackgroundTasks):
    global mqtt_client_instance
    if not mqtt_client_instance:
        raise HTTPException(status_code=500, detail="MQTT Client not connected")
    
    # Cek apakah PLC offline (tidak ada data MQTT lebih dari 5 menit / 300 detik)
    if (time.time() - latest_telemetry.get("last_update", 0)) > 300:
        raise HTTPException(status_code=503, detail="PLC Offline, command not sent.")
    
    try:
        if req.device == "mode_switch":
            topic = TOPIC_CONTROL_MODE
            payload = json.dumps({"Mode": bool(req.state)})
            latest_actuators["mode"] = "manual" if req.state == 1 else "auto"
            if req.state == 1:
                actuator_recap_minute["manual_triggered"] = True
        elif req.device == "mist_ruangan":
            topic = TOPIC_CONTROL_SPRAY
            st = bool(req.payload_data.get("Spray", False))
            payload = json.dumps({"Spray": st})
            latest_actuators["mist_ruangan"] = 1 if st else 0
            if st:
                actuator_recap_minute["mist_ruangan"] = 1
        elif req.device == "penyiraman_air":
            topic = TOPIC_CONTROL_MURNI
            st = bool(req.payload_data.get("Murni", False))
            payload = json.dumps({"Murni": st})
            latest_actuators["penyiraman_air"] = 1 if st else 0
            if st:
                actuator_recap_minute["penyiraman_air"] = 1
        elif req.device == "penyiraman_pupuk":
            topic = TOPIC_CONTROL_NUTRISI
            st = bool(req.payload_data.get("Nutrisi", False))
            payload = json.dumps({"Nutrisi": st})
            latest_actuators["penyiraman_pupuk"] = 1 if st else 0
            if st:
                actuator_recap_minute["penyiraman_pupuk"] = 1
        elif req.device == "exhaust_fan":
            topic = TOPIC_CONTROL_EXHAUST
            st = bool(req.payload_data.get("Fan", False))
            payload = json.dumps({"Fan": st})
            latest_actuators["exhaust_fan"] = 1 if st else 0
            if st:
                actuator_recap_minute["exhaust_fan"] = 1
        else:
            topic = f"inianggrek/control/{req.device}"
            payload = json.dumps({"status": req.state})

        global telemetry_version
        result = mqtt_client_instance.publish(topic, payload)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise HTTPException(status_code=500, detail=f"MQTT Publish failed with return code {result.rc} (Disconnected?)")

        telemetry_version += 1
        return {"status": "success", "message": f"Command sent to {topic}", "payload": payload}
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to send MQTT command: {str(e)}")

# Endpoint untuk mengambil data sensor terbaru dari MQTT
def _build_telemetry_payload() -> dict:
    now = time.time()
    last_upd = latest_telemetry.get("last_update", 0)
    plc_online = (last_upd > 0) and ((now - last_upd) < SENSOR_TTL_SECONDS)
    if not plc_online:
        return {
            "last_update": last_upd,
            "plc_online": False,
            "air_temperature": None,
            "air_humidity": None,
            "lux": None,
            "tds": None,
            "solar": None,
            "rssi": None,
            "meja1": {
                "suhu": None, "kelembapan": None, "ph": None,
                "sensors": [{"id": i, "nama": f"SOIL {i}", "suhu": None, "moisture": None, "ph": None, "timestamp": 0, "online": False} for i in range(1, 5)],
            },
            "meja2": {
                "suhu": None, "kelembapan": None, "ph": None,
                "sensors": [{"id": i, "nama": f"SOIL {i}", "suhu": None, "moisture": None, "ph": None, "timestamp": 0, "online": False} for i in range(5, 9)],
            },
            "meja3": {
                "suhu": None, "kelembapan": None, "ph": None,
                "sensors": [{"id": i, "nama": f"SOIL {i}", "suhu": None, "moisture": None, "ph": None, "timestamp": 0, "online": False} for i in range(9, 13)],
            },
            "actuators": latest_actuators,
        }

    response = latest_telemetry.copy()
    for m_idx, m_key in enumerate(("meja1", "meja2", "meja3")):
        start_s = m_idx * 4 + 1
        meja_copy = dict(latest_telemetry.get(m_key, {}))
        meja_copy["sensors"] = [build_sensor_snapshot_with_ttl(start_s + i, now) for i in range(4)]
        response[m_key] = meja_copy
    response["actuators"] = latest_actuators
    response["plc_online"] = True
    return response

@app.get("/latest-telemetry")
async def get_latest_telemetry():
    return _build_telemetry_payload()

@app.get("/telemetry-stream")
async def telemetry_stream(request: Request):
    async def event_generator():
        last_ver = -1
        last_hb = 0.0
        try:
            while True:
                if await request.is_disconnected():
                    break
                now = time.time()
                if telemetry_version != last_ver or (now - last_hb) >= 15.0:
                    last_ver = telemetry_version
                    last_hb = now
                    data_json = json.dumps(_build_telemetry_payload())
                    yield f"data: {data_json}\n\n"
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@app.post("/publish-thresholds")
async def publish_thresholds(req: dict):
    global mqtt_client_instance
    if not mqtt_client_instance:
        raise HTTPException(status_code=500, detail="MQTT Client not connected")
    
    # Publikasikan langsung data konfigurasi (sebagai JSON string) ke MQTT broker
    topic = TOPIC_THRESHOLDS
    payload = json.dumps(req)
    
    try:
        mqtt_client_instance.publish(topic, payload)
        return {"status": "success", "message": f"Thresholds sent to {topic}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to send MQTT command: {str(e)}")

@app.post("/setpoint/sensor")
async def setpoint_sensor(req: SetpointSensor):
    global mqtt_client_instance
    if not mqtt_client_instance:
        raise HTTPException(status_code=500, detail="MQTT Client not connected")
    payload = json.dumps(req.model_dump() if hasattr(req, "model_dump") else req.dict())
    try:
        mqtt_client_instance.publish(TOPIC_SP_SENSOR_SUB, payload)
        return {"status": "success", "message": f"Setpoint sent to {TOPIC_SP_SENSOR_SUB}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to send MQTT command: {str(e)}")

@app.post("/setpoint/nutrisi")
async def setpoint_nutrisi(req: SetpointNutrisi):
    global mqtt_client_instance
    if not mqtt_client_instance:
        raise HTTPException(status_code=500, detail="MQTT Client not connected")
    payload = json.dumps(req.model_dump() if hasattr(req, "model_dump") else req.dict())
    try:
        mqtt_client_instance.publish(TOPIC_SP_NUTRISI_SUB, payload)
        return {"status": "success", "message": f"Setpoint sent to {TOPIC_SP_NUTRISI_SUB}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to send MQTT command: {str(e)}")

@app.post("/setpoint/durasi")
async def setpoint_durasi(req: SetpointDurasi):
    global mqtt_client_instance
    if not mqtt_client_instance:
        raise HTTPException(status_code=500, detail="MQTT Client not connected")
    payload = json.dumps(req.model_dump() if hasattr(req, "model_dump") else req.dict())
    try:
        mqtt_client_instance.publish(TOPIC_SP_DURASI_SUB, payload)
        return {"status": "success", "message": f"Setpoint sent to {TOPIC_SP_DURASI_SUB}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to send MQTT command: {str(e)}")

@app.get("/setpoints")
async def get_setpoints():
    return latest_setpoints

if __name__ == "__main__":
    import uvicorn
    # Jalankan server FastAPI secara lokal pada port 8000
    print("Menjalankan server di http://localhost:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000)
