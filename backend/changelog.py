"""Pembaruan aplikasi yang ditampilkan sekali ke pengguna setelah masuk ("Yang baru").

Setiap perubahan fitur WAJIB ditambah di sini, di urutan paling bawah, dengan id berikutnya.
- id    : angka naik; pengguna melihat entri dengan id di atas yang terakhir ia tandai sudah dibaca (member.changelogSeen).
- kinds : kosong = semua; isi dengan 'member' / 'leader' / 'manager' untuk perubahan yang hanya menyangkut peran tertentu.
- items : kalimat pendek dari sudut pengguna: apa yang berubah dan apa yang perlu ia lakukan.
"""

CHANGELOG = [
    {"id": 1, "date": "2026-12-03", "title": "Daily Tracker pindah ke sistem baru", "kinds": [],
     "items": ["Alamat tetap dailytracker.crkgroup.app; semua laporan, kode activity, dan blocker lama ikut terbawa.",
               "Bila PIN lama ditolak, minta Leader mereset PIN — PIN yang Anda ketik saat masuk berikutnya menjadi PIN baru.",
               "Dashboard kini memperbarui diri secara langsung tanpa perlu refresh."]},
    {"id": 2, "date": "2026-12-03", "title": "Kapasitas dan jam kerja di form laporan", "kinds": [],
     "items": ["Ada 4 tombol beban hari ini (Longgar / Pas / Padat / Overload) dan kolom jam kerja — keduanya opsional.",
               "Ini bukan penilaian kinerja; dipakai untuk mengatur pembagian beban tim di bagian Beban kerja."]},
    {"id": 3, "date": "2026-12-03", "title": "Lihat laporan tim hari sebelumnya", "kinds": ["leader", "manager"],
     "items": ["Di Laporan tim ada tombol Hari ini · H-1 · H-2 · H-3 (hari kerja) dan pemilih tanggal lain.",
               "Klik '3 hari terakhir' pada nama anggota untuk melihat rencana besok vs realisasi (✓/⚠)."]},
    {"id": 4, "date": "2026-12-03", "title": "Beban kerja mingguan", "kinds": [],
     "items": ["Skor 0–100 per minggu dari kapasitas yang Anda isi, jam kerja, Delay/Blocked, jam kirim, dan rencana yang terbawa.",
               "Anggota melihat skornya sendiri; Leader/Manager melihat heatmap tim dan daftar yang perlu perhatian."]},
    {"id": 5, "date": "2026-12-03", "title": "Reset penilaian", "kinds": ["leader", "manager"],
     "items": ["Panel → Reset penilaian: peringkat & kedisiplinan dihitung mulai tanggal yang dipilih; data uji coba bisa dihapus (backup otomatis)."]},
    {"id": 6, "date": "2026-12-03", "title": "WLA untuk HR (Task Individu per Function)", "kinds": [],
     "items": ["Bagian 'WLA HR': isi Process → Activities (deliverable, frekuensi, menit, periode). FTE terhitung otomatis.",
               "Klik 'Saran dari laporan harian' untuk menambahkan activity yang sering Anda laporkan, lalu Simpan → Kirim ke Leader.",
               "Leader mereview dan mengunduh form Excel per orang atau ZIP semua untuk HR."]},
    {"id": 7, "date": "2026-12-03", "title": "Pemberitahuan pembaruan dan Panduan", "kinds": [],
     "items": ["Setiap ada perubahan fitur, ringkasannya muncul sekali setelah Anda masuk; bisa dibaca lagi di Panduan → Yang baru.",
               "Panduan pengisian ada di menu Panduan: langkah mengisi laporan, aturan, dan tanya jawab.",
               "Leader/Manager bisa menulis pengumuman dari Panel; pengumuman muncul sekali di awal setelah masuk."]},

    {"id": 8, "date": "2026-12-03", "title": "Panduan pengisian WLA", "kinds": [],
     "items": ["Panduan → tab WLA HR: arti tiap kolom (Category, Sub Category, Process Description, Activities, Deliverable, Frek, Time, Periode), parameter periode, contoh, cara hitung FTE, dan kesalahan yang sering terjadi.",
               "Tombol 'Cara mengisi' di bagian WLA HR membuka panduan ini. Deadline HR tampil di bagian WLA."]},
    {"id": 9, "date": "2026-12-03", "title": "Navigasi per bagian", "kinds": [],
     "items": ["Dashboard kini menampilkan satu bagian saja; pindah bagian lewat tombol di atas (Isi laporan, Hari ini, Tim, Peringkat, Panduan, dst.), bukan dengan scroll.",
               "Bagian terakhir yang dibuka diingat saat Anda masuk lagi."]},
    {"id": 10, "date": "2026-12-03", "title": "Peringkat yang lebih adil", "kinds": [],
     "items": ["Skor peringkat kini = % terisi yang diredam ke rata-rata tim untuk anggota yang masih sedikit hari dinilainya (redaman hilang setelah 30 hari): yang baru 3 hari tidak langsung 100%, yang lama dengan catatan sempurna tetap 100.",
               "7 hari terakhir berbobot 1,5× supaya perbaikan kebiasaan cepat terlihat; hari pendaftaran tidak dihitung.",
               "Anggota dengan < 10 hari dinilai tampil di blok 'Pendatang baru' dan masuk peringkat otomatis setelah cukup data. Kolom 'hari dinilai' ditampilkan."]},
    {"id": 11, "date": "2026-12-03", "title": "Form WLA lebih jelas", "kinds": [],
     "items": ["Setiap kolom aktivitas kini berlabel: Activity, Deliverable (tersimpan di mana), Frek (kali per periode), Time (menit per 1× kerja), Periode.",
               "Ujung baris menampilkan perkiraan jam per tahun — kalau terlihat mustahil, biasanya Time terisi total, bukan per sekali kerja."]},
    {"id": 12, "date": "2026-12-03", "title": "Pengingat langsung ke HP (tanpa email/WA)", "kinds": [],
     "items": ["Tekan 'Aktifkan pengingat' di bagian Isi laporan: pengingat 20.00 bila belum mengisi dan pengingat pagi muncul sebagai notifikasi HP, walau app tidak dibuka.",
               "Android: langsung di Chrome. iPhone: Bagikan → Tambahkan ke Layar Utama, buka dari ikon itu, lalu aktifkan.",
               "Leader/Manager menerima rekap 21.15 dan rekap mingguan sebagai notifikasi; di Panel ada pesan siap tempel untuk grup WhatsApp."]},
    {"id": 13, "date": "2026-12-03", "title": "Peringatan anggota yang perlu perhatian", "kinds": ["leader", "manager"],
     "items": ["Di Hari ini ada blok 'Perlu perhatian': pengisian < 60% (7/30 hari), ≥ 3 hari kerja berturut tidak lapor, atau tidak membuka app ≥ 5 hari — lengkap dengan kapan terakhir buka dan status pengingat HP.",
               "Peringatan dikirim otomatis ke Leader & Manager tiap hari kerja (bawaan 09.00) lewat notifikasi HP; ambang & jam diatur di Panel. Ada juga pesan WA siap tempel 'Perlu perhatian'.",
               "Panel menampilkan kapan setiap anggota terakhir membuka app."]},
    {"id": 14, "date": "2026-12-03", "title": "WLA vs realisasi", "kinds": ["leader", "manager"],
     "items": ["Rekap WLA kini menyandingkan FTE terencana dengan skor Beban kerja 4 minggu terakhir dari laporan harian, plus kesimpulan: sejalan, daftar WLA kurang lengkap, atau estimasi terlalu besar.",
               "Kolom yang sama ikut di file rekap ZIP untuk HR."]},
    {"id": 15, "date": "2026-12-03", "title": "Panel dirapikan", "kinds": ["leader", "manager"],
     "items": ["Panel kini punya tab: Anggota (tabel ringkas, klik baris untuk mengubah), Jadwal & pengingat, Pesan & kirim, Penilaian, Cuti, Data & log.",
               "Pengaturan dikelompokkan per kartu dengan satu tombol Simpan; tab terakhir yang dibuka diingat."]},
    {"id": 16, "date": "2026-12-03", "title": "Ajukan cuti / izin sendiri", "kinds": [],
     "items": ["Di bagian Isi laporan ada 'Ajukan cuti / izin': pilih tanggal dan jenis (Cuti, Sakit, Izin, Dinas luar). Leader/Manager menyetujui dari Panel → Cuti; Anda dapat notifikasi.",
               "Hari yang disetujui tidak perlu diisi, tidak diingatkan, dan tidak mengurangi skor kedisiplinan. Pengajuan mundur maksimal 3 hari."]},
    {"id": 17, "date": "2026-12-04", "title": "Tampilan HP dirapikan", "kinds": [],
     "items": ["Tabel Peringkat, Perlu perhatian, rekap WLA, dan daftar Anggota kini tampil sebagai kartu per orang di HP — tidak ada lagi kolom sempit yang terpotong."]},
    {"id": 18, "date": "2026-12-04", "title": "Pengingat pribadi saat masuk", "kinds": ["member", "leader"],
     "items": ["Bila tingkat pengisian Anda rendah atau WLA HR belum dikirim, muncul pengingat sekali sehari saat masuk, dengan tombol langsung ke Isi laporan atau WLA.",
               "Di bagian Isi laporan juga ada baris pengingat selama kondisinya masih berlaku."]},
    {"id": 19, "date": "2026-12-05", "title": "Tampilan diselaraskan dengan tone CRK", "kinds": [],
     "items": ["Warna mengikuti pedoman CRK (cream + merah bata), header HP lebih ringkas, baris menu diberi tanda bisa digeser.",
               "Hari ini: pada hari libur tampil 'Bukan hari kerja' tanpa daftar yang ditagih; nama yang belum mengisi baru berwarna merah setelah jam pengingat 20.00.",
               "Mode 'Lihat dashboard saja' kini hanya menampilkan angka tim, tanpa nama anggota. Tren: minggu sebelum fungsi mulai memakai tracker ditandai '–', minggu ini diberi bingkai."]},
    {"id": 20, "date": "2026-12-07", "title": "Akses khusus HR untuk WLA", "kinds": ["leader", "manager"],
     "items": ["Panel → Jadwal & pengingat → Lainnya: atur PIN akses HR. HR masuk dari halaman depan lewat 'Akses HR (WLA)' dan hanya melihat rekap WLA, membuka daftar tugas per orang (baca saja), dan mengunduh Excel/ZIP — tanpa laporan harian, peringkat, atau Panel.",
               "Tombol 'Salin pesan untuk HR' menyiapkan teks undangan; kirim PIN-nya lewat jalur terpisah. Setiap HR masuk dan mengunduh tercatat di riwayat."]},
    {"id": 21, "date": "2026-12-07", "title": "HR bisa mengatur rumus FTE", "kinds": ["leader", "manager"],
     "items": ["Tombol 'Parameter rumus FTE' di WLA HR kini berupa form lengkap (hari/tahun, menit/hari, allowance, batas Underload/Overload, hari per periode, deadline, nama departemen) dan bisa dipakai HR maupun Leader/Manager. Perubahan tercatat di riwayat; ada tombol kembalikan bawaan."]},
]

LATEST = max(c["id"] for c in CHANGELOG)


def for_kind(kind):
    return [c for c in reversed(CHANGELOG) if not c["kinds"] or kind in c["kinds"]]
