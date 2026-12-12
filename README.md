# 🎬 Studio Konten AI

Tim agen AI kecil untuk membuat konten. Tiap "agen" mengerjakan satu tugas:

| Agen | Tugas |
|---|---|
| 💡 Ide | Mencari ide dan hook sesuai niche |
| 🔎 Riset | Menyusun poin riset dan daftar yang harus diverifikasi |
| ✍️ Penulis | Menulis naskah sesuai platform dan durasi |
| 🧹 Editor | Merapikan naskah, memperkuat hook, menandai klaim lemah |
| 📈 SEO | Judul, caption, hashtag, tag, dan ide thumbnail |

Semua hasil bisa diedit sebelum diteruskan, atau jalankan semuanya sekaligus dengan satu tombol.

## Menjalankan lokal

```bash
pip install -r requirements.txt
export GEMINI_API_KEY="isi-api-key-kamu"
streamlit run app.py
```

## Deploy ke Streamlit Community Cloud

1. Upload `app.py` dan `requirements.txt` ke repo GitHub.
2. Buat app baru di Streamlit Cloud, arahkan ke `app.py`.
3. Di **Settings > Secrets** isi:

```toml
GEMINI_API_KEY = "isi-api-key-kamu"
APP_PASSWORD = "password-rahasia"   # opsional tapi sangat disarankan
GEMINI_MODEL = "gemini-2.5-flash"    # opsional, ganti bila model berubah
BATAS_PANGGILAN = 80                # opsional, batas panggilan AI per sesi
```

Tanpa `APP_PASSWORD`, siapa pun yang tahu URL bisa memakai kuota API key kamu.

## Catatan

- Agen Riset tidak punya akses internet. Cek ulang semua fakta, terutama yang bertanda `[VERIFIKASI]`.
- Aplikasi ini hanya membuat teks (naskah, caption, ide thumbnail), bukan gambar atau video.
- Nama model Gemini bisa berubah. Bila error "model not found", ganti `GEMINI_MODEL` sesuai dokumentasi Google.
