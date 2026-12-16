"""Studio Konten AI - tim agen AI kecil untuk membuat konten.

Alur: Agen Ide -> Agen Riset -> Agen Penulis -> Agen Editor -> Agen SEO -> Agen Video.
Tiap agen mengerjakan SATU tugas, hasilnya bisa diedit manual sebelum diteruskan ke agen berikutnya.
Agen Video memecah naskah jadi scene, lalu video dirender dari klip/gambar pengguna atau slide teks + voice-over.
"""
import hmac
import json
import os
import re
import shutil
import tempfile
import time
import uuid

import streamlit as st
from google import genai
from google.genai import types

import video as vid

st.set_page_config(page_title="Studio Konten AI", page_icon="🎬", layout="wide")


# ----------------------------------------------------------------------------
# KONFIGURASI (dari Streamlit Secrets atau environment variable)
# ----------------------------------------------------------------------------
def secret(nama, default=None):
    try:
        return st.secrets[nama]
    except Exception:
        return os.environ.get(nama, default)


MODEL = secret("GEMINI_MODEL", "gemini-3.5-flash-lite")  # ganti lewat secrets bila model berubah
BATAS_PANGGILAN = int(secret("BATAS_PANGGILAN", 80))  # batas panggilan AI per sesi (lindungi kuota)
TIMEOUT_MS = 90_000
KATA_PER_DETIK = 2.3  # perkiraan kecepatan bicara Bahasa Indonesia

PLATFORM = {
    "TikTok / Reels / YouTube Shorts": {
        "durasi": (15, 90, 45),
        "format": "Video vertikal pendek. Hook kuat di 3 detik pertama, kalimat pendek, satu pesan utama, "
                  "akhiri dengan CTA singkat. Beri petunjuk visual dalam kurung siku, mis. [close-up produk].",
    },
    "YouTube (video panjang)": {
        "durasi": (180, 900, 480),
        "format": "Video panjang. Struktur: hook, preview isi, beberapa bagian bernomor, rangkuman, CTA. "
                  "Beri petunjuk visual dalam kurung siku dan tanda bagian untuk chapters.",
    },
    "Carousel Instagram": {
        "durasi": None,
        "format": "Carousel 7-10 slide. Format per slide: 'Slide N: <judul pendek> | <isi maks 25 kata>'. "
                  "Slide 1 = hook, slide terakhir = CTA.",
    },
}
GAYA = ["Santai / conversational", "Energetik", "Edukatif / jelas", "Storytelling", "Lucu / sarkas",
        "Tegas / profesional", "Misterius / suspense"]
BAHASA = ["Bahasa Indonesia", "Bahasa Inggris", "Bahasa Sunda", "Bahasa Jawa"]

NICHE_LAIN = "✍️ Lainnya (tulis sendiri)"
NICHE = [
    "Kuliner / Resep Masakan",
    "Review Makanan & Street Food",
    "Travel / Wisata",
    "Gadget & Teknologi",
    "Gaming",
    "Otomotif (Mobil / Motor)",
    "Diecast / Mainan Koleksi",
    "Edukasi / Tips Belajar",
    "Karier & Pengembangan Diri",
    "Keuangan Pribadi / Investasi",
    "Bisnis / UMKM / Jualan Online",
    "Kesehatan & Kebugaran",
    "Olahraga",
    "Fashion / OOTD",
    "Beauty / Skincare / Makeup",
    "Parenting / Keluarga",
    "Properti / Interior / Home Decor",
    "DIY / Kerajinan / Tutorial",
    "Hewan Peliharaan",
    "Motivasi / Self-improvement",
    "Film / Series / Hiburan",
    "Musik",
    "Sains / Fakta Unik",
    "Sejarah / Budaya",
    "Komedi / Humor",
    "Vlog Harian / Lifestyle",
    NICHE_LAIN,
]

