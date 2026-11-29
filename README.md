# Montaj

**Montaj** — FFmpeg asosidagi, hammasi bir joyda jamlangan kompyuter uchun video montaj dasturi.
VN va CapCut'ning asosiy imkoniyatlari bitta dasturda: kesish, bo'lish, birlashtirish, o'tishlar,
matn, musiqa, tezlik, filtrlar/LUT, avto-subtitr, Reels/TikTok/YouTube formatlari.

> VN va CapCut tashqi plagin ulash imkonini (API) bermaydi, shuning uchun Montaj ularning ichiga
> emas, alohida Windows dasturi sifatida ishlaydi (macOS/Linux'da ham ishlaydi). FFmpeg ichiga joylangan.

## Imkoniyatlar

| Bo'lim | Nima qila oladi |
|---|---|
| Kesish | Boshi/oxirini kesish (trim), kursor joyida **bo'lish** (Ctrl+B), o'rtadagi bo'lakni o'chirish, klip chetini sichqoncha bilan tortib kesish |
| Timeline | Ko'p yo'lakli: Video, Ustma-ust (PiP/logo), Matn, Audio. Sudrab tartibini o'zgartirish, nusxa, o'chirish, Undo/Redo, Ctrl+g'ildirak bilan zoom |
| Birlashtirish | Video va rasmlarni bitta videoga; har xil o'lcham/FPS avtomatik moslanadi |
| O'tishlar | 29 xil: fade, dissolve, slide, wipe, circleopen, zoomin, pixelize, radial… (audio ham silliq o'tadi) |
| Tezlik | 0.1×–8×, ovoz balandligi o'zgarmasdan; teskari (reverse) |
| Kadr | Kanvas: TikTok/Reels/Shorts 9:16, YouTube 16:9 / 4K, 1:1, 4:5, 2.35:1. Joylash: **xira fon (CapCut uslubi)**, qora chiziq, to'ldirish, cho'zish. Burish, zoom, Ken Burns |
| Rang | 13 ta filtr (Yorqin, Iliq, Sovuq, Kino, Vintaj, Teal & Orange…), yorqinlik/kontrast/to'yinganlik, **.cube LUT** |
| Effektlar | Vinyetka, plyonka donasi, tiniqlash, xiralash, shovqinni kamaytirish, stabilizatsiya, ko'zgu, glow |
| Matn | Uslublar (classic, box, yellow, neon, minimal), rang, o'lcham, joy, animatsiya (paydo bo'lish, pastdan chiqish), o'z shriftingiz. Lotin/kirill to'liq |
| Ustma-ust | Logo, stiker, rasm yoki ikkinchi video (PiP), shaffoflik, **xromakey (yashil fon)** |
| Audio | Musiqa, ovoz yozuvi, effektlar: joyi, kesish, ovoz, fade, loop, tezlik, **ducking** (gapirganda musiqa pasayadi), ovozni tenglash −14 LUFS |
| Avto-subtitr | Whisper (faster-whisper) bilan nutqdan subtitr, so'zma-so'z ajratib ko'rsatish (CapCut uslubi), o'zbek/rus/ingliz va boshqa tillar; yoki tayyor .srt |
| Eksport | MP4 (H.264), MP4 (H.265), MOV, WebM, GIF, MP3; sifat: qoralama / standart / yuqori |

Hammasi **bitta FFmpeg jarayonida, bir marta kodlanadi**, shuning uchun bosqichlar orasida sifat yo'qolmaydi.

## O'rnatish

### Windows (tayyor dastur)
1. GitHub → **Actions** → oxirgi "CI" → **Montaj-windows** artefaktini yuklab oling.
2. Arxivni oching va `Montaj\Montaj.exe` ni ishga tushiring. FFmpeg ichida bor.

O'zingiz yig'ish: `powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1`

### Python orqali (har qanday OS)
```bash
pip install -e .                 # dastur + CLI
pip install -e ".[captions]"     # + avto-subtitr (Whisper)
montaj gui                       # oynani ochish
```
FFmpeg PATH'da bo'lishi kerak (yoki `bin/ffmpeg.exe`, yoki `MONTAJ_FFMPEG` / `MONTAJ_FFPROBE`).

> Avto-subtitr birinchi marta ishlaganda Whisper modelini internetdan yuklab oladi
> (`tiny` ≈ 75 MB, `small` ≈ 460 MB). Keyin internetsiz ishlaydi.

## Dasturdan foydalanish

