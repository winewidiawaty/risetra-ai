# Risetra AI · Tahap 5

Paket Tahap 1–5 untuk Python 3.12. Ekstrak ke folder baru. Gunakan satu proses lokal. Jangan menimpa database dan .env lama. Dependensi baru mencakup NiceGUI. Jika sudah memiliki lingkungan Python dari tahap sebelumnya, instal kembali requirements.txt.

## Menjalankan dashboard

Buka terminal di folder yang berisi main.py. Untuk Windows PowerShell gunakan perintah berikut.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Untuk macOS atau Linux gunakan perintah berikut.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

Buka **http://127.0.0.1:8000/**. Biarkan terminal tetap berjalan. Jika PORT berubah di .env, sesuaikan alamat tersebut. Tekan Ctrl+C untuk menghentikan server. Antarmuka NiceGUI terpasang melalui main.py. Menjalankan app.api saja hanya menyediakan backend.

## Tur singkat

1. Dashboard menampilkan mode gelap secara bawaan. Gunakan ikon matahari atau bulan di kanan atas untuk mengganti tema. Tema dan nama tampilan disimpan di localStorage browser.
2. Untuk demo tanpa kunci di sesi kosong, klik **Lihat simulasi** lalu **Kirim**. Jika sudah ada riwayat, klik **Riset langsung**, pilih **Simulasi** lalu pilih **Riset lengkap** dari pilihan mode. Simulasi menggunakan data contoh. Pilih Riset langsung untuk kembali memakai sumber nyata.
3. Orkestrator AI menampilkan alur agen dan hasil. Persentase merupakan proporsi agen selesai terhadap jumlah agen dalam rencana. Kegagalan atau pembatalan bisa menghasilkan angka di bawah 100%. Mode gelap memakai animasi kanvas yang mengikuti preferensi pengurangan gerakan perangkat. Mode terang memakai bilah progres. NiceGUI membaca perubahan status pekerjaan setiap 250 ms dan menyampaikan pembaruan ke browser melalui WebSocket. API SSE tetap tersedia di konsol sebelumnya.
4. Di Agen AI pilih satu agen untuk menjalankannya secara manual. Gunakan sumber terbaru jika agen memerlukan hasil langkah sebelumnya. Unggahan memerlukan PDF teks. Untuk dokumen baru matikan opsi sumber terbaru.
5. Jelajahi Paper melakukan pencarian langsung. Isi topik dan tahun opsional, pilih jumlah, lalu klik Cari. Filter berdasarkan penyedia setelah hasil tersedia. Simpan paper dari hasil atau detail paper. 
6. Di Pustaka, pilih hingga 10 paper dan tekan Analisis pilihan. Tanpa Gemini, sistem memeriksa DOI dan menampilkan bukti teks. Dengan Gemini, sistem juga mencoba sintesis dan analisis celah. Paper yang disimpan mencakup metadata, abstrak dan cuplikan yang sudah diekstrak, tanpa halaman lengkap PDF.
7. Buka Riwayat untuk melihat hasil dan mengunduh Markdown. Monitor Agen menampilkan status dan log tugas aktif atau terakhir dipilih. Instruksi dan hasil tugas tersimpan di SQLite lokal. Gunakan Pengaturan → Hapus data sesi sebelum menutup tab untuk menghapus riwayat serta pustaka sesi tersebut.
8. Di Pengaturan, isi kolom Gemini API key kemudian pilih Terapkan kunci. Kunci manual berada di memori sesi halaman dan hilang ketika halaman dimuat ulang. Hapus kunci menonaktifkan Gemini. Jika opsi Gemini diaktifkan tanpa kunci manual, sistem memeriksa .env. Instruksi atau cuplikan dapat dikirim ke Google saat fitur ini aktif. Jangan gunakan materi sensitif. Atur GEMINI_MODEL jika model di akun berbeda. Tidak ada kunci atau database yang disertakan dalam paket.

## Jika Gemini gagal saat riset langsung

Batas baca respons Gemini untuk analisis adalah 50 detik. Atur GEMINI_READ_TIMEOUT di .env (10–90 detik), lalu mulai ulang server. Untuk mencoba ulang sintesis saja, pilih Review Writer dan gunakan sumber terbaru dari tugas sebelumnya di tab yang sama.

HTTP 503 menunjukkan layanan atau model sementara tidak tersedia. Aplikasi mencoba ulang sekali setelah 1,5 detik. Review Writer dan Gap Finder dipanggil berurutan dalam satu tugas yang memakai Gemini. Audit dan pembacaan tetap dapat berjalan paralel. Jika 503 berlanjut, atur GEMINI_MODEL ke model teks yang tersedia di akun lalu mulai ulang server. Jika respons terpotong, coba dengan lebih sedikit sumber. Gunakan hasil pencarian terbaru untuk mencoba ulang sintesis tanpa mencari paper lagi.