AGEN = [
    ("ide", "💡", "Agen Ide", "Mencari ide dan hook"),
    ("riset", "🔎", "Agen Riset", "Menyusun poin riset"),
    ("naskah", "✍️", "Agen Penulis", "Menulis naskah"),
    ("editor", "🧹", "Agen Editor", "Merapikan dan memeriksa"),
    ("seo", "📈", "Agen SEO", "Judul, caption, hashtag"),
    ("video", "🎞️", "Agen Video", "Scene, suara, dan render video"),
]

# jumlah scene (min, maks) hasil pemecahan naskah per platform
SCENE_RANGE = {
    "TikTok / Reels / YouTube Shorts": (4, 8),
    "YouTube (video panjang)": (8, 12),
    "Carousel Instagram": (6, 10),
}
FORMAT_BAWAAN = {  # format video yang disarankan per platform
    "TikTok / Reels / YouTube Shorts": 0,
    "YouTube (video panjang)": 1,
    "Carousel Instagram": 2,
}


# ----------------------------------------------------------------------------
# GERBANG PASSWORD (aktif bila APP_PASSWORD diisi di secrets)
# ----------------------------------------------------------------------------
def gerbang():
    sandi = secret("APP_PASSWORD")
    if not sandi or st.session_state.get("lolos"):
        return
    st.title("🎬 Studio Konten AI")
    masuk = st.text_input("Password", type="password")
    if masuk:
        if hmac.compare_digest(str(masuk), str(sandi)):
            st.session_state.lolos = True
            st.rerun()
        else:
            st.error("Password salah.")
    st.stop()


gerbang()

API_KEY = secret("GEMINI_API_KEY")
if not API_KEY:
    st.error("❌ GEMINI_API_KEY belum diisi. Tambahkan di Settings > Secrets (Streamlit Cloud) "
             "atau sebagai environment variable.")
    st.stop()


@st.cache_resource
def klien():
    return genai.Client(api_key=API_KEY, http_options=types.HttpOptions(timeout=TIMEOUT_MS))


# ----------------------------------------------------------------------------
# PEMANGGIL AI (retry, batas per sesi, parsing JSON aman)
# ----------------------------------------------------------------------------
def panggil(prompt, json_mode=False, suhu=0.8, coba=3):
    s = st.session_state
    if s.get("n_panggilan", 0) >= BATAS_PANGGILAN:
        raise RuntimeError("Batas panggilan AI untuk sesi ini sudah tercapai. Muat ulang halaman untuk mulai lagi.")
    s.n_panggilan = s.get("n_panggilan", 0) + 1
    cfg = types.GenerateContentConfig(
        temperature=suhu, response_mime_type="application/json" if json_mode else None)
    err = None
    for i in range(coba):
        try:
            resp = klien().models.generate_content(model=MODEL, contents=prompt, config=cfg)
            if resp.text:
                return resp.text.strip()
            err = RuntimeError("AI mengembalikan jawaban kosong (mungkin diblokir filter keamanan).")
        except Exception as e:  # jaringan, kuota, timeout
            err = e
        time.sleep(2 ** i)
    raise RuntimeError(f"Gagal memanggil AI setelah {coba} percobaan: {err}")


def parse_json(teks):
    teks = re.sub(r"^```(?:json)?\s*|\s*```$", "", teks.strip())
    return json.loads(teks)


# ----------------------------------------------------------------------------
# KONTEKS BERSAMA
# ----------------------------------------------------------------------------
def blok_konteks(c):
    return (f"Niche: {c['niche']}\nPlatform: {c['platform']}\nAudiens: {c['audiens'] or 'umum'}\n"
            f"Bahasa: {c['bahasa']}\nGaya bicara: {c['gaya']}\n"
            f"Info/batasan dari pemilik konten: {c['info'] or '-'}")


ATURAN_JUJUR = ("Aturan: jangan mengarang fakta, angka, nama merek, harga, kutipan, atau klaim kesehatan/keuangan. "
                "Bila tidak yakin, tulis secara umum atau tandai [VERIFIKASI].")


