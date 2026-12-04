"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Sparkles,
  Upload,
  X,
  CheckCircle2,
  Loader2,
  ShieldCheck,
  AlertTriangle,
  Link2,
  ArrowRight,
} from "lucide-react";
import { VerificationReport } from "@/types/event";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function SubmitPosterModal({ open, onClose }: Props) {
  const [rawText, setRawText] = useState("");
  const [proofUrl, setProofUrl] = useState("");
  const [applyUrl, setApplyUrl] = useState("");
  const [honeypot, setHoneypot] = useState("");
  const [imageName, setImageName] = useState<string | null>(null);
  const [imageBase64, setImageBase64] = useState<string | null>(null);
  const [mimeType, setMimeType] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{
    trackingId: string;
    verification: VerificationReport;
    title: string;
  } | null>(null);

  if (!open) return null;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImageName(file.name);
    setMimeType(file.type);
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = reader.result as string;
      setImageBase64(dataUrl.split(",")[1]);
    };
    reader.readAsDataURL(file);
  };

  const resetAndClose = () => {
    setResult(null);
    setError(null);
    setRawText("");
    setProofUrl("");
    setApplyUrl("");
    setImageName(null);
    setImageBase64(null);
    onClose();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      // Step 1: Parse poster/text with Gemini 3.5 Flash-Lite + AI Fraud Screening
      const parseRes = await fetch("/api/parse-poster", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: rawText,
          imageBase64,
          mimeType,
        }),
      });
      const parseData = await parseRes.json();
      if (!parseRes.ok) {
        setError(parseData.error || "Afiş/metin doğrulamadan geçemedi.");
        return;
      }

      const parsed = parseData.event || {};
      const finalApplyUrl = applyUrl.trim() || parsed.applyUrl || proofUrl.trim();

      // Step 2: Run full anti-fake verification & send to moderation queue
      const subRes = await fetch("/api/submissions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          channel: "ai_poster",
          proofUrl: proofUrl.trim(),
          honeypot,
          aiAuthenticityScore: parseData.authenticityScore,
          aiFraudFlags: parseData.fraudFlags,
          event: {
            ...parsed,
            organizer: parsed.organizer || "Topluluk Duyurusu",
            applyUrl: finalApplyUrl,
          },
        }),
      });
      const subData = await subRes.json();
      if (!subRes.ok) {
        setError(subData.error || "Doğrulama kontrolünden geçemedi.");
        return;
      }

      setResult({
        trackingId: subData.trackingId,
        verification: subData.verification,
        title: parsed.title || "Gönderilen Yarışma",
      });
    } catch {
      setError("Sunucuya ulaşılamadı.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4 overflow-y-auto">
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl my-8">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <Sparkles className="w-5 h-5 text-emerald-400" />
            <h2 className="text-lg font-semibold text-white">
              Afişi At, AI ile Bildir (Doğrulamalı)
            </h2>
          </div>
          <button
            onClick={resetAndClose}
            className="p-1.5 rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white transition cursor-pointer"
            aria-label="Kapat"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {result ? (
          <div className="space-y-4 py-2">
            <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4 space-y-2">
              <div className="flex items-center gap-2 text-emerald-300 font-semibold">
                <ShieldCheck className="w-5 h-5" />
                <span>Doğrulama Kuyruğuna Alındı!</span>
              </div>
              <p className="text-xs text-zinc-300">
                <strong>{result.title}</strong> sahte ilan kontrollerinden geçti.
                Moderatör onayından sonra <strong>Doğrulanmış</strong> rozetiyle
                yayına alınacaktır.
              </p>
              <div className="flex items-center justify-between pt-2 border-t border-emerald-500/20 text-xs">
                <span className="text-zinc-400">Takip Kodu:</span>
                <span className="font-mono font-bold text-emerald-300 text-sm">
                  {result.trackingId}
                </span>
              </div>
              <div className="flex items-center justify-between text-xs">
                <span className="text-zinc-400">Otomatik Güven Skoru:</span>
                <span className="font-bold text-white">
                  {result.verification.trustScore} / 100
                </span>
              </div>
            </div>

            <div className="space-y-1.5">
              {result.verification.checks.map((c) => (
                <div
                  key={c.code}
                  className="flex items-start gap-2 text-xs rounded-lg bg-zinc-950/70 border border-zinc-800 px-3 py-2"
                >
                  {c.status === "pass" ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  ) : (
                    <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                  )}
                  <div>
                    <div className="font-medium text-zinc-200">{c.label}</div>
                    <div className="text-zinc-400">{c.detail}</div>
                  </div>
                </div>
              ))}
            </div>

            <div className="flex justify-end">
              <button
                onClick={resetAndClose}
                className="px-5 py-2 rounded-xl bg-emerald-500 text-zinc-950 font-semibold text-sm hover:bg-emerald-400 transition cursor-pointer"
              >
                Tamam
              </button>
            </div>
          </div>
        ) : (
          <>
            <p className="text-xs text-zinc-400 mb-4 leading-relaxed">
              Sahte hackathon&apos;ları engellemek için her afiş{" "}
              <strong>Gemini AI gerçeklik taraması + canlı link kontrolü</strong>{" "}
              aşamasından geçip moderatör onayına düşer. Organizatörseniz{" "}
              <Link
                href="/duyur"
                onClick={onClose}
                className="text-emerald-400 hover:underline inline-flex items-center gap-0.5 font-medium"
              >
                Organizatör Portalını <ArrowRight className="w-3 h-3" />
              </Link>{" "}
              kullanarak <code>.edu.tr</code>/kurumsal maille hızlı onay alabilirsiniz.
            </p>

            <form onSubmit={handleSubmit} className="space-y-3.5">
              {/* Hidden anti-bot honeypot */}
              <input
                type="text"
                tabIndex={-1}
                autoComplete="off"
                value={honeypot}
                onChange={(e) => setHoneypot(e.target.value)}
                className="hidden"
                aria-hidden="true"
              />

              <label className="flex flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-zinc-700 bg-zinc-950/60 p-4 cursor-pointer hover:border-emerald-500/60 transition">
                <Upload className="w-5 h-5 text-zinc-400" />
                <span className="text-sm text-zinc-300">
                  {imageName
                    ? `Seçildi: ${imageName}`
                    : "Afiş Görseli Yükle (PNG / JPG)"}
                </span>
                <span className="text-[11px] text-zinc-500">
                  Görsel kaydedilmez, yalnızca RAM&apos;de AI ile analiz edilir
                </span>
                <input
                  type="file"
                  accept="image/*"
                  onChange={handleFileChange}
                  className="hidden"
                />
              </label>

              <div>
                <label className="block text-xs font-medium text-zinc-400 mb-1">
                  Duyuru Metni / Instagram Açıklaması
                </label>
                <textarea
                  rows={3}
                  value={rawText}
                  onChange={(e) => setRawText(e.target.value)}
                  placeholder="Örn: İTÜ Yapay Zeka Hackathon'u 26 Aralık'ta! 2-4 kişilik ekipler..."
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500"
                />
              </div>

              <div>
                <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300 mb-1">
                  <Link2 className="w-3.5 h-3.5 text-emerald-400" />
                  Resmi Duyuru Kanıt Linki (Zorunlu) *
                </label>
                <input
                  type="url"
                  required
                  value={proofUrl}
                  onChange={(e) => setProofUrl(e.target.value)}
                  placeholder="https://instagram.com/p/... veya kulüp/üniversite duyuru linki"
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-400 mb-1">
                  Başvuru Formu Linki (Varsa — yoksa kanıt linki kullanılır)
                </label>
                <input
                  type="url"
                  value={applyUrl}
                  onChange={(e) => setApplyUrl(e.target.value)}
                  placeholder="https://forms.gle/... veya https://kommunity.com/..."
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500"
                />
              </div>

              {error && (
                <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-3 py-2 text-xs text-red-300">
                  {error}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={resetAndClose}
                  className="px-4 py-2 rounded-xl text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 transition cursor-pointer"
                >
                  Vazgeç
                </button>
                <button
                  type="submit"
                  disabled={
                    loading ||
                    (!rawText.trim() && !imageBase64) ||
                    !proofUrl.trim()
                  }
                  className="flex items-center gap-2 px-5 py-2 rounded-xl bg-emerald-500 text-zinc-950 font-semibold text-sm hover:bg-emerald-400 disabled:opacity-40 transition cursor-pointer"
                >
                  {loading ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      Doğrulanıyor...
                    </>
                  ) : (
                    <>
                      <ShieldCheck className="w-4 h-4" />
                      Doğrula &amp; Onaya Gönder
                    </>
                  )}
                </button>
              </div>
            </form>
          </>
        )}
      </div>
    </div>
  );
}
