"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  Radar,
  Users,
  MapPin,
  Trophy,
  Calendar,
  ExternalLink,
  CheckCircle2,
  AlertTriangle,
  Sparkles,
  Search,
  Radio,
  Database,
  Clock,
  SlidersHorizontal,
  Megaphone,
  ShieldCheck,
  ArrowRight,
} from "lucide-react";
import {
  Eligibility,
  EventType,
  HackathonEvent,
  SkillTag,
  TeamProfile,
} from "@/types/event";
import {
  ELIGIBILITY_LABELS,
  EVENT_TYPE_LABELS,
  SKILL_LABELS,
  SOURCE_LABELS,
  formatDateTR,
  matchEventToTeam,
} from "@/lib/matcher";
import { TR_CITIES } from "@/lib/cities";
import { SubmitPosterModal } from "./SubmitPosterModal";

interface Props {
  initialEvents: HackathonEvent[];
  trackedClubsCount: number;
}

const CITIES = ["Hepsi", ...TR_CITIES];

const ALL_SKILLS = Object.keys(SKILL_LABELS) as SkillTag[];
const ALL_TYPES = Object.keys(EVENT_TYPE_LABELS) as EventType[];
const PREFS_COOKIE_NAME = "hackaton_radar_prefs";
const PREFS_MAX_AGE_SECONDS = 60 * 60 * 24 * 180; // 180 gün

const DEFAULT_PROFILE: TeamProfile = {
  teamSize: 3,
  level: "university",
  city: "Hepsi",
  preferOnline: false,
  skills: [],
  eventTypes: [],
  prioritizeCashPrize: false,
};

function sanitizeProfile(raw: unknown): TeamProfile | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  const validLevels: Eligibility[] = ["all", "university", "high_school", "professionals"];
  const teamSize =
    typeof r.teamSize === "number" && r.teamSize >= 1 && r.teamSize <= 6
      ? Math.round(r.teamSize)
      : DEFAULT_PROFILE.teamSize;
  const level =
    typeof r.level === "string" && validLevels.includes(r.level as Eligibility)
      ? (r.level as Eligibility)
      : DEFAULT_PROFILE.level;
  const city =
    typeof r.city === "string" && CITIES.includes(r.city)
      ? r.city
      : DEFAULT_PROFILE.city;
  const skills = Array.isArray(r.skills)
    ? r.skills.filter((s): s is SkillTag => typeof s === "string" && ALL_SKILLS.includes(s as SkillTag))
    : [];
  const eventTypes = Array.isArray(r.eventTypes)
    ? r.eventTypes.filter((t): t is EventType => typeof t === "string" && ALL_TYPES.includes(t as EventType))
    : [];

  return {
    teamSize,
    level,
    city,
    preferOnline: Boolean(r.preferOnline),
    skills,
    eventTypes,
    prioritizeCashPrize: Boolean(r.prioritizeCashPrize),
  };
}

function readSavedProfile(): TeamProfile | null {
  try {
    const match = document.cookie
      .split("; ")
      .find((row) => row.startsWith(`${PREFS_COOKIE_NAME}=`));
    if (match) {
      const encoded = match.slice(PREFS_COOKIE_NAME.length + 1);
      const parsed = sanitizeProfile(JSON.parse(decodeURIComponent(encoded)));
      if (parsed) return parsed;
    }
    const ls = window.localStorage.getItem(PREFS_COOKIE_NAME);
    if (ls) return sanitizeProfile(JSON.parse(ls));
  } catch {
    // Ignore malformed cookie/storage
  }
  return null;
}

