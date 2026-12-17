# Backup Multi-Folder Proyek ke Google Drive (`odoo-gdrive-backup`)

Layanan backup otomatis berbasis Docker untuk mengompresi beberapa folder proyek (`x`, `y`, `z`, dan seterusnya) menjadi **1 berkas arsip tunggal** (`.tar.gz`), mengirimkannya secara *streaming* langsung ke Google Drive tanpa menyimpan salinan sementara di disk lokal, dan **mengunggah berkas baru terlebih dahulu sebelum menimpa berkas lama** agar backup aman serta tidak menumpuk di Google Drive.

Container juga dilengkapi **Panel Web Ringan** (`http://127.0.0.1:8085`) untuk menghubungkan akun Google Drive langsung dari browser, mengatur jadwal serta tujuan backup, menjalankan backup manual, dan memantau log terakhir.

---

## 1. Gambaran Umum & Alur Kerja Aman (3 Tahap)

Setiap kali dijalankan (sesuai jadwal cron atau pemicu manual), container `backup` melakukan langkah berikut:

1. **Kunci Proses (`flock`) & Cek Sumber**: Memastikan tidak ada dua proses backup berjalan bersamaan, serta memastikan folder proyek yang di-*mount* di `/projects` tidak kosong (melindungi backup lama agar tidak tertimpa arsip kosong).
2. **Tahap 1: Kompresi & Unggah ke Nama Sementara**: Mengalirkan hasil kompresi `tar | gzip` langsung ke `rclone rcat` menuju nama sementara `<nama>.uploading-<TIMESTAMP>.tar.gz` di Google Drive. Selama proses unggah berlangsung, berkas utama (`projects-backup.tar.gz`) **tidak disentuh sama sekali**.
3. **Tahap 2: Verifikasi Ukuran Byte**: Mengecek ukuran berkas sementara yang sudah masuk di Google Drive (`rclone lsf --format "s"`) dan memastikannya **sama persis** dengan jumlah byte yang dikirim. Jika unggah gagal atau terputus di tengah jalan, berkas `.uploading-*` otomatis dihapus dan berkas lama di Google Drive tetap utuh.
4. **Tahap 3: Timpa Berkas Lama**: Setelah verifikasi lulus 100%, skrip menjalankan `rclone moveto` di sisi Google Drive untuk menggantikan `projects-backup.tar.gz` lama dengan berkas baru. Opsi `RCLONE_DRIVE_USE_TRASH=false` diaktifkan secara bawaan agar berkas lama tidak menumpuk di Sampah (*Trash*) Google Drive.

### 4 Lapisan Pengaman Beban Server
Agar proses backup tidak mengganggu aplikasi utama (seperti SIMRS/Odoo atau database) di server yang sama:
1. **Prioritas CPU & Disk I/O Terendah**: `tar`, `gzip`, dan `rclone` dijalankan dengan `nice -n 19` serta `ionice -c 2 -n 7`, sehingga otomatis mengalah setiap kali aplikasi utama membutuhkan CPU atau baca/tulis disk.
2. **Kompresi Ringan (`GZIP_LEVEL=1`)**: Menggunakan level kompresi paling ringan (menghemat sekitar 70% beban CPU dibanding bawaan `gzip -6`).
3. **Pembatas Aliran Jaringan (`BWLIMIT=10M`) & Buffer Kecil**: Mengatur kecepatan unggah maksimal (bawaan `10M` = 10 MiB/s) dengan `--transfers 1`, `--buffer-size 8M`, dan `--drive-chunk-size 16M`. Karena alurnya berupa *streaming pipe*, pembatasan kecepatan unggah otomatis menahan laju baca disk `tar` dan kerja CPU `gzip`.
4. **Batas Keras Container Docker**: Container dibatasi maksimal `0.50` CPU (`BACKUP_CPU_LIMIT`), `256M` RAM (`BACKUP_MEM_LIMIT`), dan `cpu_shares: 128`.

### Daftar Berkas Utama

| Berkas | Fungsi |
| :--- | :--- |
| `Dockerfile` | Image ringan *multi-stage* (`rclone:1.69.1` + `alpine:3.21` + `python3` + `supercronic` + `tar`), berjalan sebagai pengguna *non-root* (`backup`). |
| `entrypoint.sh` | Menjalankan penjadwal `supercronic -inotify` bersama Panel Web di port `8085` (atau mode `--now` / `--dry-run`). |
| `backup-projects.sh` | Skrip inti pengemasan seluruh folder `/projects/*`, unggah *streaming*, verifikasi ukuran byte, dan penimpaan aman. |
| `web/server.py` & `web/static/` | Backend Python stdlib, jembatan OAuth `rclone authorize`, serta antarmuka Web kontrol backup. |
| `compose.yaml` | Konfigurasi uji coba lokal dengan 3 folder contoh (`projek-x`, `projek-y`, `projek-z`). |
| `compose.prod.example.yaml` | Templat pemasangan di server production untuk me-*mount* folder proyek asli. |
| `.env.example` | Templat konfigurasi variabel lingkungan untuk disalin menjadi `.env`. |
| `test-selfcheck.sh` | Skrip uji otomatis *end-to-end* di komputer lokal. |

