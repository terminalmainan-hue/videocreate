"""Modul video untuk Studio Konten AI.

Alur render: tiap scene -> suara (Edge TTS) -> visual (klip video / gambar / slide teks) -> subtitle sesuai
narasi yang diucapkan -> digabung jadi satu MP4. MoviePy dan edge-tts diimpor saat dipakai, jadi aplikasi tetap bisa terbuka
walau paketnya belum terpasang (lihat `cek_paket`).

Catatan: butuh moviepy 1.x (pin: moviepy==1.0.3).
"""
import asyncio
import importlib.util
import math
import os
import re
import time
import uuid

import numpy as np
import PIL.Image
from PIL import Image, ImageDraw, ImageFont, ImageOps

# moviepy 1.0.3 masih memakai PIL.Image.ANTIALIAS yang sudah dihapus di Pillow 10+
if not hasattr(PIL.Image, "ANTIALIAS"):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

EKSTENSI_VIDEO = {".mp4", ".mov", ".avi", ".webm", ".m4v", ".mkv"}
EKSTENSI_GAMBAR = {".png", ".jpg", ".jpeg", ".webp"}
TIPE_UPLOAD = sorted(e.lstrip(".") for e in EKSTENSI_VIDEO | EKSTENSI_GAMBAR)
TIPE_MUSIK = ["mp3", "wav", "m4a", "aac", "ogg"]

FORMAT = {
    "Vertikal 9:16 (TikTok / Reels / Shorts)": (720, 1280),
    "Horizontal 16:9 (YouTube)": (1280, 720),
    "Persegi 1:1 (Feed Instagram)": (720, 720),
}

# Suara Edge TTS per bahasa narasi
VOICE_MAP = {
    "Bahasa Indonesia": {
        "Pria (Ardi)": "id-ID-ArdiNeural",
        "Wanita (Gadis)": "id-ID-GadisNeural",
    },
    "Bahasa Inggris": {
        "Pria US - Andrew (hangat)": "en-US-AndrewNeural",
        "Pria US - Guy (energik)": "en-US-GuyNeural",
        "Pria US - Christopher (tegas)": "en-US-ChristopherNeural",
        "Wanita US - Ava (ekspresif)": "en-US-AvaNeural",
        "Wanita US - Jenny (ramah)": "en-US-JennyNeural",
        "Pria UK - Ryan": "en-GB-RyanNeural",
        "Wanita UK - Sonia": "en-GB-SoniaNeural",
    },
    "Bahasa Sunda": {
        "Pria (Jajang)": "su-ID-JajangNeural",
        "Wanita (Tuti)": "su-ID-TutiNeural",
    },
    "Bahasa Jawa": {
        "Pria (Dimas)": "jv-ID-DimasNeural",
        "Wanita (Siti)": "jv-ID-SitiNeural",
    },
}

# pasangan warna latar slide teks (atas, bawah)
PALET = [
    ((18, 24, 58), (74, 32, 120)),
    ((10, 54, 72), (16, 120, 120)),
    ((60, 20, 28), (160, 58, 40)),
    ((20, 44, 30), (56, 120, 70)),
    ((34, 30, 60), (30, 90, 160)),
    ((52, 36, 14), (170, 110, 30)),
]

FONT_KANDIDAT = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "font.ttf"),  # font sendiri (opsional)
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def cek_paket():
    """Daftar paket yang belum terpasang (kosong = siap render)."""
    perlu = {"moviepy": "moviepy==1.0.3", "edge_tts": "edge-tts"}
    return [pip for mod, pip in perlu.items() if importlib.util.find_spec(mod) is None]