1. **Import** (Ctrl+I) yoki fayllarni oynaga tashlang. Media ustiga ikki marta bosing va u timeline'ga tushadi.
2. Timeline'da klipni tanlang, o'ng panelda kesish, tezlik, filtr, effekt va o'tishni sozlang.
3. Qizil chiziqni (kursor) kerakli joyga qo'yib **Bo'lish** (Ctrl+B) ni bosing.
4. **Matn** (T), **Musiqa** (M), **Ustma-ust** (O) qo'shing. Hech narsa tanlanmagan bo'lsa,
   o'ng panelda loyiha sozlamalari chiqadi: kanvas (TikTok/YouTube…), avto-subtitr, ovozni tenglash.
5. **Loyihani ko'rish** (F5): tezkor qoralama render qilinib, natija oynada ijro etiladi.
6. **Eksport** (Ctrl+E): format va sifatni tanlang.

Loyiha `.json` fayl sifatida saqlanadi (Ctrl+S).

| Tugma | Vazifa |
|---|---|
| Ctrl+B | Bo'lish |
| Delete | O'chirish |
| Ctrl+D | Nusxa |
| Ctrl+Z / Ctrl+Y | Bekor qilish / qaytarish |
| Space | Play / pauza |
| F5 | Loyihani ko'rish |
| Ctrl+E | Eksport |
| Ctrl + g'ildirak | Timeline zoom |

## Buyruq qatori (CLI)

```bash
montaj trim video.mp4 --start 0:05 --end 0:20 -o kesilgan.mp4
montaj cut video.mp4 --start 10 --end 15 -o ortasiz.mp4          # o'rtadagi bo'lakni o'chirish
montaj merge a.mp4 b.mp4 rasm.jpg --transition dissolve -o birga.mp4
montaj resize video.mp4 --to tiktok --fit blur -o reels.mp4
montaj speed video.mp4 0.5 -o sekin.mp4
montaj filter video.mp4 --look cinematic --effect vignette --lut film.cube -o kino.mp4
montaj text video.mp4 "Salom!" --style box --y top -o matnli.mp4
montaj music video.mp4 musiqa.mp3 --volume 0.3 --duck --loop -o musiqali.mp4
montaj captions video.mp4 --language uz --uppercase --preset tiktok -o subtitrli.mp4
montaj transcribe video.mp4 --language uz -o subtitr.srt
montaj render examples/loyiha.json -o natija.mp4                  # to'liq loyiha
montaj presets                                                    # barcha presetlar
```

## Loyiha formati

[`examples/loyiha.json`](examples/loyiha.json) faylida to'liq misol bor. Asosiy bo'limlar: `clips`
(timeline klipi va keyingisiga o'tish), `texts`, `overlays`, `audio`, `captions`, `output`. Joylashuv
`"left"/"center"/"right"`, `"top"/"bottom"`, 0–1 oraliqdagi ulush yoki pikselda beriladi.

## Arxitektura

```
montaj/
  ffmpeg.py     FFmpeg/ffprobe topish (ichki, PATH, env), probe, progress va bekor qilish bilan ishga tushirish
  project.py    Loyiha modeli (JSON): Clip, TextItem, Overlay, AudioTrack, Captions, Output
  presets.py    Kanvas, sifat, format, filtr, effekt, o'tish va matn uslublari
  render.py     Loyihani bitta filter_complex grafiga aylantiradi va render qiladi
  captions.py   Whisper transkripsiya, SRT o'qish/yozish, CapCut uslubidagi ASS subtitrlar
  cli.py        `montaj ...` buyruqlari (dastur ishlatadigan dvigatelning o'zi)
  gui/          PySide6 dasturi: media, preview, ko'p yo'lakli timeline, xususiyatlar paneli
packaging/      Windows .exe yig'ish (PyInstaller + FFmpeg)
tests/          Dvigatel, CLI va GUI testlari (pytest)
```

Render: har bir klip kesiladi, tezligi o'zgartiriladi, kanvasga moslanadi va filtrlanadi.
Keyin kliplar `concat`/`xfade` (audio uchun `acrossfade`) bilan ulanadi. Ustiga PiP/logo, matn
(`drawtext`) va subtitr (`ass`) qo'yiladi. Audio musiqa bilan `amix` qilinadi (ducking uchun
`sidechaincompress`), `loudnorm` va limiter bilan tugaydi.

## Keyingi bosqichlar (taklif)

- Real vaqtda preview (render qilmasdan)
- Keyframe animatsiya (joy, o'lcham, shaffoflik)
- Fon olib tashlash (AI, rembg), ovozni tozalash (arnndn)
- Musiqa ritmiga avto-kesish (beat sync), shablonlar, stikerlar to'plami
- Ovoz o'zgartirish, matndan nutq (TTS)

## Testlar

```bash
pip install -e ".[dev]"
QT_QPA_PLATFORM=offscreen pytest -q
```
