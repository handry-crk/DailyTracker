# CRK Daily Tracker (full-stack)

Dashboard laporan harian tim Marketing & Branding Cimol Bojot AA. FastAPI + MongoDB + frontend statis (tanpa build step), satu Dockerfile, siap Railway.

Menggantikan versi Emergent di `dailytracker.crkgroup.app` dengan data yang sama (impor dari backup JSON).

## Fitur
- Daftar/masuk nama + PIN (tanpa akun Google); peran otomatis dari job function: Anggota, Leader (ML/BL/KOLL/CRML), Manager (MM/BM, pantau saja); PIN panel cadangan.
- Laporan harian: activity per baris, kode otomatis per fungsi (`KOLL 012`), status On track/Delay/Blocked, KPI angka per fungsi, kapasitas (Longgar/Pas/Padat/Overload) + jam kerja, program, blocker → tiket, rencana besok.
- Aturan: hanya hari ini, tanpa backdate; edit laporan sendiri ≤ 3 hari (riwayat tersimpan); batas 21.00 WIB.
- Cuti/izin, peringkat kedisiplinan (7/30/90 hari; anggota hanya top 3 + diri sendiri — dibatasi di server), tren KPI mingguan, grid 7 hari, Laporan Saya + CSV, ekspor CSV rentang tanggal.
- **Baru**: Leader/Manager bisa membuka **Laporan tim H-1/H-2/H-3** (hari kerja) atau tanggal lain, melihat siapa tidak lapor/cuti, dan drawer **3 hari terakhir** per anggota dengan cek rencana-vs-realisasi.
- **Baru**: **Beban kerja** — skor mingguan 0–100 per anggota (heatmap 8 minggu, rincian sinyal, daftar perlu perhatian / kapasitas tersedia); anggota melihat skornya sendiri.
- **Baru**: **Reset penilaian** — tanggal mulai hitung peringkat, opsi hapus data uji coba (backup otomatis).
- Email (Resend/SMTP): pengingat 20.00, rekap Leader 21.15, pengingat pagi 08.00 (Senin menagih Jumat), rekap mingguan Senin 08.30; sekali per slot per hari. Backup JSON mingguan (simpan 8) + unduh/impor dari panel.
- **Baru**: **WLA untuk HR** — setiap anggota mengisi inventaris tugas (Process → Activities, deliverable, frekuensi, menit, periode) dengan saran dari laporan harian; FTE dihitung otomatis (264 hari × 480 menit − allowance 10%; Underload < 1,00 · Normal 1,00–1,28 · Overload > 1,28, parameter bisa diubah); kirim ke Leader → review; ekspor ke form HR **Task Individu per Function** (.xlsx per orang, ZIP semua + rekap).
- **Baru**: **Yang baru & pengumuman** — daftar pembaruan di `backend/changelog.py` (tambah entri setiap ada perubahan fitur) muncul sekali setelah anggota masuk, bisa dibaca lagi di Panduan → Yang baru; Leader/Manager menulis pengumuman dari Panel. **Panduan** interaktif (Mulai dengan demo animasi, Aturan, Per peran, Tanya jawab).
- **Baru**: **Pengingat push ke HP (Web Push/VAPID, tanpa akun pihak ketiga)** — anggota menekan "Aktifkan pengingat"; pengingat 20.00, pengingat pagi, rekap Leader, dan rekap mingguan dikirim sebagai notifikasi (service worker `frontend/sw.js`, kunci VAPID dibuat otomatis dan disimpan di Settings, atau isi `VAPID_PRIVATE_KEY`/`VAPID_PUBLIC_KEY`/`VAPID_SUBJECT`). Panel menyediakan **pesan siap tempel ke grup WhatsApp** (pengingat, rekap harian, pengingat pagi, rekap mingguan). PWA offline shell.
- Realtime lewat SSE (`/api/events`), bukan polling. Header keamanan (CSP, HSTS, nosniff). Mode "lihat saja" tidak membocorkan isi laporan.

## Jalankan lokal
```bash
pip install -r requirements.txt
USE_MOCK_DB=1 uvicorn backend.server:app --reload --port 8000     # data di ./data/mockdb.json
# impor backup lama (PIN panel bawaan 1234):
python scripts/import_backup.py http://localhost:8000 1234 data/backup.json
pytest -q                 # 15 acceptance test
python scripts/browser_check.py   # Playwright 390/1280 px (perlu server di :8765)
```

