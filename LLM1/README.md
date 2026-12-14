# OrchiCare AI - Smart Orchid Greenhouse

Backend FastAPI dan dashboard web terintegrasi untuk pemantauan, otomatisasi, logging database, notifikasi Telegram, serta konsultasi AI greenhouse anggrek.

## Tumpukan Teknologi

- **Backend**: Python 3.11+, FastAPI, Uvicorn
- **AI Engine**: Google Gemini (`gemini-3.5-flash-lite` via `google-generativeai`)
- **IoT Messaging**: `paho-mqtt` v2 (TLS port `8883`) + Server-Sent Events (`/telemetry-stream`)
- **Database**: Supabase (`sensor_logs`, `actuator_logs`, `chat_logs`)
- **Alerting**: Telegram Bot API (`send_telegram_alert` untuk TDS rendah, PLC offline, dan gangguan `SOIL 1-12`)
- **Frontend**: HTML5, Vanilla CSS3, Vanilla JS, ApexCharts, Lucide Icons, SweetAlert2

## Instalasi Lokal (Windows)

1. Masuk ke direktori proyek:
   ```powershell
   cd "d:\Tugas\TA BRIN\LLM1"
   ```
2. Buat dan aktifkan virtual environment:
   ```powershell
   python -m venv env
   .\env\Scripts\pip install -r requirements.txt
   ```
3. Buat file `.env` di dalam `LLM1/`:
   ```env
   # Gemini AI
   GEMINI_API_KEY="MASUKKAN_GEMINI_API_KEY"

   # Supabase
   SUPABASE_URL="https://PROJECT_ID.supabase.co"
   SUPABASE_KEY="MASUKKAN_SUPABASE_KEY"

   # MQTT Broker
   MQTT_HOST="MASUKKAN_HOST_MQTT"
   MQTT_PORT=8883
   MQTT_USERNAME="MASUKKAN_USERNAME"
   MQTT_PASSWORD="MASUKKAN_PASSWORD"

   # Telegram Alert (Opsional)
   TELEGRAM_BOT_TOKEN="MASUKKAN_BOT_TOKEN"
   TELEGRAM_CHAT_ID="MASUKKAN_CHAT_ID"

   # Render Keep-Alive (Opsional saat deploy)
   RENDER_EXTERNAL_URL="https://nama-service.onrender.com"
   ```
4. Jalankan server lokal:
   ```powershell
   .\env\Scripts\uvicorn main:app --reload
   ```
5. Buka dashboard di browser pada `http://127.0.0.1:8000`.

## Peta Topik MQTT Utama

| Topik Default | Fungsi | Payload Utama |
|---|---|---|
| `inianggrek/thpr` | Suhu & kelembapan udara | `thp_suhu`, `thp_hum` (skala x10) |
| `inianggrek/pyra` | Intensitas cahaya | `Pyrano` (Lux) |
| `inianggrek/tds` | Kualitas nutrisi toren | `TDS` (skala x10 -> ppm) |
| `inianggrek/soil` | Ringkasan per meja (`Meja 1-3`) | `m1_suhu`, `m1_kelembapan`, `m1_pH`, `m2_*`, `m3_*` |
| `inianggrek/meja1` | Detail probe Meja 1 (`SOIL 1-4`) | `Suhu1..4`, `Kelembapan1..4`, `pH1..4` (skala x10) |
| `inianggrek/meja2` | Detail probe Meja 2 (`SOIL 5-8`) | `Suhu5..8`, `Kelembapan5..8`, `pH5..8` (skala x10) |
| `inianggrek/meja3` | Detail probe Meja 3 (`SOIL 9-12`) | `Suhu9..12`, `Kelembapan9..12`, `pH9..12` (skala x10) |
| `inianggrek/control/*` | Perintah aktuator & mode | `Mode`, `Spray`, `Murni`, `Nutrisi`, `Fan` |
| `inianggrek/sp/*` | Setpoint sensor, nutrisi, durasi | JSON parameter setpoint PLC |

## Catatan Deployment (Render)

- Pastikan memilih region **Oregon (US West)** atau **Ohio (US East)** di Render agar IP outbound server didukung penuh oleh Google Gemini API (menghindari error `400 User location is not supported for the API use`).
- Seluruh variabel pada `.env` wajib ditambahkan pada menu **Environment Variables** di Render.