function writeSavedProfile(profile: TeamProfile): void {
  try {
    const json = JSON.stringify(profile);
    const secureFlag = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${PREFS_COOKIE_NAME}=${encodeURIComponent(json)}; Path=/; Max-Age=${PREFS_MAX_AGE_SECONDS}; SameSite=Lax${secureFlag}`;
    window.localStorage.setItem(PREFS_COOKIE_NAME, json);
  } catch {
    // Ignore storage quota/privacy mode errors
  }
}

export function RadarApp({ initialEvents, trackedClubsCount }: Props) {
  const [events, setEvents] = useState<HackathonEvent[]>(initialEvents);
  const [storageMode, setStorageMode] = useState<
    "neon_postgres" | "vercel_blob" | "json_fallback"
  >("json_fallback");
  const [searchQuery, setSearchQuery] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [nowMs, setNowMs] = useState<number | null>(null);

  useEffect(() => {
    setNowMs(Date.now());
    fetch("/api/events")
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data?.events?.length) {
          setEvents(data.events);
        }
        if (data?.storageMode) {
          setStorageMode(data.storageMode);
        }
      })
      .catch(() => {});
  }, []);

  const [profile, setProfile] = useState<TeamProfile>(DEFAULT_PROFILE);
  const prefsHydratedRef = useRef(false);

  useEffect(() => {
    const saved = readSavedProfile();
    if (saved) {
      setProfile(saved);
    }
    prefsHydratedRef.current = true;
  }, []);

  useEffect(() => {
    if (!prefsHydratedRef.current) return;
    writeSavedProfile(profile);
  }, [profile]);

  const toggleSkill = (skill: SkillTag) => {
    setProfile((prev) => ({
      ...prev,
      skills: prev.skills.includes(skill)
        ? prev.skills.filter((s) => s !== skill)
        : [...prev.skills, skill],
    }));
  };

  const toggleEventType = (type: EventType) => {
    setProfile((prev) => ({
      ...prev,
      eventTypes: prev.eventTypes.includes(type)
        ? prev.eventTypes.filter((t) => t !== type)
        : [...prev.eventTypes, type],
    }));
  };

  const rankedMatches = useMemo(() => {
    const q = searchQuery.trim().toLocaleLowerCase("tr-TR");
    return events
      .filter((ev) => {
        if (!q) return true;
        return (
          ev.title.toLocaleLowerCase("tr-TR").includes(q) ||
          ev.organizer.toLocaleLowerCase("tr-TR").includes(q) ||
          ev.city.toLocaleLowerCase("tr-TR").includes(q) ||
          ev.description.toLocaleLowerCase("tr-TR").includes(q)
        );
      })
      .map((ev) => matchEventToTeam(ev, profile, nowMs))
      // 2 günden fazla süresi dolmuş olanları komple gizle
      .filter((m) => m.daysLeft === null || m.daysLeft >= -2)
      .sort((a, b) => {
        // 1. Süresi dolanları (daysLeft < 0) her zaman listenin en altına al
        const aExpired = a.daysLeft !== null && a.daysLeft < 0 ? 1 : 0;
        const bExpired = b.daysLeft !== null && b.daysLeft < 0 ? 1 : 0;
        if (aExpired !== bExpired) return aExpired - bExpired;

        // 2. Belirli bir şehir seçildiyse: Seçilen şehir (0) > Online/Hibrit (1) > Diğer şehirler (2)
        if (profile.city !== "Hepsi") {
          const sel = profile.city.toLocaleLowerCase("tr-TR");
          const cityRank = (ev: HackathonEvent): number => {
            const c = ev.city.toLocaleLowerCase("tr-TR");
            if (profile.city === "Online") {
              if (ev.format === "online" || c === "online") return 0;
              if (ev.format === "hybrid") return 1;
              return 2;
            }
            if (c === sel || c.includes(sel)) return 0;
            if (ev.format === "online" || c === "online" || ev.format === "hybrid") return 1;
            return 2;
          };
          const rankDiff = cityRank(a.event) - cityRank(b.event);
          if (rankDiff !== 0) return rankDiff;
        }

        return (
          b.score - a.score || (a.daysLeft ?? 999) - (b.daysLeft ?? 999)
        );
      });
  }, [events, profile, searchQuery, nowMs]);

  const activeMatches = rankedMatches.filter(
    (m) => m.daysLeft === null || m.daysLeft >= 0
  );
  const highMatchCount = activeMatches.filter((m) => m.score >= 75).length;

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-zinc-800/80 bg-zinc-950/85 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-2 sm:gap-4">
          <div className="flex items-center gap-1.5 sm:gap-2.5 min-w-0">
            <img
              src="/logo-icon.svg"
              alt="HackatonRadar Logo"
              className="w-8 h-8 sm:w-10 sm:h-10 shrink-0 object-contain drop-shadow-[0_0_10px_rgba(34,197,94,0.45)]"
            />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="font-black italic tracking-tight text-white text-sm sm:text-base whitespace-nowrap">
                  Hackaton<span className="text-emerald-400">Radar</span>
                </span>
                <span className="hidden sm:inline-flex text-[11px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  TR
                </span>
              </div>
              <p className="text-xs text-zinc-400 hidden sm:block">
                Türkiye Hackathon, Game Jam, Ideathon &amp; CTF Ekip Eşleştirici
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-3 shrink-0">
            <div className="hidden lg:flex items-center gap-2 text-xs text-zinc-400 bg-zinc-900 border border-zinc-800 px-3 py-1.5 rounded-full">
              <Radio className="w-3.5 h-3.5 text-pink-400" />
              <span>
                <strong className="text-zinc-200">{trackedClubsCount}</strong> TR Kulübü
                {storageMode === "neon_postgres"
                  ? " • Neon DB Aktif"
                  : storageMode === "vercel_blob"
                  ? " • Vercel Cloud DB Aktif"
                  : " • $0 Radar"}
              </span>
            </div>
            <Link
              href="/duyur"
              className="flex items-center gap-1 sm:gap-1.5 px-2.5 py-1.5 sm:px-3.5 sm:py-2 rounded-lg sm:rounded-xl border border-cyan-500/40 bg-cyan-500/10 text-cyan-200 font-semibold text-[11px] sm:text-sm whitespace-nowrap hover:bg-cyan-500/20 transition"
            >
              <Megaphone className="w-3.5 h-3.5 sm:w-4 sm:h-4 shrink-0" />
              <span className="hidden sm:inline">Hackathon Duyur</span>
              <span className="sm:hidden">Duyur</span>
            </Link>
            <button
              onClick={() => setModalOpen(true)}
              className="flex items-center gap-1 sm:gap-1.5 px-2.5 py-1.5 sm:px-3.5 sm:py-2 rounded-lg sm:rounded-xl bg-emerald-500 text-zinc-950 font-semibold text-[11px] sm:text-sm whitespace-nowrap hover:bg-emerald-400 transition cursor-pointer"
            >
              <Sparkles className="w-3.5 h-3.5 sm:w-4 sm:h-4 shrink-0" />
              <span className="hidden sm:inline">Afiş Bildir (AI)</span>
              <span className="sm:hidden">Afiş AI</span>
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-8">
        {/* Hero + Team Matcher Card */}
        <section className="rounded-2xl border border-zinc-800 bg-gradient-to-b from-zinc-900/90 to-zinc-900/40 p-6 sm:p-8 shadow-xl">
          <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4 mb-6">
            <div>
              <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-white">
                Ekibini tanımla, sana en uygun yarışmaları anında bul.
              </h1>
              <p className="text-sm sm:text-base text-zinc-400 mt-1.5 max-w-2xl">
                Türkiye&apos;deki {trackedClubsCount} üniversite kulübü (Link-in-Bio + Instagram
                Delta Radar), 57 GDG Türkiye şubesi, Luma, Devpost, CTFtime, Itch.io,
                MLH, TEKNOFEST ve açık Telegram kanallarından saatlik doğrulamalı eşleştirme.
              </p>
            </div>
            <div className="flex items-center gap-3 shrink-0">
              <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 px-4 py-2.5 text-center">
                <div className="text-xl font-bold text-emerald-400">
                  {highMatchCount}
                </div>
                <div className="text-[11px] text-zinc-400">Yüksek Uyum</div>
              </div>
              <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 px-4 py-2.5 text-center">
                <div className="text-xl font-bold text-white">
                  {activeMatches.length}
                </div>
                <div className="text-[11px] text-zinc-400">Aktif Yarışma</div>
              </div>
            </div>
          </div>

          {/* Interactive Team Profile Builder */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-5">
            {/* Team Size */}
            <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 p-4">
              <label className="flex items-center gap-2 text-xs font-medium text-zinc-400 mb-2.5">
                <Users className="w-4 h-4 text-emerald-400" />
                Ekip Kişi Sayısı:{" "}
                <strong className="text-white">{profile.teamSize} kişi</strong>
              </label>
              <div className="flex gap-1.5">
                {[1, 2, 3, 4, 5, 6].map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => setProfile((p) => ({ ...p, teamSize: n }))}
                    className={`flex-1 py-1.5 rounded-lg text-sm font-semibold transition cursor-pointer ${
                      profile.teamSize === n
                        ? "bg-emerald-500 text-zinc-950"
                        : "bg-zinc-900 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                    }`}
                  >
                    {n === 6 ? "6+" : n}
                  </button>
                ))}
              </div>
            </div>

            {/* Level */}
            <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 p-4">
              <label className="flex items-center gap-2 text-xs font-medium text-zinc-400 mb-2.5">
                <SlidersHorizontal className="w-4 h-4 text-emerald-400" />
                Ekip Seviyesi
              </label>
              <select
                value={profile.level}
                onChange={(e) =>
                  setProfile((p) => ({
                    ...p,
                    level: e.target.value as Eligibility,
                  }))
                }
                className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
              >
                {(Object.keys(ELIGIBILITY_LABELS) as Eligibility[]).map(
                  (lvl) => (
                    <option key={lvl} value={lvl}>
                      {ELIGIBILITY_LABELS[lvl]}
                    </option>
                  )
                )}
              </select>
            </div>

            {/* City */}
            <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 p-4">
              <label className="flex items-center gap-2 text-xs font-medium text-zinc-400 mb-2.5">
                <MapPin className="w-4 h-4 text-emerald-400" />
                Şehir / Katılım Tercihi
              </label>
              <select
                value={profile.city}
                onChange={(e) =>
                  setProfile((p) => ({
                    ...p,
                    city: e.target.value,
                    preferOnline: e.target.value === "Online",
                  }))
                }
                className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-sm text-zinc-100 focus:outline-none focus:border-emerald-500"
              >
                {CITIES.map((city) => (
                  <option key={city} value={city}>
                    {city}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Skills Multi-Select */}
          <div className="space-y-2.5 mb-5">
            <div className="text-xs font-medium text-zinc-400">
              Ekibinizin Güçlü Alanları (Birden fazla seçebilirsiniz)
            </div>
            <div className="flex flex-wrap gap-2">
              {ALL_SKILLS.map((skill) => {
                const active = profile.skills.includes(skill);
                return (
                  <button
                    key={skill}
                    type="button"
                    onClick={() => toggleSkill(skill)}
                    className={`px-3 py-1.5 rounded-full text-xs font-medium border transition cursor-pointer ${
                      active
                        ? "bg-emerald-500/20 border-emerald-500/60 text-emerald-200"
                        : "bg-zinc-950/70 border-zinc-800 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                    }`}
                  >
                    {SKILL_LABELS[skill]}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Bottom Filter Row: Event Types + Cash Toggle + Search */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pt-4 border-t border-zinc-800/80">
            <div className="flex flex-wrap items-center gap-2">
              {ALL_TYPES.map((t) => {
                const active = profile.eventTypes.includes(t);
                return (
                  <button
                    key={t}
                    type="button"
                    onClick={() => toggleEventType(t)}
                    className={`px-3 py-1 rounded-lg text-xs font-medium border transition cursor-pointer ${
                      active
                        ? "bg-cyan-500/20 border-cyan-500/50 text-cyan-200"
                        : "bg-zinc-900 border-zinc-800 text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {EVENT_TYPE_LABELS[t]}
                  </button>
                );
              })}

              <label className="inline-flex items-center gap-2 ml-2 text-xs text-zinc-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={profile.prioritizeCashPrize}
                  onChange={(e) =>
                    setProfile((p) => ({
                      ...p,
                      prioritizeCashPrize: e.target.checked,
                    }))
                  }
                  className="rounded border-zinc-700 bg-zinc-900 accent-emerald-500"
                />
                Nakit Ödül Öncelikli
              </label>
            </div>

            <div className="relative w-full md:w-64">
              <Search className="w-4 h-4 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Kulüp, şehir veya konu ara..."
                className="w-full rounded-xl border border-zinc-800 bg-zinc-950 pl-9 pr-3 py-1.5 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:border-emerald-500"
              />
            </div>
          </div>
        </section>

        {/* Ranked Event Cards Grid */}
        <section className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {rankedMatches.map(({ event, score, reasons, warnings, daysLeft }) => {
            const isExpired = daysLeft !== null && daysLeft < 0;
            const scoreStyle = isExpired
              ? "bg-zinc-800/80 text-zinc-500 border-zinc-700"
              : score >= 80
              ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
              : score >= 60
              ? "bg-amber-500/15 text-amber-300 border-amber-500/40"
              : "bg-zinc-800 text-zinc-400 border-zinc-700";

            return (
              <article
                key={event.id}
                className={`group rounded-2xl border p-5 flex flex-col justify-between gap-4 transition ${
                  isExpired
                    ? "border-zinc-800/60 bg-zinc-900/30 opacity-60 hover:opacity-85"
                    : "border-zinc-800/90 bg-zinc-900/60 hover:border-zinc-700"
                }`}
              >
                <div className="space-y-3">
                  {/* Top Badges Row */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold border ${scoreStyle}`}
                      >
                        %{score} Uyumlu
                      </span>
                      <span className="px-2.5 py-1 rounded-full text-xs font-medium bg-zinc-800 text-zinc-200">
                        {EVENT_TYPE_LABELS[event.type]}
                      </span>
                      {event.isVerified && (
                        <span
                          title="Doğrulanmış yarışma"
                          className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-sky-500/15 text-sky-300 border border-sky-400/40"
                        >
                          <ShieldCheck className="w-3.5 h-3.5 text-sky-400" />
                          Doğrulanmış
                        </span>
                      )}
                      {event.deadlineExtended && (
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                          Süre Uzatıldı
                        </span>
                      )}
                    </div>

                    <div
                      className={`flex items-center gap-1 text-xs font-mono shrink-0 ${
                        isExpired
                          ? "text-zinc-500 font-semibold"
                          : daysLeft !== null && daysLeft <= 5
                          ? "text-rose-400 font-semibold"
                          : "text-zinc-400"
                      }`}
                    >
                      <Clock className="w-3.5 h-3.5" />
                      {daysLeft === null
                        ? formatDateTR(event.applicationDeadline)
                        : daysLeft > 0
                        ? `Son ${daysLeft} gün`
                        : daysLeft === 0
                        ? "Son gün (Bugün)"
                        : "Süresi Doldu"}
                    </div>
                  </div>

                  {/* Title & Organizer */}
                  <div>
                    <h2 className="text-lg font-bold text-white group-hover:text-emerald-300 transition">
                      {event.title}
                    </h2>
                    <p className="text-xs text-zinc-400 mt-0.5">
                      {event.organizer}
                    </p>
                  </div>

                  <p className="text-sm text-zinc-300 leading-relaxed">
                    {event.description}
                  </p>

                  {/* Key Metadata Pills */}
                  <div className="grid grid-cols-2 gap-2 text-xs text-zinc-300 pt-1">
                    <div className="flex items-center gap-1.5">
                      <MapPin className="w-3.5 h-3.5 text-zinc-500 shrink-0" />
                      <span>
                        {event.city}{" "}
                        {event.format === "hybrid"
                          ? "(Hibrit)"
                          : event.format === "online"
                          ? ""
                          : "(Fiziksel)"}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Users className="w-3.5 h-3.5 text-zinc-500 shrink-0" />
                      <span>
                        {event.minTeamSize}–{event.maxTeamSize} kişi •{" "}
                        {ELIGIBILITY_LABELS[event.eligibility]}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Calendar className="w-3.5 h-3.5 text-zinc-500 shrink-0" />
                      <span>Son Başvuru: {formatDateTR(event.applicationDeadline)}</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Trophy className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                      <span className="truncate" title={event.prizeSummary}>
                        {event.prizeSummary}
                      </span>
                    </div>
                  </div>

                  {/* Match Reasons & Warnings */}
                  <div className="space-y-1.5 pt-2 border-t border-zinc-800/70">
                    {reasons.map((r, i) => (
                      <div
                        key={i}
                        className="flex items-center gap-1.5 text-xs text-emerald-300/90"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                        <span>{r}</span>
                      </div>
                    ))}
                    {warnings.map((w, i) => (
                      <div
                        key={i}
                        className="flex items-center gap-1.5 text-xs text-amber-300/90"
                      >
                        <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                        <span>{w}</span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Card Footer: Source & Apply CTA */}
                <div className="flex items-center justify-between gap-3 pt-3 border-t border-zinc-800/80">
                  <div className="flex items-center gap-1.5 text-[11px] text-zinc-400">
                    <Database className="w-3.5 h-3.5 text-zinc-500" />
                    <span>
                      {SOURCE_LABELS[event.sourcePlatform] ||
                        event.sourcePlatform}
                      {event.sourceHandle ? ` • ${event.sourceHandle}` : ""}
                    </span>
                  </div>

                  <a
                    href={event.applyUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-zinc-100 text-zinc-950 font-semibold text-xs hover:bg-emerald-400 transition"
                  >
                    <span>Başvur / İncele</span>
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                </div>
              </article>
            );
          })}
        </section>

        {/* Organizer Callout Banner */}
        <section className="rounded-2xl border border-cyan-500/30 bg-gradient-to-r from-cyan-500/10 via-zinc-900 to-emerald-500/10 p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-cyan-300 text-xs font-semibold uppercase tracking-wider">
              <Megaphone className="w-4 h-4" />
              <span>Üniversite Kulüpleri, Teknoparklar &amp; Şirketler İçin</span>
            </div>
            <h2 className="text-lg sm:text-xl font-bold text-white">
              Hackathon, Game Jam veya CTF mi düzenliyorsun?
            </h2>
            <p className="text-sm text-zinc-400 max-w-2xl">
              Yarışmanı ister afiş yükleyip 5 saniyede AI ile doldur, ister manuel
              gönder. Otomatik güvenlik doğrulamasından geçip{" "}
              <strong className="text-sky-300">Doğrulanmış Organizatör</strong> rozetiyle Türkiye genelindeki
              binlerce katılımcı ekibe ücretsiz ulaş.
            </p>
          </div>
          <Link
            href="/duyur"
            className="shrink-0 inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-cyan-400 text-zinc-950 font-bold text-sm hover:bg-cyan-300 transition"
          >
            <span>Yarışmanı Ücretsiz Duyur</span>
            <ArrowRight className="w-4 h-4" />
          </Link>
        </section>

        {/* $0 Architecture Transparency Footer */}
        <footer className="rounded-2xl border border-zinc-800/80 bg-zinc-900/40 p-5 flex flex-col md:flex-row items-start md:items-center justify-between gap-4 text-xs text-zinc-400">
          <div className="space-y-1">
            <div className="font-semibold text-zinc-200">
              Türkiye&apos;nin Doğrulanmış Hackathon &amp; Yarışma Merkezi
            </div>
            <p>
              Çok katmanlı sahte ilan koruması (Canlı Link Doğrulaması + .edu.tr/Kurumsal
              E-posta Skoru + AI Dolandırıcılık Taraması + Moderatör Onayı) • {trackedClubsCount} TR
              kulübü • CTFtime • GDG • Itch.io.
            </p>
          </div>
          <div className="flex items-center gap-4 shrink-0">
            <Link href="/duyur" className="text-zinc-300 hover:text-white underline">
              Organizatör Portalı
            </Link>
            <Link href="/admin" className="text-zinc-500 hover:text-zinc-300">
              Moderasyon
            </Link>
          </div>
        </footer>
      </main>

      <SubmitPosterModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
      />
    </div>
  );
}