def target_kata(c):
    if c["durasi"] is None:
        return None
    return int(c["durasi"] * KATA_PER_DETIK)


# ----------------------------------------------------------------------------
# AGEN
# ----------------------------------------------------------------------------
def agen_ide(c, n):
    prompt = f"""Kamu adalah Agen Ide, spesialis ide konten yang tajam dan tidak klise.
{blok_konteks(c)}

Buat {n} ide konten yang berbeda sudut pandangnya. Tiap ide harus bisa dibuat tanpa produksi mewah.
{ATURAN_JUJUR}
Keluarkan HANYA JSON array: [{{"judul": "...", "hook": "kalimat pembuka yang bikin berhenti scroll", "sudut": "alasan ide ini menarik, 1 kalimat"}}]"""
    data = parse_json(panggil(prompt, json_mode=True, suhu=1.0))
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    hasil = []
    for x in data:
        if isinstance(x, dict) and str(x.get("judul", "")).strip():
            hasil.append({k: str(x.get(k, "")).strip() for k in ("judul", "hook", "sudut")})
    if not hasil:
        raise RuntimeError("Agen Ide tidak menghasilkan ide yang bisa dibaca. Coba lagi.")
    return hasil


def agen_riset(c, ide):
    prompt = f"""Kamu adalah Agen Riset. Kamu TIDAK punya akses internet; kamu bekerja dari pengetahuan umum.
{blok_konteks(c)}

Ide konten: {ide}

Susun bahan riset ringkas dalam Bahasa Indonesia dengan bagian:
1. Poin kunci (5-8 poin, tiap poin 1-2 kalimat)
2. Sudut pandang atau kesalahpahaman umum yang bisa dibahas
3. Contoh/analogi yang mudah dipahami audiens
4. Daftar hal yang WAJIB diverifikasi pemilik konten sebelum tayang (angka, tanggal, nama, klaim)
{ATURAN_JUJUR}"""
    return panggil(prompt, suhu=0.5)


def agen_naskah(c, ide, riset):
    kata = target_kata(c)
    panjang = (f"Target sekitar {c['durasi']} detik, maksimal {kata} kata narasi (jangan hitung petunjuk visual)."
               if kata else "Ikuti format carousel.")
    prompt = f"""Kamu adalah Agen Penulis, penulis naskah konten yang hidup dan to the point.
{blok_konteks(c)}

Ide: {ide}
Bahan riset:
{riset or '(belum ada riset, gunakan pengetahuan umum dan tandai [VERIFIKASI] bila ragu)'}

Format platform: {PLATFORM[c['platform']]['format']}
{panjang}
{ATURAN_JUJUR}
Keluarkan HANYA naskahnya, tanpa pengantar atau penjelasan."""
    return panggil(prompt, suhu=0.9)


def agen_editor(c, naskah):
    kata = target_kata(c)
    batas = f"Pastikan narasi tidak lebih dari {kata} kata." if kata else ""
    prompt = f"""Kamu adalah Agen Editor yang teliti. Periksa dan rapikan naskah berikut.
{blok_konteks(c)}

Naskah:
{naskah}

Tugas: (1) perkuat hook, (2) buang kata pengisi dan pengulangan, (3) pastikan alur jelas, (4) tandai klaim yang
tidak didukung dengan [VERIFIKASI], (5) pertahankan gaya bicara. {batas}
Keluarkan HANYA JSON: {{"naskah_final": "...", "catatan": ["perubahan atau peringatan penting, singkat"]}}"""
    data = parse_json(panggil(prompt, json_mode=True, suhu=0.4))
    if not isinstance(data, dict) or not str(data.get("naskah_final", "")).strip():
        raise RuntimeError("Agen Editor tidak mengembalikan naskah. Coba lagi.")
    catatan = [str(x).strip() for x in (data.get("catatan") or []) if str(x).strip()]
    return str(data["naskah_final"]).strip(), catatan