---

## 2. Uji Coba Lokal (Komputer Ini)

Prasyarat di komputer lokal: **Docker Engine** dan **Docker Compose v2**. Tidak perlu menginstal `rclone` di host.

1. **Jalankan uji mandiri otomatis**:
   ```bash
   cd /home/diablo/AGENT/odoo-gdrive-backup
   ./test-selfcheck.sh
   ```
   Skrip akan menguji penggabungan 3 folder (`projek-x`, `projek-y`, `projek-z`) menjadi 1 file, penimpaan aman tanpa menumpuk, proteksi saat gagal, batas *resource* cgroup, serta API Panel Web.

2. **Buka Panel Web di browser**:
   ```bash
   docker compose up -d backup
   ```
   Buka `http://127.0.0.1:8085`, lalu masuk menggunakan kata sandi bawaan uji coba (`admin1234`, ubah lewat `WEB_PASSWORD` di `.env` sebelum dipakai di server production).

---

## 3. Menyambungkan Akun Google Drive Lewat Panel Web

Panel Web membuat **1 remote** bernama `gdrive` (tipe `drive`) sehingga berkas `projects-backup.tar.gz` langsung terlihat namanya dan dapat langsung diunduh dari antarmuka web Google Drive.

### Cara A: Di Komputer Lokal
1. Buka `http://127.0.0.1:8085` dan masuk dengan `WEB_PASSWORD`.
2. Klik **Sambungkan Google Drive** (pastikan `GOOGLE_CLIENT_ID` dan `GOOGLE_CLIENT_SECRET` sudah diisi di berkas `.env` dan container sudah dijalankan ulang; dialog akan menampilkan status hijau dari `.env`), pilih nama remote (`gdrive`) dan izin akses (`drive.file` disarankan), lalu klik **Buat Tautan Login Google**.
3. Klik **Buka Halaman Login Google**, selesaikan login & izin Google di tab baru, lalu tutup tab Google. Panel akan otomatis menampilkan status tersambung.

### Cara B: Di Server Production (Lewat SSH Tunnel)
Karena Panel Web hanya mengikat `127.0.0.1:8085` dan callback OAuth di `127.0.0.1:53682` demi keamanan, buka SSH tunnel dari komputer Anda:

```bash
ssh -L 8085:127.0.0.1:8085 -L 53682:127.0.0.1:53682 <user>@<ip-server>
```

Lalu buka `http://127.0.0.1:8085` di browser komputer Anda seperti biasa. Apabila SSH hanya meneruskan port `8085` tanpa `53682`, setelah login Google Anda tetap dapat menyalin URL `http://127.0.0.1:53682/?state=...&code=...` dari bilah alamat browser dan menempelkannya di kolom **Tempel URL callback** pada dialog Panel Web.

> [!IMPORTANT]
> Selalu lakukan *bind-mount* pada **direktori** `./config/rclone:/config` (jangan me-*mount* berkas tunggal `rclone.conf`), agar `rclone` dan Panel Web dapat menyimpan `settings.env`, log, serta memperbarui *refresh token* OAuth Google Drive secara atomik tanpa galat `device or resource busy`.

---

## 4. Cara Menambahkan Folder Proyek (`x`, `y`, `z`) & Konfigurasi `.env`

Untuk memilih folder apa saja yang ikut digabung ke dalam `projects-backup.tar.gz`, daftarkan di bagian `volumes:` pada `compose.yaml` dengan target `/projects/<nama-folder>:ro`:

```yaml
    volumes:
      - ./config/rclone:/config
      - /lokasi/asli/folder-x:/projects/folder-x:ro
      - /lokasi/asli/folder-y:/projects/folder-y:ro
      - /lokasi/asli/folder-z:/projects/folder-z:ro
```

### Variabel Lingkungan (`.env`)