def genap(x):
    return max(2, int(-(-x // 2)) * 2)  # pembulatan ke atas ke bilangan genap


def ukuran_akhir(nama_format, hd=False):
    w, h = FORMAT[nama_format]
    if hd:
        w, h = genap(w * 1.5), genap(h * 1.5)
    return w, h


# ----------------------------------------------------------------------------
# GAMBAR (Pillow): slide teks dan teks layar
# ----------------------------------------------------------------------------
def font_tebal(ukuran):
    for p in FONT_KANDIDAT:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, ukuran)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=ukuran)  # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def _bungkus(draw, kata, font, lebar_maks):
    baris, kini = [], []
    for k in kata:
        coba = kini + [k]
        if kini and draw.textlength(" ".join(coba), font=font) > lebar_maks:
            baris.append(" ".join(kini))
            kini = [k]
        else:
            kini = coba
    if kini:
        baris.append(" ".join(kini))
    return baris


def _paskan(draw, teks, lebar, tinggi, u_maks, u_min, maks_baris):
    """Ukuran huruf terbesar yang muat di kotak lebar x tinggi."""
    kata = teks.split()
    for u in range(int(u_maks), int(u_min) - 1, -4):
        f = font_tebal(u)
        baris = _bungkus(draw, kata, f, lebar)
        if (len(baris) <= maks_baris and len(baris) * u * 1.2 <= tinggi
                and all(draw.textlength(b, font=f) <= lebar for b in baris)):
            return f, u, baris
    f = font_tebal(int(u_min))
    return f, int(u_min), _bungkus(draw, kata, f, lebar)


def _gradasi(w, h, atas, bawah):
    t = np.linspace(0.0, 1.0, h)[:, None, None]
    a = np.array(atas, dtype=float)[None, None, :]
    b = np.array(bawah, dtype=float)[None, None, :]
    kolom = (a + (b - a) * t).astype(np.uint8)  # (h, 1, 3)
    return Image.fromarray(np.repeat(kolom, w, axis=1), "RGB")


def kartu_teks(teks, w, h, indeks=0, naik=False):
    """Slide teks untuk scene tanpa media: latar gradasi + teks besar.
    naik=True menggeser teks ke atas agar tidak bertabrakan dengan subtitle di bagian bawah."""
    atas, bawah = PALET[indeks % len(PALET)]
    img = _gradasi(w, h, atas, bawah)
    d = ImageDraw.Draw(img)
    teks = (teks or "").strip() or "..."
    tinggi_kotak = h * (0.42 if naik else 0.6)
    f, u, baris = _paskan(d, teks, int(w * 0.82), int(tinggi_kotak), w * 0.12, 28, 5)
    tinggi_baris = int(u * 1.2)
    pusat_y = h * (0.36 if naik else 0.5)
    y = int(pusat_y - tinggi_baris * len(baris) / 2)
    for b in baris:
        lebar = d.textlength(b, font=f)
        d.text(((w - lebar) / 2, y), b, font=f, fill=(255, 255, 255),
               stroke_width=max(2, u // 18), stroke_fill=(0, 0, 0))
        y += tinggi_baris
    return img


# ----------------------------------------------------------------------------
# SUBTITLE (mengikuti kalimat yang diucapkan)
# ----------------------------------------------------------------------------
def pecah_subtitle(teks, maks_kata=6, maks_char=40):
    """Pecah narasi jadi frasa pendek untuk subtitle. Pemecahan utama di tanda baca; frasa yang
    terlalu panjang dibagi rata (bukan 6 kata + sisa 1 kata)."""
    teks = " ".join((teks or "").split())
    if not teks:
        return []
    frasa = []
    for bagian in re.split(r"(?<=[.!?…;:,])\s+", teks):
        kata = bagian.split()
        if not kata:
            continue
        k = max(math.ceil(len(kata) / maks_kata), math.ceil(len(bagian) / maks_char), 1)
        k = min(k, len(kata))
        dasar, sisa = divmod(len(kata), k)
        i = 0
        for n in range(k):
            ukuran = dasar + (1 if n < sisa else 0)
            frasa.append(" ".join(kata[i:i + ukuran]))
            i += ukuran
    return frasa


def jadwal_subtitle(frasa, durasi):
    """Waktu tampil tiap frasa [(mulai, akhir)] sepanjang `durasi` detik suara.
    Perkiraan: porsi waktu sebanding dengan panjang huruf, ditambah bobot jeda untuk tanda baca."""
    if not frasa:
        return []
    bobot = []
    for f in frasa:
        akhir = f.rstrip()
        jeda = 6 if akhir.endswith((".", "!", "?", "…")) else 3 if akhir.endswith((",", ";", ":")) else 0
        bobot.append(max(len(f) + jeda, 1))
    total, t, hasil = float(sum(bobot)), 0.0, []
    for b in bobot:
        selesai = t + durasi * b / total
        hasil.append((t, selesai))
        t = selesai
    return hasil


def subtitle_gambar(teks, w, h):
    """Gambar subtitle (kotak gelap semi-transparan + teks putih) seukuran isinya saja, bukan satu layar penuh,
    supaya hemat memori. Kembalikan (array RGBA, (x, y)) atau None bila teks kosong."""
    teks = (teks or "").strip()
    if not teks:
        return None
    tmp = ImageDraw.Draw(Image.new("L", (1, 1)))
    f, u, baris = _paskan(tmp, teks, int(w * 0.84), int(h * 0.2), w * 0.065, 22, 3)
    tinggi_baris, pad = int(u * 1.2), int(u * 0.5)
    lebar_teks = max(tmp.textlength(b, font=f) for b in baris)
    bw, bh = int(lebar_teks + 2 * pad + 4), tinggi_baris * len(baris) + pad
    img = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=pad, fill=(0, 0, 0, 165))
    y = pad // 2
    for b in baris:
        lebar = d.textlength(b, font=f)
        d.text(((bw - lebar) / 2, y), b, font=f, fill=(255, 255, 255),
               stroke_width=max(2, u // 16), stroke_fill=(0, 0, 0))
        y += tinggi_baris
    pusat_y = int(h * (0.70 if h > w else 0.82))  # vertikal: di atas area tombol aplikasi
    return np.array(img), ((w - bw) // 2, pusat_y - bh // 2)


# ----------------------------------------------------------------------------
# SUARA (Edge TTS)
# ----------------------------------------------------------------------------
async def _tts(teks, voice, out):
    import edge_tts
    await edge_tts.Communicate(teks, voice).save(out)


def buat_suara(teks, voice, out, coba=3):
    err = None
    for i in range(coba):
        try:
            asyncio.run(_tts(teks, voice, out))
            if os.path.exists(out) and os.path.getsize(out) > 0:
                return
            err = RuntimeError("file suara kosong")
        except Exception as e:  # jaringan / layanan TTS
            err = e
        time.sleep(1 + i)
    raise RuntimeError(f"Gagal membuat suara ({voice}): {err}")


# ----------------------------------------------------------------------------
# RENDER (MoviePy)
# ----------------------------------------------------------------------------
def _buka_video(path, VideoFileClip):
    """Buka video dan samakan ukuran dengan frame yang benar-benar didekode (metadata rotasi video HP)."""
    clip = VideoFileClip(path)
    h, w = clip.get_frame(0).shape[:2]
    if (w, h) != tuple(clip.size):
        clip.size = (w, h)
    clip.rotation = 0
    return clip


def _isi_penuh(clip, w, h):
    """Skala + crop tengah agar klip memenuhi w x h tanpa bar hitam."""
    cw, ch = clip.size
    skala = max(w / cw, h / ch)
    clip = clip.resize((genap(cw * skala), genap(ch * skala)))
    bw, bh = clip.size
    return clip.crop(x_center=bw / 2, y_center=bh / 2, width=w, height=h)


def _visual_scene(s, i, w, h, d, m, tutup, naik=False):
    """Kembalikan (klip visual sepanjang d detik, apakah dari media pengguna)."""
    media = s.get("media")
    ext = os.path.splitext(media)[1].lower() if media else ""
    if media and ext in EKSTENSI_VIDEO:
        c = _buka_video(media, m["VideoFileClip"])
        tutup.append(c)
        c = _isi_penuh(c, w, h)
        c = c.fx(m["vfx"].loop, duration=d) if c.duration < d else c.subclip(0, d)
        return c.without_audio(), True
    if media and ext in EKSTENSI_GAMBAR:
        img = ImageOps.exif_transpose(Image.open(media)).convert("RGB")
        img = ImageOps.fit(img, (w, h), method=Image.LANCZOS)
        return m["ImageClip"](np.array(img)).set_duration(d), True
    teks = s.get("teks_layar") or " ".join((s.get("narasi") or "").split()[:10])
    return m["ImageClip"](np.array(kartu_teks(teks, w, h, i, naik))).set_duration(d), False


def render_video(scenes, folder, voice, ukuran, subtitle=True, musik=None, vol_musik=0.12,
                 progres=None, fps=24):
    """scenes: [{"narasi": str, "teks_layar": str, "media": path atau None}].
    Kembalikan {"path", "durasi", "ukuran", "durasi_scene"}."""
    from moviepy.editor import (AudioFileClip, CompositeAudioClip, CompositeVideoClip, ImageClip,
                                VideoFileClip, afx, concatenate_videoclips, vfx)
    m = {"VideoFileClip": VideoFileClip, "ImageClip": ImageClip, "vfx": vfx}
    w, h = ukuran
    tutup, klips, durasi_scene = [], [], []
    try:
        for i, s in enumerate(scenes):
            if progres:
                progres(i / len(scenes), f"Scene {i + 1}/{len(scenes)}: suara & visual...")
            suara = os.path.join(folder, f"vo_{i}_{uuid.uuid4().hex[:6]}.mp3")
            buat_suara(s["narasi"], voice, suara)
            a = AudioFileClip(suara)
            tutup.append(a)
            d = a.duration + 0.35  # jeda singkat antar scene
            visual, _ = _visual_scene(s, i, w, h, d, m, tutup, naik=subtitle)
            if subtitle:
                # subtitle = kalimat narasi yang diucapkan, dipecah per frasa dan dijadwalkan sepanjang suara
                frasa = pecah_subtitle(s["narasi"])
                lapisan = []
                for teks, (t0, t1) in zip(frasa, jadwal_subtitle(frasa, a.duration)):
                    gambar = subtitle_gambar(teks, w, h)
                    if gambar and t1 - t0 > 0.05:
                        arr, pos = gambar
                        lapisan.append(ImageClip(arr).set_start(t0).set_duration(t1 - t0).set_position(pos))
                if lapisan:
                    visual = CompositeVideoClip([visual] + lapisan, size=(w, h)).set_duration(d)
            suara_scene = CompositeAudioClip([a]).set_duration(d)
            klips.append(visual.set_audio(suara_scene))
            durasi_scene.append(d)

        if progres:
            progres(0.9, "Menggabungkan scene...")
        final = concatenate_videoclips(klips, method="chain")
        tutup.append(final)
        total = final.duration

        if musik:
            mus = AudioFileClip(musik)
            tutup.append(mus)
            mus = afx.audio_loop(mus, duration=total) if mus.duration < total else mus.subclip(0, total)
            mus = mus.volumex(vol_musik).audio_fadein(1.0).audio_fadeout(min(3.0, total / 4))
            final = final.set_audio(CompositeAudioClip([final.audio, mus]).set_duration(total))

        if progres:
            progres(0.95, "Merender file video (bisa beberapa menit)...")
        out = os.path.join(folder, f"video_{uuid.uuid4().hex[:6]}.mp4")
        final.write_videofile(
            out, codec="libx264", audio_codec="aac", fps=fps, preset="ultrafast", threads=2, logger=None,
            ffmpeg_params=["-pix_fmt", "yuv420p"],  # agar bisa diputar di semua browser/HP
            temp_audiofile=os.path.join(folder, f"tmp_{uuid.uuid4().hex[:8]}.m4a"))
    finally:
        for o in tutup + klips:
            try:
                o.close()
            except Exception:
                pass
    return {"path": out, "durasi": total, "ukuran": (w, h), "durasi_scene": durasi_scene}
