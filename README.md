<p align="center">
  <img src="public/logo.svg" alt="HackatonRadar Logo" width="460" />
</p>

# HackatonRadar — %100 Ücretsiz ($0/ay) Türkiye Hackathon & Ekip Eşleştirici

🌐 **Canlı Site:** https://hackatonradar.vercel.app
📢 **Organizatör Portalı:** https://hackatonradar.vercel.app/duyur

Türkiye genelindeki **Hackathon, Game Jam, Ideathon, Datathon ve CTF** yarışmalarını toplayan ve siteye giren ekiplerin kişi sayısı, şehir, seviye ve yeteneklerine göre en uygun yarışmaları **% uyum skoruyla** sıralayan açık kaynaklı web uygulaması.

## $0 / Ay Mimari Nasıl Çalışır?

| Bileşen | Kullanılan Ücretsiz Servis | Maliyet |
| :--- | :--- | :--- |
| **Web Sitesi & API** | Next.js + Vercel Hobby / Cloudflare Pages | **$0** |
| **Otomatik Günlük Tarama** | GitHub Actions (`ingest.yml`) → `src/data/events.json` | **$0** |
| **Instagram (66 TR Kulübü)** | **Bright Data Free Tier** (Ayda 5.000 ücretsiz kayıt; 3 günlük rotasyonla ~1.980 kayıt/ay) | **$0** |
| **Afiş & Metin Analizi (VLM)** | **Google AI Studio — Gemini 2.5 Flash-Lite Free Tier** | **$0** |
| **Diğer Kaynaklar** | CTFtime API, GDG Türkiye Bevy API, Public Telegram (`t.me/s/`), Topluluk Afiş Gönderimi | **$0** |

## Hızlı Kurulum (Yerel Çalıştırma)

```bash
npm install
npm run dev
```

Tarayıcıda `http://localhost:3000` adresini açın.

## Bright Data Free Tier + Gemini AI Studio Bağlama (2 Dakika)

1. `.env.example` dosyasını `.env.local` olarak kopyalayın.
2. [Google AI Studio](https://aistudio.google.com/apikey) üzerinden ücretsiz `GEMINI_API_KEY` alın (sitedeki **"Afiş Ekle (AI)"** butonu ve Python afiş ayrıştırıcısı için).
3. [Bright Data](https://brightdata.com/) ücretsiz hesabı açıp `BRIGHTDATA_API_TOKEN` alın (kredi kartısız ayda 5.000 ücretsiz kayıt).
4. GitHub deponuzda **Settings → Secrets and variables → Actions** altına `BRIGHTDATA_API_TOKEN`, `BRIGHTDATA_IG_DATASET_ID` ve `GEMINI_API_KEY` eklediğinizde, sistem her sabah 09:00'da Türkiye'deki 66 üniversite kulübünü 3 günlük rotasyonla tarayıp siteyi otomatik günceller.