def rapikan_tag(tags, batas=480):
    hasil, total, lihat = [], 0, set()
    for t in tags:
        t = str(t).strip().lstrip("#").replace(",", " ")
        if not t or t.lower() in lihat:
            continue
        tambah = len(t) + (2 if hasil else 0)
        if total + tambah > batas:
            break
        hasil.append(t)
        lihat.add(t.lower())
        total += tambah
    return hasil


def agen_seo(c, naskah):
    prompt = f"""Kamu adalah Agen SEO untuk platform sosial dan YouTube.
{blok_konteks(c)}

Naskah final:
{naskah}

Buat paket publikasi. Jangan mengarang klaim yang tidak ada di naskah. Judul maksimal 70 karakter.
Keluarkan HANYA JSON:
{{"judul": ["3 pilihan, beda gaya"], "caption": "caption siap pakai dengan CTA", "hashtag": ["#..."],
  "tag": ["10-20 kata kunci"], "teks_thumbnail": "2-4 kata", "visual_thumbnail": "deskripsi gambar thumbnail yang cocok"}}"""
    d = parse_json(panggil(prompt, json_mode=True, suhu=0.7))
    if not isinstance(d, dict):
        raise RuntimeError("Agen SEO tidak mengembalikan data yang bisa dibaca. Coba lagi.")
    return {
        "judul": [str(x).strip() for x in d.get("judul", []) if str(x).strip()],
        "caption": str(d.get("caption", "")).strip(),
        "hashtag": ["#" + str(h).strip().lstrip("#").replace(" ", "") for h in d.get("hashtag", []) if str(h).strip()],
        "tag": rapikan_tag(d.get("tag", [])),
        "teks_thumbnail": str(d.get("teks_thumbnail", "")).strip(),
        "visual_thumbnail": str(d.get("visual_thumbnail", "")).strip(),
    }


def agen_video(c, naskah, n_min, n_max):
    """Agen Video: memecah naskah jadi scene (narasi yang diucapkan, teks layar, saran visual)."""
    prompt = f"""Kamu adalah Agen Video, sutradara yang memecah naskah menjadi scene video.
{blok_konteks(c)}

Naskah final:
{naskah}

Pecah menjadi {n_min}-{n_max} scene berurutan. Tiap scene berisi:
- "narasi": kalimat yang DIUCAPKAN saja (voice-over), maksimal 45 kata. Tanpa petunjuk visual dalam kurung
  siku, tanpa label seperti "Slide 1:". Pertahankan isi dan bahasa naskah; jangan menambah fakta baru.
- "teks_layar": teks pendek 2-6 kata yang tampil di layar.
- "saran_visual": 1 kalimat saran klip/gambar yang cocok untuk scene itu.
Keluarkan HANYA JSON: {{"scenes": [{{"narasi": "...", "teks_layar": "...", "saran_visual": "..."}}]}}"""
    data = parse_json(panggil(prompt, json_mode=True, suhu=0.5))
    if isinstance(data, dict):
        data = data.get("scenes") or next((v for v in data.values() if isinstance(v, list)), [])
    hasil = []
    for x in data if isinstance(data, list) else []:
        if not isinstance(x, dict):
            continue
        narasi = re.sub(r"\[[^\]]*\]", " ", str(x.get("narasi", "")))
        narasi = " ".join(narasi.split())
        if narasi:
            hasil.append({"narasi": narasi,
                          "teks_layar": " ".join(str(x.get("teks_layar", "")).split()),
                          "saran_visual": " ".join(str(x.get("saran_visual", "")).split())})
    if not hasil:
        raise RuntimeError("Agen Video tidak menghasilkan scene yang bisa dibaca. Coba lagi.")
    return hasil[:12]


# ----------------------------------------------------------------------------
# STATE & PIPELINE
# ----------------------------------------------------------------------------
S = st.session_state


