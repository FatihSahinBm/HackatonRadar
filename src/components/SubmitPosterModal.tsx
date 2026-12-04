"use client";

import React, { useState } from "react";
import { Sparkles, Upload, X, CheckCircle2, Loader2 } from "lucide-react";
import { HackathonEvent } from "@/types/event";

interface Props {
  open: boolean;
  onClose: () => void;
  onAddEvent: (ev: HackathonEvent) => void;
}

export function SubmitPosterModal({ open, onClose, onAddEvent }: Props) {
  const [rawText, setRawText] = useState("");
  const [imageName, setImageName] = useState<string | null>(null);
  const [imageBase64, setImageBase64] = useState<string | null>(null);
  const [mimeType, setMimeType] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [modeNote, setModeNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImageName(file.name);
    setMimeType(file.type);
    const reader = new FileReader();
    reader.onload = () => {
      const result = reader.result as string;
      const base64 = result.split(",")[1];
      setImageBase64(base64);
    };
    reader.readAsDataURL(file);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setModeNote(null);
    setLoading(true);
    try {
      const res = await fetch("/api/parse-poster", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: rawText,
          imageBase64,
          mimeType,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.error || "Bir hata oluştu.");
        return;
      }

      const parsed = data.event;
      const newEvent: HackathonEvent = {
        id: `community-${Date.now()}`,
        title: parsed.title || "Yeni Topluluk Yarışması",
        organizer: parsed.organizer || "Topluluk Gönderimi",
        type: parsed.type || "hackathon",
        format: parsed.format || "online",
        city: parsed.city || "Online",
        applicationDeadline: parsed.applicationDeadline || "2026-12-30",
        eventStartDate: parsed.eventStartDate || "2027-01-10",
        eventEndDate: parsed.eventEndDate || "2027-01-11",
        minTeamSize: parsed.minTeamSize || 1,
        maxTeamSize: parsed.maxTeamSize || 4,
        eligibility: parsed.eligibility || "all",
        skills: parsed.skills?.length ? parsed.skills : ["ai_ml", "web_mobile"],
        prizeSummary: parsed.prizeSummary || "Duyuruda belirtilmiştir",
        prizeTypes: parsed.prizeTypes?.length ? parsed.prizeTypes : ["certificate"],
        applyUrl: parsed.applyUrl || "https://instagram.com",
        sourcePlatform: "community_submit",
        sourceHandle: "Topluluk",
        sourceUrl: parsed.applyUrl || "https://instagram.com",
        description:
          parsed.description || "Topluluk tarafından afiş/duyuru ile eklendi.",
        isVerified: false,
        updatedAt: new Date().toISOString(),
      };

      // Persist to Neon Postgres on Vercel if DATABASE_URL is connected
      let persisted = false;
      try {
        const saveRes = await fetch("/api/events", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(newEvent),
        });
        if (saveRes.ok) {
          const saveData = await saveRes.json();
          persisted = Boolean(saveData.persisted);
        }
      } catch {
        // fallback to client state
      }

      onAddEvent(newEvent);
      setModeNote(
        persisted
          ? "Ayrıştırıldı ve Neon Postgres veritabanına kalıcı olarak kaydedildi!"
          : data.mode === "gemini_live"
          ? "Gemini 3.5 Flash-Lite ile ayrıştırıldı ve listeye eklendi!"
          : "Önizleme olarak listeye eklendi."
      );
      setRawText("");
      setImageName(null);
      setImageBase64(null);
      setTimeout(() => {
        onClose();
        setModeNote(null);
      }, 1400);
    } catch {
      setError("Sunucuya ulaşılamadı.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2">
            <Sparkles className="w-5 h-5 text-emerald-400" />
            <h2 className="text-lg font-semibold text-white">
              Afişi At, 5 Saniyede Ekle (AI)
            </h2>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white transition"
            aria-label="Kapat"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <p className="text-sm text-zinc-400 mb-4">
          Instagram Story&apos;de veya WhatsApp grubunda gördüğün bir yarışma
          afişini ya da duyuru metnini bırak. <strong>Gemini 2.5 Flash-Lite (Ücretsiz Katman)</strong>{" "}
          tarih, şehir ve ekip kurallarını otomatik çıkarıp radara eklesin.
        </p>

        <form onSubmit={handleSubmit} className="space-y-4">
          <label className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-zinc-700 bg-zinc-950/60 p-5 cursor-pointer hover:border-emerald-500/60 transition">
            <Upload className="w-6 h-6 text-zinc-400" />
            <span className="text-sm text-zinc-300">
              {imageName ? `Seçildi: ${imageName}` : "Afiş Görseli Yükle (PNG / JPG)"}
            </span>
            <span className="text-xs text-zinc-500">
              Telif güvenliği için görsel kaydedilmez, yalnızca RAM&apos;de analiz edilir
            </span>
            <input
              type="file"
              accept="image/*"
              onChange={handleFileChange}
              className="hidden"
            />
          </label>

          <div>
            <label className="block text-xs font-medium text-zinc-400 mb-1.5">
              veya Duyuru Metni / Instagram Açıklaması Yapıştır
            </label>
            <textarea
              rows={4}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              placeholder="Örn: İTÜ Yapay Zeka Hackathon'u 26 Aralık'ta İstanbul'da! 2-4 kişilik ekiplerle başvur, 100.000 TL ödül..."
              className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2.5 text-sm text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500"
            />
          </div>

          {error && (
            <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-3 py-2 text-xs text-red-300">
              {error}
            </div>
          )}

          {modeNote && (
            <div className="flex items-center gap-2 rounded-lg bg-emerald-500/10 border border-emerald-500/30 px-3 py-2 text-xs text-emerald-300">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>{modeNote}</span>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 transition"
            >
              Vazgeç
            </button>
            <button
              type="submit"
              disabled={loading || (!rawText.trim() && !imageBase64)}
              className="flex items-center gap-2 px-5 py-2 rounded-xl bg-emerald-500 text-zinc-950 font-semibold text-sm hover:bg-emerald-400 disabled:opacity-40 transition"
            >
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Ayrıştırılıyor...
                </>
              ) : (
                <>
                  <Sparkles className="w-4 h-4" />
                  Analiz Et & Radara Ekle
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