## Batas penggunaan

- Pengujian responsif menggunakan browser desktop dengan beberapa lebar layar. Server terikat ke loopback, sehingga ponsel lain tidak otomatis bisa mengaksesnya. Aplikasi ini untuk demo lokal dan belum memiliki login publik.
- Status Sistem aktif menunjukkan koneksi aplikasi ke server lokal. Ketersediaan penyedia eksternal diperiksa terpisah.
- Halaman baru memakai Python NiceGUI, CSS lokal, ikon SVG Lucide, Inter dan JavaScript untuk preferensi browser serta animasi orb. Lisensi ikon dan font tersedia di app/ui/assets. Data profil pada tampilan hanya nama lokal.
- Endpoint /info berisi informasi API. /console membuka konsol teknis lama. Pengaturan kunci pada kedua antarmuka terpisah. Riwayat dan sumber sesi menggunakan ID tab yang sama.

## Apa yang berubah di Tahap 4

Konsol /console mengirim tugas latar belakang. Pilih Simulasi dan Riset lengkap untuk melihat 5 agen tanpa kunci. Matikan Gemini untuk uji tanpa permintaan ke Google. Coba Hentikan proses, jalankan lagi, lalu muat ulang saat bekerja. Konsol menyambung kembali ke tugas aktif. Jumlah agen selesai diukur dari eksekusi, bukan perkiraan durasi. Pekerjaan yang sudah dikirim ke penyedia eksternal mungkin tetap memakai kuota setelah pembatalan.

- Tombol Unduh Markdown tersedia setelah tugas berakhir. Mode simulasi ditandai pada laporan. Nomor sitasi mengikuti urutan sumber. Riwayat sesi menampilkan hingga 100 entri terbaru. Membuka entri lama menampilkan hasil dan memungkinkan pengunduhan, tanpa mengganti memori pertanyaan lanjutan.
- Satu sesi dapat memiliki satu tugas aktif. Satu proses menampung 12 tugas termasuk maksimal 3 tugas berjalan. Batas kerja latar belakang dimulai setelah keluar antrean. Tugas dengan Gemini mendapat waktu tambahan agar tiap agen dapat menunggu hasil. Ini pengaturan awal untuk demo lokal. Belum ada autentikasi publik atau manajemen kuota per akun.
- Sumber dan maksimal delapan ringkasan agen terakhir dari hasil sukses atau parsial diserahkan pada agen untuk pertanyaan lanjutan dalam sesi dan mode eksekusi yang sama. Memori ini hilang saat server dimulai ulang. Tidak ada pengiriman otomatis seluruh riwayat ke Gemini.
- Cache pencarian yang berhasil dan respons JSON Gemini disimpan di RAM selama 15 menit. Cache dibedakan berdasarkan sesi, mode eksekusi dan masukan. Cache Gemini juga membedakan model serta kunci. Cache tidak menyimpan kunci mentah. Audit Crossref tetap memeriksa metadata saat dipanggil.
- Jika Gemini mengalami gangguan koneksi atau HTTP 502/503/504, aplikasi mencoba ulang sekali. Kegagalan agen yang dapat dipulihkan mendapat maksimal dua percobaan ulang tambahan per alur. HTTP 429 Gemini tidak otomatis diulang oleh klien Gemini. Hasil parsial dapat dibuka dari riwayat. Tugas yang terputus karena proses server mati ditandai interrupted saat mulai ulang dan harus dikirim kembali secara manual agar kuota tidak terpakai tanpa persetujuan.

### Privasi dan penyimpanan

SQLite menyimpan instruksi, mode, status, log progres, metadata sumber, abstrak, cuplikan dan hasil analisis dari /jobs, termasuk tugas yang gagal atau dibatalkan. File database lokal tidak dienkripsi aplikasi. Kunci dari kolom khusus dan halaman PDF mentah tidak disertakan. Jangan memasukkan rahasia di kolom instruksi. ID sesi berada di sessionStorage tab. Menutup tab atau memilih Sesi baru bisa menghilangkan akses ke sesi lama tanpa menghapus datanya dari SQLite. Gunakan Hapus riwayat sebelum pindah sesi untuk menghapus data sesi di database, dokumen sementara dan memori aplikasi. Hapus kunci secara terpisah. Jalankan dengan satu proses di perangkat tepercaya. Siapa pun yang mengetahui ID sesi dapat membaca riwayatnya.

