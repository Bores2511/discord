# Discord Auto Reply Bot

Bot Discord multi-account dengan AI reply menggunakan Groq API.

## ⚠️ Penting
File berikut **tidak di-upload** ke repository:
- `.env` - Berisi API Bank Of AI Anda
- `accounts.json` - Berisi token Discord dan user ID

## 🚀 Cara Setup
1. Clone repository ini
2. Copy `.env.example` → `.env`, isi dengan API key Bank Of AI Anda
3. Copy `accounts.json.example` → `accounts.json`, isi dengan config akun Discord
4. Install dependencies: `pip install requests`
5. Jalankan: `python auto.py`

## 🔐 Keamanan
- Jangan pernah share file `.env` atau `accounts.json`
- Rotate API key secara berkala
- Gunakan environment variables untuk deployment
