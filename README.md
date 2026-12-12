# 🎬 Studio Konten AI

Tim agen AI kecil untuk membuat konten, dari ide sampai video jadi. Tiap "agen" mengerjakan satu tugas:

| Agen | Tugas |
|---|---|
| 💡 Ide | Mencari ide dan hook sesuai niche |
| 🔎 Riset | Menyusun poin riset dan daftar yang harus diverifikasi |
| ✍️ Penulis | Menulis naskah sesuai platform dan durasi |
| 🧹 Editor | Merapikan naskah, memperkuat hook, menandai klaim lemah |
| 📈 SEO | Judul, caption, hashtag, tag, dan ide thumbnail |
| 🎞️ Video | Memecah naskah jadi scene, membuat voice-over, dan merender video MP4 |

Semua hasil bisa diedit sebelum diteruskan. Agen Ide sampai SEO bisa dijalankan sekaligus dengan satu tombol.

## Cara kerja Agen Video

1. Naskah dipecah jadi beberapa scene (narasi yang diucapkan, teks layar, saran visual).
2. Untuk tiap scene, kamu boleh mengunggah **klip video** atau **gambar**. Scene tanpa media otomatis menjadi **slide teks**.
3. Voice-over dibuat per scene dengan Edge TTS (Indonesia, Inggris, Sunda, Jawa), lalu semuanya digabung dan dirender.
   **Subtitle** mengikuti kalimat yang diucapkan: narasi dipecah jadi frasa pendek dan ditampilkan sesuai urutan suara.
   Waktunya diperkirakan dari panjang kalimat, jadi bisa geser sedikit dari ucapan aslinya.
4. Klip video dipotong atau diulang agar pas dengan panjang suara. Suara asli klip dibisukan; yang terdengar hanya voice-over dan musik latar (opsional).

Tips: video pendek (≤90 detik, 720p) paling aman di server gratis Streamlit Cloud.

## File yang harus di-upload

```
app.py
video.py
requirements.txt
packages.txt        # font sistem untuk teks di video
```

## Menjalankan lokal

```bash
pip install -r requirements.txt
export GEMINI_API_KEY="isi-api-key-kamu"
streamlit run app.py
```

## Deploy ke Streamlit Community Cloud

1. Upload semua file di atas ke repo GitHub.
2. Buat app baru di Streamlit Cloud, arahkan ke `app.py`.
3. Di **Settings > Secrets** isi:

```toml
GEMINI_API_KEY = "isi-api-key-kamu"
APP_PASSWORD = "password-rahasia"   # opsional tapi sangat disarankan
GEMINI_MODEL = "gemini-2.5-flash"   # opsional, ganti bila model berubah
BATAS_PANGGILAN = 80                # opsional, batas panggilan AI per sesi
```

Tanpa `APP_PASSWORD`, siapa pun yang tahu URL bisa memakai kuota API key kamu.

## Catatan

- Agen Riset tidak punya akses internet. Cek ulang semua fakta, terutama yang bertanda `[VERIFIKASI]`.
- Video dibuat dari klip/gambar milikmu dan slide teks, bukan dari generator video AI.
- Edge TTS adalah layanan tak resmi, jadi sesekali bisa gagal; aplikasi mencoba ulang 3 kali.
- moviepy dipin ke 1.0.3 (butuh `moviepy.editor`). Bila build gagal di Python terbaru, pilih Python 3.11 atau 3.12 di Advanced settings Streamlit Cloud.
- Nama model Gemini bisa berubah. Bila error "model not found", ganti `GEMINI_MODEL` sesuai dokumentasi Google.