### API tugas

Kirim payload /orchestrate ke POST /jobs. Gunakan id dan session_id dari respons 202. Sertakan header X-Session-ID berisi session_id untuk operasi berikut.

- GET /jobs/{id}/events mengalirkan SSE. Last-Event-ID melanjutkan dari nomor terakhir.
- GET /jobs/{id} mengambil status atau hasil akhir. POST /jobs/{id}/cancel membatalkan tugas tertunda atau berjalan.
- GET /history dan DELETE /history menampilkan dan menghapus riwayat sesi.
- GET /jobs/{id}/report mengunduh laporan .md.
- HTTP 409 menandakan sesi sibuk atau tugas sudah berakhir. HTTP 429 menandakan kapasitas penuh. Endpoint kompatibilitas /orchestrate tetap menunggu hasil langsung tanpa riwayat SQLite.

## Uji cepat setelah instalasi

Buka http://127.0.0.1:8000/console. Konsol teknis ini menyediakan Riset langsung, Simulasi dan Rencana saja. Simulasi memakai data contoh. Tidak ada penggantian otomatis ke simulasi saat API gagal.

1. Pilih Riset langsung dan Otomatis, biarkan Gemini nonaktif. Ketik “Cari 5 paper tentang machine learning, cek DOI dan bandingkan metode”. Lihat sumber, tautan, status pemeriksaan dan cuplikan. Periksa kembali kutipan pada sumber asli.
2. Coba “Periksa DOI 10.1038/nature12373” atau “Baca PDF https://arxiv.org/pdf/1706.03762”. URL eksternal dibatasi pada ID arXiv modern. Untuk sumber lain, unggah PDF yang boleh digunakan dan ketik “Baca PDF”. Jangan centang penggunaan sumber sebelumnya ketika memasukkan dokumen baru.
3. Pilih Riset lengkap untuk menyusun tinjauan dan mencari celah. Masukkan topik, misalnya artificial intelligence education Indonesia. Isi kolom Gemini API key dan centang Gunakan Gemini. Kolom kosong memakai GEMINI_API_KEY dari .env jika tersedia. Masukkan kunci hanya di konsol lokal. Hapus kunci mengosongkan kolom dan mematikan pilihan. Aplikasi tidak menyimpan kunci yang diketik ke disk.
4. Jika diaktifkan, Gemini dapat menerima instruksi untuk perutean otomatis serta judul dan cuplikan dokumen untuk analisis. Ini dapat memakai kuota. Jangan gunakan dokumen rahasia. Untuk mengganti model sesuai akun, atur GEMINI_MODEL di .env lalu mulai ulang. Kegagalan Gemini tetap menyisakan hasil lokal yang tersedia.
5. Gunakan sumber dari tugas terbaru untuk pertanyaan lanjutan dalam sesi dan jenis eksekusi yang sama. Dalam mode Satu agen, jalankan pencarian dahulu lalu gunakan sumber sebelumnya untuk audit dan pembacaan sebelum memilih penulis atau pencari celah.

## Cara membaca hasil

- Literature Scout menggabungkan metadata OpenAlex, Crossref dan arXiv, menyaring tahun, menghapus judul atau DOI berulang, lalu mengurutkan berdasarkan kata kunci dan ketersediaan bukti. Maksimal 10 publikasi. Hasil dapat mencakup buku dan preprint. Indonesia sebagai kata kunci tidak menjamin lokasi penelitian. Isi kolom topik jika pengenalan kata kunci kurang tepat.
- Citation Auditor membandingkan DOI dan judul dengan Crossref, termasuk toleransi satu tahun dan kecocokan sebagian nama penulis pertama jika tersedia. Untuk PDF, judul dicari pada halaman pertama. doi_found berarti DOI ditemukan tanpa judul pembanding. metadata_match berarti metadata cocok menurut heuristik. mismatch menunjukkan perbedaan. unchecked berarti pemeriksaan belum berhasil. Pemeriksaan ini tidak membuktikan klaim ilmiah.
- Deep Reader mengambil contoh kalimat berdasarkan kata kunci dan mencantumkan halaman PDF atau label abstrak. Cuplikan bisa tidak lengkap. Gemini dapat meringkas cuplikan tersebut. Tidak ada OCR. Batas per unggahan 5 PDF teks tanpa sandi, masing-masing 10 MB dan 150 halaman, 8000 karakter awal per halaman. Hanya unggah PDF tepercaya.
- Review Writer dan Gap Finder memakai cuplikan dari sumber metadata_match. Tinjauan memerlukan satu DOI dan analisis celah memerlukan dua DOI berbeda. Nomor dalam kurung siku mengacu pada daftar sumber. Nomor sumber diperiksa otomatis, dukungan tiap klaim perlu dibaca ulang. Tanpa Gemini hasil sintesis ditandai gagal dan hasil sebelumnya tetap dapat dibaca.
- Kueri dikirim ke layanan pencarian dan DOI ke Crossref. Dokumen dan sumber sesi disimpan sementara di RAM. Akses berakhir setelah 30 menit tanpa pembaruan, pembersihan terjadi saat operasi berikutnya. Mulai ulang server untuk menghapus semuanya. Batas 20 dokumen sementara, 128 sesi hasil. Jangan membuka server ke publik.