| Variabel | Bawaan | Keterangan |
| :--- | :--- | :--- |
| `TZ` | `Asia/Makassar` | Zona waktu untuk jadwal cron dan penamaan timestamp sementara. |
| `CRON_SCHEDULE` | `0 1 * * *` | Jadwal cron `supercronic` (bawaan setiap pukul 01:00 dini hari). |
| `RUN_ON_STARTUP` | `false` | Jika `true`, menjalankan backup satu kali saat container pertama kali menyala. |
| `RCLONE_REMOTE` | `gdrive:backup-server` | *Remote* dan folder tujuan di Google Drive. |
| `ARCHIVE_NAME` | `projects-backup.tar.gz` | Nama berkas arsip tunggal di Google Drive. |
| `RCLONE_DRIVE_USE_TRASH` | `false` | Jika `false`, berkas lama dihapus permanen saat ditimpa agar tidak menumpuk di *Trash*. |
| `EXCLUDE_PATTERNS` | *(kosong)* | Pola pengecualian `tar` dipisah koma, misal `.git,node_modules,__pycache__`. |
| `BACKUP_UID` / `BACKUP_GID` | `1000` | UID/GID container; sesuaikan jika folder proyek di server hanya bisa dibaca UID tertentu. |
| `GZIP_LEVEL` | `1` | Level kompresi `gzip` (`1` = paling ringan CPU, `9` = paling padat). |
| `BWLIMIT` | `10M` | Batas kecepatan unggah (misal `5M`, `10M`, atau `off` untuk tanpa batas). |
| `RCLONE_BUFFER_SIZE` | `8M` | Ukuran buffer memori aliran `rclone` agar pemakaian RAM tetap kecil. |
| `RCLONE_DRIVE_CHUNK_SIZE` | `16M` | Ukuran potongan unggah Google Drive (kelipatan 256 KiB; lebih kecil = RAM lebih hemat). |
| `BACKUP_CPU_LIMIT` | `0.50` | Batas maksimal jatah core CPU untuk container backup. |
| `BACKUP_MEM_LIMIT` | `256M` | Batas maksimal RAM untuk container backup. |
| `WEB_ENABLED` | `true` | Mengaktifkan Panel Web di port `8085` bersama penjadwal cron. |
| `WEB_PORT` | `8085` | Port host loopback (`127.0.0.1`) untuk mengakses Panel Web. |
| `WEB_PASSWORD` | `admin1234` | Kata sandi login Panel Web (wajib diganti di server production). |
| `GOOGLE_CLIENT_ID` | *(kosong)* | Client ID Google Cloud pribadi (dimuat otomatis di dialog OAuth jika diisi di `.env`). |
| `GOOGLE_CLIENT_SECRET` | *(kosong)* | Client Secret Google Cloud pribadi (hanya disimpan di server, tidak dikirim ke browser). |

---

## 5. Pemasangan di Server Production

1. **Salin proyek ke server**:
   ```bash
   scp -r odoo-gdrive-backup <user>@<ip-server>:~/odoo-gdrive-backup
   ```

2. **Siapkan `.env` dan `compose.yaml` di server**:
   ```bash
   cd ~/odoo-gdrive-backup
   cp .env.example .env
   chmod 600 .env
   cp compose.prod.example.yaml compose.yaml
   ```
   Edit `.env` (wajib ubah `WEB_PASSWORD` menjadi kata sandi kuat) serta sesuaikan *path* folder `x`, `y`, `z` di `compose.yaml`.

3. **Jalankan container & sambungkan Google Drive lewat Panel Web**:
   ```bash
   docker compose config --quiet
   docker compose build
   docker compose up -d backup
   ```
   Buka SSH tunnel (`ssh -L 8085:127.0.0.1:8085 -L 53682:127.0.0.1:53682 <user>@<ip-server>`), akses `http://127.0.0.1:8085`, sambungkan Google Drive, lalu klik **Uji Dry-Run** dan **Jalankan Backup Sekarang** untuk memastikan proses berjalan lancar.

---

## 6. Cara Mengunduh & Mengekstrak Backup

Karena berkas disimpan sebagai `.tar.gz` standar, Anda bisa mengunduh `projects-backup.tar.gz` langsung dari web Google Drive atau melalui perintah CLI:

```bash
mkdir -p ./restore-tmp
docker compose run --rm --no-deps -v "$PWD/restore-tmp:/restore" backup \
  rclone copyto "gdrive:backup-server/projects-backup.tar.gz" "/restore/projects-backup.tar.gz" --progress

tar -xzf ./restore-tmp/projects-backup.tar.gz -C ./restore-tmp
```

Di dalam `./restore-tmp/` akan langsung muncul folder `projek-x/`, `projek-y/`, dan `projek-z/`.

---

## 7. Catatan Penting & Pemecahan Masalah

- **`Error 403: rate_limit_exceeded` saat login Google**: Batas login harian Client ID publik bawaan `rclone` sedang penuh. Buat Client ID & Client Secret pribadi gratis di `console.cloud.google.com` (aktifkan **Google Drive API**, atur *OAuth consent screen* ke *External / Testing* dan tambahkan email Gmail Anda sebagai **Test users**, buat kredensial tipe **Desktop app**), lalu masukkan ke kolom **Google Client ID Pribadi** dan **Google Client Secret Pribadi** di dialog Panel Web.
- **Folder database aktif**: Hindari mem-backup folder data mentah database yang sedang menyala (seperti `postgresql/data`) secara langsung karena berisiko tidak konsisten. Gunakan `pg_dump` ke dalam salah satu folder proyek sebelum jadwal backup, atau kecualikan folder data mentah tersebut lewat `EXCLUDE_PATTERNS`.
- **`Permission denied` saat membaca `/projects/*`**: Cek pemilik folder di server (`stat -c '%u:%g' <path-folder>`), lalu isi `BACKUP_UID` dan `BACKUP_GID` di `.env` (atau jalankan dengan UID yang sesuai).
- **Gagal unduh paket `apk` saat `docker compose build` di host ber-firewall**: Tambahkan `network: host` di bawah blok `build:` pada `compose.yaml` (atau bangun dengan `docker build --network=host`).