def folder_kerja():
    """Folder sementara per sesi untuk file media dan hasil render."""
    if "workdir" not in S or not os.path.isdir(S.workdir):
        S.workdir = tempfile.mkdtemp(prefix="studio_")
    return S.workdir


def simpan_upload(up, nama):
    ext = os.path.splitext(up.name)[1].lower() or ".bin"
    path = os.path.join(folder_kerja(), f"{nama}_{uuid.uuid4().hex[:6]}{ext}")
    with open(path, "wb") as f:
        f.write(up.getbuffer())
    return path


def ide_terpilih():
    manual = (S.get("ide_manual") or "").strip()
    if manual:
        return manual
    daftar = S.get("ide_list") or []
    idx = S.get("ide_idx", 0)
    if daftar and 0 <= idx < len(daftar):
        d = daftar[idx]
        return f"{d['judul']} - hook: {d['hook']} - sudut: {d['sudut']}"
    return ""


def jalankan_semua(c):
    ide = ide_terpilih()
    if not ide:
        raise RuntimeError("Pilih satu ide atau tulis ide manual dulu.")
    with st.status("Para agen sedang bekerja...", expanded=True) as status:
        st.write("🔎 Agen Riset menyusun bahan...")
        S.riset = agen_riset(c, ide)
        st.write("✍️ Agen Penulis menulis naskah...")
        S.naskah = agen_naskah(c, ide, S.riset)
        st.write("🧹 Agen Editor merapikan...")
        S.naskah_final, S.catatan = agen_editor(c, S.naskah)
        st.write("📈 Agen SEO menyiapkan paket publikasi...")
        S.seo = agen_seo(c, S.naskah_final)
        status.update(label="✅ Semua agen selesai", state="complete")