## Go-live Railway (sama seperti Expansion Tracker)
1. Push repo ini ke GitHub `handry-crk/DailyTracker` → Railway → New Project → Deploy from GitHub repo.
2. **+ New → Database → MongoDB** → isi `MONGO_URL` (dari plugin), `DB_NAME=crk_daily_tracker`. Tanpa `MONGO_URL` app memakai mock DB dan data hilang saat redeploy.
3. Variables: `SECRET_KEY` (acak panjang), `DEFAULT_PANEL_PIN` (bukan 1234), `PUBLIC_BASE_URL=https://dailytracker.crkgroup.app`, `TZ=Asia/Jakarta`, `RESEND_API_KEY` + `EMAIL_FROM` (atau `SMTP_*`).
4. **Volume** di `/data` (backup JSON). Deploy → cek `/api/health` → `"db":"mongo"`.
5. Buka URL Railway → "Masuk dengan PIN panel" → Panel → Data & log → **Impor backup JSON** (file backup dari app lama). 28 anggota, 415 laporan, blocker, riwayat, pengaturan ikut terbawa; kode activity lanjut dari nomor terakhir.
6. PIN: hash lama ikut diimpor dan dicoba saat masuk. Bila anggota tidak bisa masuk dengan PIN lamanya, Leader klik **Reset PIN** di Panel → anggota masuk dengan PIN baru (PIN yang diketik saat masuk berikutnya menjadi PIN-nya). Alternatif cepat: reset PIN semua anggota sekali di hari pindah.
7. Pindahkan domain: di Cloudflare/Hostinger ubah record `dailytracker` menjadi **CNAME** ke target yang diberikan Railway (Settings → Networking → Custom Domain). App lama biarkan hidup 1 minggu sebagai cadangan, lalu matikan.
8. Panel → Jadwal: cek batas 21.00, pengingat 20.00 / 21.15 / 08.00, rekap mingguan Senin 08.30, email admin. Klik "Rekap ke Leader" sekali untuk memastikan email jalan.

## Struktur
```
backend/   config.py (fungsi, KPI, default) · util.py (WIB, hash, token) · db.py (Mongo/mock) · logic.py (peringkat, tren, beban kerja, grid)
           service.py (aturan bisnis, impor/backup) · jobs.py (pengingat/rekap) · emails.py · server.py (API + static)
frontend/  index.html · app.js · styles.css · logo & ikon PWA
tests/     test_rules.py (15 acceptance test)   scripts/  import_backup.py · browser_check.py
```

## API ringkas
`POST /api/auth/{register|login|panel-login|view}` · `GET /api/state?date=` · `POST /api/reports` · `GET /api/reports?date=` (privileged) · `GET /api/reports/mine?days=` · `GET /api/members/{id}/window?days=3` · `GET /api/ranking?days=` · `GET /api/workload?weeks=` · `GET /api/export?from&to&memberId` · `POST /api/blockers/{id}/{resolve|reopen}` · `POST/DELETE /api/leaves` · `PUT /api/settings` · `PUT /api/members/{id}` (name/role/email/phone/mustReport/active/resetPin) · `POST /api/jobs/{pre|daily|morning|weekly|backup}/run` · `POST /api/reset-scoring` · `GET /api/backup` · `POST /api/import` · `GET/PUT /api/wla/me` · `GET /api/wla/suggest` · `GET /api/wla/summary` · `GET/PUT /api/wla/members/{id}` · `GET /api/wla/export[?memberId]` · `GET /api/events` (SSE) · `GET /api/health`.

## Skor beban kerja
Dasar = kapasitas yang diisi anggota (Longgar 15 · Pas 40 · Padat 65 · Overload 90; 40 bila tidak diisi → ditandai *est.*), ditambah: jam kerja > 8 (maks 15), Delay/Blocked (10), kirim setelah 20.00 (8), volume activity di atas median fungsi (10), rencana besok yang tidak muncul di laporan berikutnya (5), +10 per blocker terbuka > 3 hari (maks 20). Label: < 40 Longgar · 40–60 Seimbang · 61–80 Padat · > 80 Overload. Bobot & ambang bisa diubah lewat `PUT /api/settings {"workload": {...}}`.

## Report Direksi (menu standar crkgroup.app)

Menu **Report Direksi** (hanya Manager dan PIN panel) menyajikan bahan meeting direksi per bulan dalam 6 slide: Ringkasan Periode, Laporan Terisi per Hari, Kepatuhan per Anggota, Kepatuhan per Job Function, Perlu Perhatian, Catatan & Keputusan Meeting. Bisa dicetak ke PDF (A4 landscape, satu slide per halaman).

- Tidak ada rumus baru: kepatuhan dari baris `logic.ranking()` (menu Peringkat), daftar perlu perhatian dari `logic.attention()`.
- Halaman dimuat saat dibuka dan tidak ikut refresh otomatis, supaya catatan yang sedang diketik tidak hilang.
- Catatan meeting tersimpan per bulan di koleksi `direksi_notes`.
- API: `GET /api/direksi/report?month=`, `PUT /api/direksi/notes?month=`, dan `GET /api/public-metrics/direksi?month=` dengan header `X-API-Key` = env `REPORT_HUB_API_KEY` (tanpa env ini endpoint tertutup). Endpoint publik berbentuk standar untuk report.crkgroup.app dan tidak memuat rincian per anggota selain daftar perlu perhatian, isi laporan, atau email.