## API

POST /orchestrate menerima JSON. Contoh berikut tidak memerlukan kunci.

```json
{"instruction":"Cari paper tentang machine learning, validasi DOI dan bandingkan metode","limit":5,"mode":"auto","execution":"live"}
```

Pilih mode auto, full atau manual dengan agent berupa ID dari /agents. Nilai execution adalah plan (bawaan API), demo atau live. Isi doi dan expected_title untuk membandingkan judul. Untuk unggahan kirim byte PDF lewat POST /documents/{session_id} memakai UUID sesi lalu sertakan session_id dan document_ids pada tugas. Gunakan follow_up untuk mengulang sumber. Status ready menunjukkan modul terpasang, bukan ketersediaan layanan eksternal. Detail hasil tersedia di papers, results dan events.

## Pemeriksaan lokal

- GET /health memeriksa akses tabel. Hasil awal yang benar adalah database ok, registered 5 dan ready 5.
- GET /agents menampilkan nama, ID, kemampuan, dan kesiapan setiap agen.
- POST /contracts/check memeriksa struktur dan ID agen tanpa mengirim tugas ke layanan eksternal. Dari /docs pilih Try it out, tempel JSON di bawah lalu tekan Execute.

```json
{
  "session_id": "36c1b267-efb9-4c7f-b6ca-7d737fc19e92",
  "agent_id": "literature_scout",
  "instruction": "Cari penelitian tentang pendidikan di Indonesia"
}
```

Hasil sukses memuat valid=true, executed=false dan trace_id. SQLite menyimpan metadata pemeriksaan di sessions dan contract_checks. Instruksi dan isi sumber tidak disimpan. ID sesi hanya penanda untuk pengujian lokal. Jangan membuka server ini ke publik karena belum ada autentikasi.

Status 404 berarti ID agen tidak terdaftar, 422 berarti data tidak sesuai skema, 503 berarti database tidak tersedia. Gunakan header X-Request-ID untuk mencari catatan terkait di terminal. Jika port terpakai, atur PORT di .env lalu mulai ulang. Pastikan folder database dapat ditulis.

## Konfigurasi dan pengujian

Salin .env.example menjadi .env bila ingin mengganti pengaturan. Gunakan editor lokal untuk mengisi GEMINI_API_KEY atau OPENALEX_API_KEY bila tersedia. Jangan mengunggah .env, data lokal atau kunci ke repositori. Lokasi default database adalah data/risetra.sqlite3 dan dibuat saat server pertama dijalankan.

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.check_ready
```

Perintah pertama memakai database sementara dan koneksi simulasi. Perintah kedua mengakses Crossref, OpenAlex, arXiv dan daftar model Gemini melalui internet. Gemini dilewati tanpa kunci. Kode keluar 1 berarti setidaknya ada pemeriksaan gagal. Kode 0 masih bisa memuat pemeriksaan yang dilewati. HTTP 429 menunjukkan pembatasan permintaan. Pemeriksaan ini tidak menguji inferensi, sisa kuota, atau kualitas hasil penelitian.

## Menambahkan implementasi agen

1. Deklarasikan ID unik, nama dan kemampuan di registry/agents.yaml. YAML dibaca sebagai data, tanpa memuat kode dinamis.
2. Turunkan BaseAgent di app/agents dan implementasikan run asinkron. Gunakan AgentRequest dan AgentResponse dari app/schemas/agent.py. Pertahankan trace_id dan agent_id.
3. Daftarkan instance dengan registry.register di app/agents/live.py sebelum startup. Registry memeriksa duplikasi, kesiapan dan kecocokan respons. Batas waktu bawaan execute adalah 30 detik.
4. Lihat FixtureAgent di tests/test_foundation.py untuk contoh minimal khusus pengujian.

requirements.in memuat dependensi langsung. requirements.txt mengunci versi yang diuji di Linux dengan Python 3.12 dan menambahkan colorama untuk Windows.