def aman(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        st.error(f"Gagal: {e}")
        return None


def ekspor_md(c):
    s = S.get("seo") or {}
    bagian = [f"# Paket Konten - {c['niche']} ({c['platform']})", f"## Ide\n{ide_terpilih()}"]
    if S.get("riset"):
        bagian.append("## Bahan riset\n" + S.riset)
    if S.get("naskah_final") or S.get("naskah"):
        bagian.append("## Naskah final\n" + (S.get("naskah_final") or S.get("naskah")))
    if S.get("catatan"):
        bagian.append("## Catatan editor\n" + "\n".join(f"- {x}" for x in S.catatan))
    if s:
        bagian.append("## Judul\n" + "\n".join(f"- {x}" for x in s.get("judul", [])))
        bagian.append("## Caption\n" + s.get("caption", ""))
        bagian.append("## Hashtag\n" + " ".join(s.get("hashtag", [])))
        bagian.append("## Tag\n" + ", ".join(s.get("tag", [])))
        bagian.append(f"## Thumbnail\nTeks: {s.get('teks_thumbnail', '')}\nVisual: {s.get('visual_thumbnail', '')}")
    return "\n\n".join(bagian) + "\n"


# ----------------------------------------------------------------------------
# UI
# ----------------------------------------------------------------------------
st.title("🎬 Studio Konten AI")
st.caption("Tim agen AI untuk konten: tiap agen mengerjakan satu tugas, kamu yang mengarahkan. "
           "Semua hasil bisa diedit sebelum diteruskan.")

with st.sidebar:
    st.header("⚙️ Pengaturan")
    niche_pilih = st.selectbox("Niche / topik channel", NICHE, index=None,
                               placeholder="Pilih niche channel kamu...")
    if niche_pilih == NICHE_LAIN:
        niche = st.text_input("Tulis niche kamu", placeholder="mis. review skincare untuk remaja, tips kucing")
    else:
        niche = niche_pilih or ""
    spesifik = st.text_input("Fokus lebih spesifik (opsional)",
                             placeholder="mis. Hot Wheels 1:64, masakan Sunda, HP di bawah 3 juta")
    if spesifik.strip() and niche.strip():
        niche = f"{niche.strip()} - fokus: {spesifik.strip()}"
    platform = st.selectbox("Platform", list(PLATFORM))
    rentang = PLATFORM[platform]["durasi"]
    durasi = st.slider("Durasi target (detik)", rentang[0], rentang[1], rentang[2], step=5) if rentang else None
    bahasa = st.selectbox("Bahasa", BAHASA)
    gaya = st.selectbox("Gaya bicara", GAYA)
    audiens = st.text_input("Audiens (opsional)", placeholder="mis. kolektor pemula, ibu rumah tangga")
    info = st.text_area("Info / batasan (opsional)", placeholder="Fakta yang pasti benar, kata yang dihindari, "
                                                                  "nama channel, dll.", height=90)
    st.divider()
    st.caption(f"Model: `{MODEL}` · Panggilan AI sesi ini: {S.get('n_panggilan', 0)}/{BATAS_PANGGILAN}")

cfg = {"niche": niche.strip(), "platform": platform, "durasi": durasi, "bahasa": bahasa, "gaya": gaya,
       "audiens": audiens.strip(), "info": info.strip()}

if not cfg["niche"]:
    st.info("Isi **Niche / topik channel** di sidebar untuk mulai.")
    st.stop()

tab_ide, tab_riset, tab_naskah, tab_editor, tab_seo, tab_video = st.tabs([f"{e} {n}" for _, e, n, _ in AGEN])

# ---- 1. IDE ----
with tab_ide:
    c1, c2 = st.columns([1, 3])
    with c1:
        n_ide = st.number_input("Jumlah ide", 3, 12, 6)
        if st.button("💡 Cari ide", use_container_width=True, type="primary"):
            with st.spinner("Agen Ide bekerja..."):
                hasil = aman(agen_ide, cfg, int(n_ide))
            if hasil:
                S.ide_list = hasil
                S.ide_idx = 0
                S.ide_manual = ""
    with c2:
        daftar = S.get("ide_list") or []
        if daftar:
            st.radio("Pilih satu ide:", range(len(daftar)), key="ide_idx",
                     format_func=lambda i: f"{daftar[i]['judul']}  —  “{daftar[i]['hook']}”")
            idx = S.get("ide_idx", 0)
            if 0 <= idx < len(daftar):
                st.caption(f"Sudut: {daftar[idx]['sudut']}")
        st.text_input("…atau tulis ide sendiri (menimpa pilihan di atas):", key="ide_manual")

    if ide_terpilih():
        st.success(f"Ide aktif: {ide_terpilih()}")
        if st.button("🚀 Jalankan semua agen (Riset → Naskah → Editor → SEO)", use_container_width=True):
            try:
                jalankan_semua(cfg)
            except Exception as e:
                st.error(f"Gagal: {e}")

# ---- 2. RISET ----
with tab_riset:
    if st.button("🔎 Jalankan Agen Riset", disabled=not ide_terpilih()):
        with st.spinner("Agen Riset bekerja..."):
            hasil = aman(agen_riset, cfg, ide_terpilih())
        if hasil:
            S.riset = hasil
    st.caption("Agen Riset tidak punya akses internet. Semua poin, terutama yang bertanda [VERIFIKASI], "
               "harus kamu cek sendiri.")
    st.text_area("Bahan riset (bisa diedit)", key="riset", height=360)

# ---- 3. NASKAH ----
with tab_naskah:
    if st.button("✍️ Jalankan Agen Penulis", disabled=not ide_terpilih()):
        with st.spinner("Agen Penulis bekerja..."):
            hasil = aman(agen_naskah, cfg, ide_terpilih(), S.get("riset", ""))
        if hasil:
            S.naskah = hasil
    st.text_area("Naskah (bisa diedit)", key="naskah", height=360)
    if S.get("naskah"):
        st.caption(f"{len(S.naskah.split())} kata"
                   + (f" · target maks ±{target_kata(cfg)} kata narasi" if target_kata(cfg) else ""))

# ---- 4. EDITOR ----
with tab_editor:
    if st.button("🧹 Jalankan Agen Editor", disabled=not S.get("naskah")):
        with st.spinner("Agen Editor bekerja..."):
            hasil = aman(agen_editor, cfg, S.naskah)
        if hasil:
            S.naskah_final, S.catatan = hasil
    if S.get("catatan"):
        st.markdown("**Catatan editor**")
        for x in S.catatan:
            st.markdown(f"- {x}")
    st.text_area("Naskah final (bisa diedit)", key="naskah_final", height=360)

# ---- 5. SEO & EKSPOR ----
with tab_seo:
    sumber = S.get("naskah_final") or S.get("naskah")
    if st.button("📈 Jalankan Agen SEO", disabled=not sumber):
        with st.spinner("Agen SEO bekerja..."):
            hasil = aman(agen_seo, cfg, sumber)
        if hasil:
            S.seo = hasil
    seo = S.get("seo")
    if seo:
        st.markdown("**Pilihan judul**")
        for j in seo["judul"]:
            st.code(j, language=None)
            st.caption(f"{len(j)} karakter")
        st.markdown("**Caption**")
        st.code(seo["caption"], language=None)
        st.markdown("**Hashtag**")
        st.code(" ".join(seo["hashtag"]), language=None)
        st.markdown(f"**Tag** ({len(', '.join(seo['tag']))} karakter)")
        st.code(", ".join(seo["tag"]), language=None)
        st.markdown("**Ide thumbnail**")
        st.write(f"Teks: **{seo['teks_thumbnail']}**")
        st.write(f"Visual: {seo['visual_thumbnail']}")
    if ide_terpilih():
        st.download_button("📄 Unduh semua hasil (.md)", data=ekspor_md(cfg), file_name="Paket_Konten.md",
                           mime="text/markdown", use_container_width=True)

# ---- 6. VIDEO ----
with tab_video:
    sumber_video = S.get("naskah_final") or S.get("naskah")
    kurang = vid.cek_paket()
    if kurang:
        st.error("Paket video belum terpasang: " + ", ".join(kurang) + ". Tambahkan ke requirements.txt "
                 "lalu deploy ulang. Memecah scene tetap bisa dicoba, tetapi tombol Buat Video nonaktif.")
    st.caption("Alur: pecah naskah jadi scene → (opsional) unggah klip video/gambar tiap scene → buat video. "
               "Scene tanpa media otomatis menjadi slide teks. Suara asli klip dibisukan; yang terdengar "
               "hanya voice-over (dan musik latar bila ada).")

    if st.button("🎞️ Jalankan Agen Video: pecah naskah jadi scene", disabled=not sumber_video):
        with st.spinner("Agen Video memecah naskah..."):
            hasil = aman(agen_video, cfg, sumber_video, *SCENE_RANGE[platform])
        if hasil:
            S.scenes = hasil
            S.scene_ver = S.get("scene_ver", 0) + 1  # key widget baru → isi ikut diperbarui
            S.pop("video_hasil", None)
    if not sumber_video:
        st.info("Buat naskah dulu (tab Penulis atau Editor), lalu kembali ke sini.")

    scenes = S.get("scenes")
    if scenes:
        v = S.get("scene_ver", 0)
        st.markdown(f"**{len(scenes)} scene** · edit narasi sesuai kebutuhan (subtitle mengikuti narasi). "
                    "Memecah ulang akan mengosongkan unggahan media.")
        for i, s in enumerate(scenes):
            with st.expander(f"Scene {i + 1}", expanded=i < 2):
                s["narasi"] = st.text_area("Narasi (diucapkan)", s["narasi"], key=f"sc_n_{v}_{i}", height=90)
                s["teks_layar"] = st.text_input("Judul slide (dipakai bila scene tanpa media)", s["teks_layar"],
                                                key=f"sc_t_{v}_{i}")
                if s.get("saran_visual"):
                    st.caption(f"💡 Saran visual: {s['saran_visual']}")
                st.file_uploader("Klip video atau gambar untuk scene ini (opsional)", type=vid.TIPE_UPLOAD,
                                 key=f"sc_m_{v}_{i}")

        st.markdown("**Pengaturan video**")
        p1, p2, p3 = st.columns(3)
        with p1:
            nama_format = st.selectbox("Format", list(vid.FORMAT), index=FORMAT_BAWAAN[platform],
                                       key=f"fmt_{platform}")
            hd = st.checkbox("Resolusi lebih tinggi (1,5x, lebih lambat)", value=False)
        with p2:
            pilihan_suara = vid.VOICE_MAP[bahasa]
            nama_suara = st.selectbox("Suara narator", list(pilihan_suara), key=f"voice_{bahasa}")
            subtitle = st.checkbox("Subtitle sesuai kalimat yang diucapkan", value=True,
                                   help="Narasi dipecah per frasa pendek dan ditampilkan mengikuti suara. "
                                        "Waktunya diperkirakan dari panjang kalimat, jadi bisa geser sedikit.")
        with p3:
            musik_up = st.file_uploader("Musik latar (opsional)", type=vid.TIPE_MUSIK, key="musik_up")
            vol_musik = st.slider("Volume musik", 0.0, 0.5, 0.12, 0.01, disabled=musik_up is None)

        total_kata = sum(len(s["narasi"].split()) for s in scenes)
        st.caption(f"Perkiraan durasi: ±{int(total_kata / KATA_PER_DETIK + 0.35 * len(scenes))} detik. "
                   "Render di server gratis bisa memakan beberapa menit; video pendek (≤90 detik, 720p) "
                   "paling aman.")

        if st.button("🎬 Buat Video", type="primary", use_container_width=True, disabled=bool(kurang)):
            try:
                with st.status("Membuat video...", expanded=True) as status:
                    data_scene = []
                    for i, s in enumerate(scenes):
                        if not s["narasi"].strip():
                            continue
                        up = S.get(f"sc_m_{v}_{i}")
                        data_scene.append({"narasi": s["narasi"].strip(), "teks_layar": s["teks_layar"].strip(),
                                           "media": simpan_upload(up, f"media{i}") if up else None})
                    if not data_scene:
                        raise RuntimeError("Semua narasi kosong. Isi minimal satu scene.")
                    musik_path = simpan_upload(musik_up, "musik") if musik_up else None

                    def lapor(frak, teks):
                        st.write(f"{int(frak * 100)}% · {teks}")

                    hasil = vid.render_video(data_scene, folder_kerja(), pilihan_suara[nama_suara],
                                             vid.ukuran_akhir(nama_format, hd), subtitle, musik_path,
                                             vol_musik, lapor)
                    lama = (S.get("video_hasil") or {}).get("path")
                    if lama and lama != hasil["path"] and os.path.exists(lama):
                        os.remove(lama)
                    S.video_hasil = hasil
                    status.update(label="✅ Video selesai", state="complete")
            except Exception as e:
                st.error(f"Gagal membuat video: {e}")

    hasil_video = S.get("video_hasil")
    if hasil_video and os.path.exists(hasil_video["path"]):
        st.markdown("**Hasil video**")
        st.video(hasil_video["path"])
        st.caption(f"Durasi {hasil_video['durasi']:.0f} detik · "
                   f"{hasil_video['ukuran'][0]}x{hasil_video['ukuran'][1]}")
        with open(hasil_video["path"], "rb") as f:
            st.download_button("📥 Unduh video (.mp4)", data=f.read(), file_name="Video_Konten.mp4",
                               mime="video/mp4", use_container_width=True)

st.divider()
if st.button("🧹 Mulai proyek baru"):
    shutil.rmtree(S.get("workdir", ""), ignore_errors=True)
    for k in list(S.keys()):
        if k not in ("lolos", "n_panggilan"):
            del S[k]
    st.rerun()
