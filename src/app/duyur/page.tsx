"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Radar,
  Sparkles,
  Upload,
  ShieldCheck,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  ArrowLeft,
  Megaphone,
  Search,
  Building2,
  Link2,
  Clock,
} from "lucide-react";
import {
  Eligibility,
  EventFormat,
  EventType,
  PrizeType,
  SkillTag,
  VerificationReport,
} from "@/types/event";
import {
  ELIGIBILITY_LABELS,
  EVENT_TYPE_LABELS,
  SKILL_LABELS,
} from "@/lib/matcher";
import { TR_CITIES } from "@/lib/cities";

const ALL_SKILLS = Object.keys(SKILL_LABELS) as SkillTag[];
const ALL_TYPES = Object.keys(EVENT_TYPE_LABELS) as EventType[];

export default function OrganizerPublishPage() {
  // AI Autofill state
  const [aiText, setAiText] = useState("");
  const [imageName, setImageName] = useState<string | null>(null);
  const [imageBase64, setImageBase64] = useState<string | null>(null);
  const [mimeType, setMimeType] = useState<string | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiStatusMsg, setAiStatusMsg] = useState<string | null>(null);
  const [aiVerdictToken, setAiVerdictToken] = useState<string | undefined>(undefined);

  // Organizer & Verification Fields
  const [organizerRole, setOrganizerRole] = useState("Üniversite Kulübü");
  const [organizerEmail, setOrganizerEmail] = useState("");
  const [proofUrl, setProofUrl] = useState("");
  const [honeypot, setHoneypot] = useState("");

  // Event Fields
  const [title, setTitle] = useState("");
  const [organizer, setOrganizer] = useState("");
  const [type, setType] = useState<EventType>("hackathon");
  const [format, setFormat] = useState<EventFormat>("in_person");
  const [city, setCity] = useState("İstanbul");
  const [applicationDeadline, setApplicationDeadline] = useState("2026-12-28");
  const [eventStartDate, setEventStartDate] = useState("2027-01-10");
  const [eventEndDate, setEventEndDate] = useState("2027-01-11");
  const [minTeamSize, setMinTeamSize] = useState(2);
  const [maxTeamSize, setMaxTeamSize] = useState(4);
  const [eligibility, setEligibility] = useState<Eligibility>("university");
  const [skills, setSkills] = useState<SkillTag[]>(["ai_ml", "web_mobile"]);
  const [prizeSummary, setPrizeSummary] = useState("");
  const [prizeTypes, setPrizeTypes] = useState<PrizeType[]>(["cash"]);
  const [applyUrl, setApplyUrl] = useState("");
  const [description, setDescription] = useState("");

  // Submit & Tracking state
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState<{
    trackingId: string;
    verification: VerificationReport;
  } | null>(null);

  // Status checker state
  const [lookupId, setLookupId] = useState("");
  const [lookupLoading, setLookupLoading] = useState(false);
  const [lookupResult, setLookupResult] = useState<{
    trackingId: string;
    status: string;
    title: string;
    trustScore: number;
    reviewNote?: string;
  } | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);

  const toggleSkill = (s: SkillTag) => {
    setSkills((prev) =>
      prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]
    );
  };

  const togglePrizeType = (p: PrizeType) => {
    setPrizeTypes((prev) =>
      prev.includes(p) ? prev.filter((x) => x !== p) : [...prev, p]
    );
  };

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

  const handleAiAutofill = async () => {
    if (!aiText.trim() && !imageBase64) return;
    setAiLoading(true);
    setAiStatusMsg(null);
    setSubmitError(null);
    try {
      const res = await fetch("/api/parse-poster", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: aiText,
          imageBase64,
          mimeType,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setSubmitError(data.error || "AI afiş/metin ayrıştıramadı.");
        return;
      }

      const ev = data.event || {};
      if (ev.title) setTitle(ev.title);
      if (ev.organizer) setOrganizer(ev.organizer);
      if (ev.type) setType(ev.type);
      if (ev.format) setFormat(ev.format);
      if (ev.city) setCity(ev.city);
      if (ev.applicationDeadline) setApplicationDeadline(ev.applicationDeadline);
      if (ev.eventStartDate) setEventStartDate(ev.eventStartDate);
      if (ev.eventEndDate) setEventEndDate(ev.eventEndDate);
      if (ev.minTeamSize) setMinTeamSize(Number(ev.minTeamSize));
      if (ev.maxTeamSize) setMaxTeamSize(Number(ev.maxTeamSize));
      if (ev.eligibility) setEligibility(ev.eligibility);
      if (Array.isArray(ev.skills) && ev.skills.length) setSkills(ev.skills);
      if (ev.prizeSummary) setPrizeSummary(ev.prizeSummary);
      if (Array.isArray(ev.prizeTypes) && ev.prizeTypes.length)
        setPrizeTypes(ev.prizeTypes);
      if (ev.applyUrl) setApplyUrl(ev.applyUrl);
      if (ev.description) setDescription(ev.description);

      setAiVerdictToken(data.aiVerdictToken);
      setAiStatusMsg(
        `AI formu otomatik doldurdu (AI Güvenilirlik Skoru: ${data.authenticityScore ?? 80}/100). Aşağıdaki alanları kontrol edip resmi duyuru kanıtınızı ekleyin.`
      );
    } catch {
      setSubmitError("AI servisine bağlanılamadı.");
    } finally {
      setAiLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError(null);
    setSubmitting(true);
    try {
      const res = await fetch("/api/submissions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          channel: "organizer_form",
          organizerEmail,
          organizerRole,
          proofUrl,
          honeypot,
          aiVerdictToken,
          event: {
            title,
            organizer,
            type,
            format,
            city: format === "online" ? "Online" : city,
            applicationDeadline,
            eventStartDate,
            eventEndDate,
            minTeamSize,
            maxTeamSize,
            eligibility,
            skills,
            prizeSummary,
            prizeTypes,
            applyUrl,
            description,
          },
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setSubmitError(data.error || "Başvuru doğrulamadan geçemedi.");
        return;
      }
      setSubmitSuccess({
        trackingId: data.trackingId,
        verification: data.verification,
      });
    } catch {
      setSubmitError("Sunucuya ulaşılamadı.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleLookup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!lookupId.trim()) return;
    setLookupLoading(true);
    setLookupError(null);
    setLookupResult(null);
    try {
      const res = await fetch(
        `/api/submissions?trackingId=${encodeURIComponent(lookupId.trim())}`
      );
      const data = await res.json();
      if (!res.ok) {
        setLookupError(data.error || "Bulunamadı.");
        return;
      }
      setLookupResult(data);
    } catch {
      setLookupError("Sorgulama başarısız.");
    } finally {
      setLookupLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      {/* Header */}
      <header className="sticky top-0 z-30 border-b border-zinc-800/80 bg-zinc-950/85 backdrop-blur-md">
        <div className="max-w-6xl mx-auto px-3 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-2 sm:gap-4">
          <Link href="/" className="flex items-center gap-1.5 sm:gap-2.5 min-w-0">
            <img
              src="/logo-icon.svg"
              alt="HackatonRadar Logo"
              className="w-8 h-8 sm:w-10 sm:h-10 shrink-0 object-contain drop-shadow-[0_0_10px_rgba(34,197,94,0.45)]"
            />
            <div className="flex items-center min-w-0">
              <span className="font-black italic text-white text-sm sm:text-base whitespace-nowrap">
                Hackaton<span className="text-emerald-400">Radar</span>
              </span>
              <span className="hidden sm:inline-flex ml-2 text-[11px] font-mono px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/30 whitespace-nowrap">
                Organizatör Portalı
              </span>
            </div>
          </Link>

          <Link
            href="/"
            className="flex items-center gap-1 sm:gap-1.5 text-[11px] sm:text-sm text-zinc-300 hover:text-white px-2.5 py-1.5 sm:px-3 sm:py-1.5 rounded-lg sm:rounded-xl border border-zinc-800 hover:bg-zinc-900 transition whitespace-nowrap shrink-0"
          >
            <ArrowLeft className="w-3.5 h-3.5 sm:w-4 sm:h-4 shrink-0" />
            <span>Yarışmalara Dön</span>
          </Link>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 sm:px-6 py-8">
        <div className="mb-8">
          <div className="inline-flex items-center gap-2 text-xs font-medium text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 px-3 py-1 rounded-full mb-3">
            <Megaphone className="w-3.5 h-3.5" />
            <span>Üniversite Kulüpleri, Teknoparklar &amp; Şirketler İçin Ücretsiz</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold text-white tracking-tight">
            Hackathon, Game Jam veya CTF Yarışmanı Türkiye Geneline Duyur
          </h1>
          <p className="text-sm sm:text-base text-zinc-400 mt-1.5 max-w-3xl">
            Yarışmanı ister <strong>afiş yükleyerek 5 saniyede AI ile doldur</strong>,
            ister manuel gir. Sahte yarışmaları önlemek için her başvuru otomatik
            doğrulama puanlamasından ve moderatör onayından geçer.
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
          {/* Left 2 cols: AI Autofill + Organizer Form */}
          <div className="lg:col-span-2 space-y-6">
            {submitSuccess ? (
              <div className="rounded-2xl border border-emerald-500/40 bg-zinc-900 p-6 space-y-5">
                <div className="flex items-center gap-3">
                  <div className="w-12 h-12 rounded-2xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center">
                    <ShieldCheck className="w-6 h-6 text-emerald-400" />
                  </div>
                  <div>
                    <h2 className="text-xl font-bold text-white">
                      Başvurunuz Doğrulama Kuyruğuna Alındı!
                    </h2>
                    <p className="text-sm text-zinc-400">
                      Onaylandığında &quot;Doğrulanmış Organizatör&quot; rozetiyle
                      tüm ekiplere görünür olacak.
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-xl bg-zinc-950 border border-zinc-800 p-4">
                    <div className="text-xs text-zinc-400">Takip Kodunuz</div>
                    <div className="text-xl font-mono font-bold text-emerald-400 mt-1">
                      {submitSuccess.trackingId}
                    </div>
                  </div>
                  <div className="rounded-xl bg-zinc-950 border border-zinc-800 p-4">
                    <div className="text-xs text-zinc-400">Otomatik Güven Skoru</div>
                    <div className="text-xl font-bold text-white mt-1">
                      {submitSuccess.verification.trustScore} / 100
                    </div>
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="text-xs font-semibold text-zinc-300 uppercase tracking-wider">
                    Otomatik Doğrulama Raporu
                  </div>
                  {submitSuccess.verification.checks.map((c) => (
                    <div
                      key={c.code}
                      className="flex items-start gap-2.5 text-xs rounded-xl bg-zinc-950 border border-zinc-800 p-3"
                    >
                      {c.status === "pass" ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                      ) : (
                        <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                      )}
                      <div>
                        <div className="font-semibold text-zinc-200">{c.label}</div>
                        <div className="text-zinc-400">{c.detail}</div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="flex flex-wrap gap-3 pt-2">
                  <button
                    onClick={() => setSubmitSuccess(null)}
                    className="px-4 py-2 rounded-xl border border-zinc-700 text-sm text-zinc-200 hover:bg-zinc-800 transition cursor-pointer"
                  >
                    Yeni Yarışma Ekle
                  </button>
                  <Link
                    href="/"
                    className="px-5 py-2 rounded-xl bg-emerald-500 text-zinc-950 font-semibold text-sm hover:bg-emerald-400 transition"
                  >
                    Ana Sayfaya Dön
                  </Link>
                </div>
              </div>
            ) : (
              <>
                {/* 1. AI Poster Autofill Card */}
                <section className="rounded-2xl border border-emerald-500/30 bg-gradient-to-br from-emerald-500/10 via-zinc-900 to-zinc-900 p-5 space-y-4">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Sparkles className="w-5 h-5 text-emerald-400" />
                      <h2 className="font-semibold text-white">
                        1. Hızlı Seçenek: AI Afiş ile Formu Otomatik Doldur
                      </h2>
                    </div>
                    <span className="text-[11px] font-mono text-emerald-300 bg-emerald-500/15 px-2 py-0.5 rounded-full">
                      Opsiyonel • 5 sn
                    </span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="flex flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-zinc-700 bg-zinc-950/70 p-4 cursor-pointer hover:border-emerald-500/60 transition">
                      <Upload className="w-5 h-5 text-emerald-400" />
                      <span className="text-xs font-medium text-zinc-200 text-center">
                        {imageName ? imageName : "Afiş Görseli Seç (PNG/JPG)"}
                      </span>
                      <span className="text-[11px] text-zinc-500 text-center">
                        Görsel saklanmaz, yalnızca form doldurulur
                      </span>
                      <input
                        type="file"
                        accept="image/*"
                        onChange={handleFileChange}
                        className="hidden"
                      />
                    </label>

                    <textarea
                      rows={3}
                      value={aiText}
                      onChange={(e) => setAiText(e.target.value)}
                      placeholder="veya Instagram/duyuru metnini buraya yapıştır..."
                      className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 p-3 text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500"
                    />
                  </div>

                  <div className="flex items-center justify-between gap-3">
                    <span className="text-xs text-zinc-400">
                      Gemini 3.5 Flash-Lite tarih, şehir, ödül ve yetenekleri aşağıya
                      doldurur.
                    </span>
                    <button
                      type="button"
                      onClick={handleAiAutofill}
                      disabled={aiLoading || (!aiText.trim() && !imageBase64)}
                      className="shrink-0 flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-500 text-zinc-950 font-semibold text-xs hover:bg-emerald-400 disabled:opacity-40 transition cursor-pointer"
                    >
                      {aiLoading ? (
                        <>
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          Okunuyor...
                        </>
                      ) : (
                        <>
                          <Sparkles className="w-3.5 h-3.5" />
                          Formu AI ile Doldur
                        </>
                      )}
                    </button>
                  </div>

                  {aiStatusMsg && (
                    <div className="flex items-center gap-2 rounded-xl bg-emerald-500/15 border border-emerald-500/30 px-3 py-2 text-xs text-emerald-200">
                      <CheckCircle2 className="w-4 h-4 shrink-0" />
                      <span>{aiStatusMsg}</span>
                    </div>
                  )}
                </section>

                {/* 2. Main Verified Organizer Form */}
                <form
                  onSubmit={handleSubmit}
                  className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-6 space-y-6"
                >
                  {/* Honeypot anti-bot field */}
                  <input
                    type="text"
                    tabIndex={-1}
                    autoComplete="off"
                    value={honeypot}
                    onChange={(e) => setHoneypot(e.target.value)}
                    className="hidden"
                    aria-hidden="true"
                  />

                  {/* Organizer Identity & Verification Proof */}
                  <div className="space-y-4">
                    <div className="flex items-center gap-2 text-sm font-semibold text-white border-b border-zinc-800 pb-2">
                      <Building2 className="w-4 h-4 text-emerald-400" />
                      <span>2. Organizatör Doğrulama Bilgileri</span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Düzenleyen Kurum / Kulüp Adı *
                        </label>
                        <input
                          required
                          type="text"
                          value={organizer}
                          onChange={(e) => setOrganizer(e.target.value)}
                          placeholder="Örn: HKÜ Yazılım Topluluğu / İTÜ IEEE"
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Organizatör Türü *
                        </label>
                        <select
                          value={organizerRole}
                          onChange={(e) => setOrganizerRole(e.target.value)}
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        >
                          <option>Üniversite Kulübü</option>
                          <option>Şirket / Teknoloji Kurumu</option>
                          <option>Teknopark / Kuluçka Merkezi</option>
                          <option>Belediye / Kamu Kurumu</option>
                          <option>Bağımsız Topluluk</option>
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Kurumsal / Kulüp E-postası (<code>.edu.tr</code> hızlı onay sağlar) *
                        </label>
                        <input
                          required
                          type="email"
                          value={organizerEmail}
                          onChange={(e) => setOrganizerEmail(e.target.value)}
                          placeholder="kulup@hku.edu.tr veya etkinlik@sirket.com"
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                        <p className="text-[11px] text-zinc-500 mt-1">
                          E-posta adresi sitede ASLA halka açık yayınlanmaz, sadece doğrulama içindir.
                        </p>
                      </div>

                      <div>
                        <label className="flex items-center gap-1 text-xs font-medium text-zinc-300 mb-1">
                          <Link2 className="w-3.5 h-3.5 text-emerald-400" />
                          Resmi Duyuru Kanıt Linki *
                        </label>
                        <input
                          required
                          type="url"
                          value={proofUrl}
                          onChange={(e) => setProofUrl(e.target.value)}
                          placeholder="https://instagram.com/p/... veya resmi web duyurusu"
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                      </div>
                    </div>
                  </div>

                  {/* Event Details */}
                  <div className="space-y-4">
                    <div className="text-sm font-semibold text-white border-b border-zinc-800 pb-2">
                      3. Yarışma Detayları &amp; Ekip Kriterleri
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div className="sm:col-span-2">
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Yarışma Başlığı *
                        </label>
                        <input
                          required
                          type="text"
                          value={title}
                          onChange={(e) => setTitle(e.target.value)}
                          placeholder="Örn: Gaziantep AI & Game Innovation Hackathon 2027"
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Yarışma Türü *
                        </label>
                        <select
                          value={type}
                          onChange={(e) => setType(e.target.value as EventType)}
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        >
                          {ALL_TYPES.map((t) => (
                            <option key={t} value={t}>
                              {EVENT_TYPE_LABELS[t]}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Katılım Formatı *
                        </label>
                        <select
                          value={format}
                          onChange={(e) =>
                            setFormat(e.target.value as EventFormat)
                          }
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        >
                          <option value="in_person">Fiziksel</option>
                          <option value="online">Online</option>
                          <option value="hybrid">Hibrit (Fiziksel + Online)</option>
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Şehir *
                        </label>
                        <select
                          disabled={format === "online"}
                          value={format === "online" ? "Online" : city}
                          onChange={(e) => setCity(e.target.value)}
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 disabled:opacity-50 focus:outline-none focus:border-emerald-500"
                        >
                          {TR_CITIES.map((c) => (
                            <option key={c} value={c}>
                              {c}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Kimler Katılabilir? *
                        </label>
                        <select
                          value={eligibility}
                          onChange={(e) =>
                            setEligibility(e.target.value as Eligibility)
                          }
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        >
                          {(Object.keys(ELIGIBILITY_LABELS) as Eligibility[]).map(
                            (el) => (
                              <option key={el} value={el}>
                                {ELIGIBILITY_LABELS[el]}
                              </option>
                            )
                          )}
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Son Başvuru Tarihi *
                        </label>
                        <input
                          required
                          type="date"
                          value={applicationDeadline}
                          onChange={(e) =>
                            setApplicationDeadline(e.target.value)
                          }
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="block text-xs font-medium text-zinc-300 mb-1">
                            Başlangıç *
                          </label>
                          <input
                            required
                            type="date"
                            value={eventStartDate}
                            onChange={(e) => setEventStartDate(e.target.value)}
                            className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-2.5 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-medium text-zinc-300 mb-1">
                            Bitiş *
                          </label>
                          <input
                            required
                            type="date"
                            value={eventEndDate}
                            onChange={(e) => setEventEndDate(e.target.value)}
                            className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-2.5 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                          />
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="block text-xs font-medium text-zinc-300 mb-1">
                            Min. Ekip *
                          </label>
                          <input
                            required
                            type="number"
                            min={1}
                            max={10}
                            value={minTeamSize}
                            onChange={(e) =>
                              setMinTeamSize(Number(e.target.value))
                            }
                            className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-medium text-zinc-300 mb-1">
                            Max. Ekip *
                          </label>
                          <input
                            required
                            type="number"
                            min={1}
                            max={15}
                            value={maxTeamSize}
                            onChange={(e) =>
                              setMaxTeamSize(Number(e.target.value))
                            }
                            className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                          />
                        </div>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Başvuru Formu / Kayıt Linki *
                        </label>
                        <input
                          required
                          type="url"
                          value={applyUrl}
                          onChange={(e) => setApplyUrl(e.target.value)}
                          placeholder="https://forms.gle/... veya https://kommunity.com/..."
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                      </div>

                      <div className="sm:col-span-2">
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Ödül Özeti *
                        </label>
                        <input
                          required
                          type="text"
                          value={prizeSummary}
                          onChange={(e) => setPrizeSummary(e.target.value)}
                          placeholder="Örn: 100.000 TL Nakit Ödül + Staj Fırsatı + Sertifika"
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                        <div className="flex flex-wrap gap-2 mt-2">
                          {(
                            [
                              ["cash", "Nakit Ödül"],
                              ["internship", "Staj / İş"],
                              ["hardware", "Ekipman / Donanım"],
                              ["certificate", "Sertifika"],
                            ] as Array<[PrizeType, string]>
                          ).map(([key, label]) => (
                            <button
                              key={key}
                              type="button"
                              onClick={() => togglePrizeType(key)}
                              className={`px-2.5 py-1 rounded-lg text-xs border transition cursor-pointer ${
                                prizeTypes.includes(key)
                                  ? "bg-amber-500/20 border-amber-500/50 text-amber-200"
                                  : "bg-zinc-950 border-zinc-800 text-zinc-400"
                              }`}
                            >
                              {label}
                            </button>
                          ))}
                        </div>
                      </div>

                      <div className="sm:col-span-2">
                        <label className="block text-xs font-medium text-zinc-300 mb-1.5">
                          İlgili Yetenek Alanları (Ekipler bu etiketlerle eşleşir)
                        </label>
                        <div className="flex flex-wrap gap-2">
                          {ALL_SKILLS.map((s) => (
                            <button
                              key={s}
                              type="button"
                              onClick={() => toggleSkill(s)}
                              className={`px-3 py-1.5 rounded-full text-xs border transition cursor-pointer ${
                                skills.includes(s)
                                  ? "bg-emerald-500/20 border-emerald-500/60 text-emerald-200"
                                  : "bg-zinc-950 border-zinc-800 text-zinc-400"
                              }`}
                            >
                              {SKILL_LABELS[s]}
                            </button>
                          ))}
                        </div>
                      </div>

                      <div className="sm:col-span-2">
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Kısa Açıklama *
                        </label>
                        <textarea
                          required
                          rows={3}
                          value={description}
                          onChange={(e) => setDescription(e.target.value)}
                          placeholder="Yarışmanın teması, süresi ve katılımcıları nelerin beklediğini 2-3 cümleyle özetleyin..."
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
                        />
                      </div>
                    </div>
                  </div>

                  {submitError && (
                    <div className="rounded-xl bg-red-500/10 border border-red-500/30 px-4 py-3 text-xs text-red-300">
                      {submitError}
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={submitting}
                    className="w-full flex items-center justify-center gap-2 py-3 rounded-xl bg-emerald-500 text-zinc-950 font-bold text-sm hover:bg-emerald-400 disabled:opacity-50 transition cursor-pointer"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Linkler ve Bilgiler Doğrulanıyor...
                      </>
                    ) : (
                      <>
                        <ShieldCheck className="w-4 h-4" />
                        Doğrulamaya Gönder &amp; Yayın Talebi Oluştur
                      </>
                    )}
                  </button>
                </form>
              </>
            )}
          </div>

          {/* Right sidebar: Anti-Fake Rules + Tracking Lookup */}
          <aside className="space-y-5">
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5 space-y-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <ShieldCheck className="w-5 h-5 text-emerald-400" />
                <span>Sahte Hackathon Koruması Nasıl Çalışır?</span>
              </div>
              <ul className="space-y-3 text-xs text-zinc-400">
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-zinc-200">Canlı Link Doğrulaması:</strong>{" "}
                    Başvuru formunuzun gerçekten açıldığı ve güvenilir bir platformda
                    olduğu sunucu tarafında kontrol edilir.
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-zinc-200">
                      .edu.tr &amp; Kurumsal E-posta Skoru:
                    </strong>{" "}
                    Üniversite veya şirket mailiyle yapılan başvurular yüksek güven
                    skoru alarak öncelikli onaylanır.
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-zinc-200">
                      AI Dolandırıcılık &amp; Spam Filtresi:
                    </strong>{" "}
                    Şüpheli ücret/IBAN talebi, mükerrer ilan veya geçmiş tarihli
                    duyurular otomatik reddedilir.
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-zinc-200">Önce Onay, Sonra Yayın:</strong>{" "}
                    Hiçbir gönderim moderatör doğrulaması olmadan ana listeye düşmez.
                  </span>
                </li>
              </ul>
            </div>

            {/* Tracking Status Checker */}
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <Clock className="w-4 h-4 text-cyan-400" />
                <span>Başvuru Durumu Sorgula</span>
              </div>
              <form onSubmit={handleLookup} className="flex gap-2">
                <input
                  type="text"
                  value={lookupId}
                  onChange={(e) => setLookupId(e.target.value)}
                  placeholder="HR-XXXX"
                  className="flex-1 rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs font-mono uppercase text-zinc-100 focus:outline-none focus:border-cyan-500"
                />
                <button
                  type="submit"
                  disabled={lookupLoading}
                  className="px-3 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-100 text-xs font-medium transition cursor-pointer"
                >
                  <Search className="w-4 h-4" />
                </button>
              </form>

              {lookupError && (
                <div className="text-xs text-rose-400">{lookupError}</div>
              )}

              {lookupResult && (
                <div className="rounded-xl bg-zinc-950 border border-zinc-800 p-3 space-y-1.5 text-xs">
                  <div className="font-semibold text-white">
                    {lookupResult.title}
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-zinc-400">Durum:</span>
                    <span
                      className={`font-semibold ${
                        lookupResult.status === "approved"
                          ? "text-emerald-400"
                          : lookupResult.status === "rejected"
                          ? "text-rose-400"
                          : "text-amber-400"
                      }`}
                    >
                      {lookupResult.status === "approved"
                        ? "Onaylandı & Yayında"
                        : lookupResult.status === "rejected"
                        ? "Reddedildi"
                        : "İnceleme Bekliyor"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-zinc-400">Güven Skoru:</span>
                    <span className="text-zinc-200 font-mono">
                      {lookupResult.trustScore}/100
                    </span>
                  </div>
                  {lookupResult.reviewNote && (
                    <div className="text-zinc-400 pt-1 border-t border-zinc-800">
                      Not: {lookupResult.reviewNote}
                    </div>
                  )}
                </div>
              )}
            </div>
          </aside>
        </div>
      </main>
    </div>
  );
}
