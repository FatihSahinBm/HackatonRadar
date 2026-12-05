"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import Script from "next/script";
import {
  ShieldCheck,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  ExternalLink,
  Loader2,
  ArrowLeft,
  RefreshCw,
  LogOut,
  ShieldAlert,
} from "lucide-react";
import { EventSubmission } from "@/types/event";
import { formatDateTR } from "@/lib/matcher";

interface AdminUser {
  email: string;
  name: string;
  picture?: string;
}

declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize: (opts: {
            client_id: string;
            callback: (res: { credential?: string }) => void;
          }) => void;
          renderButton: (
            el: HTMLElement,
            opts: Record<string, unknown>
          ) => void;
          disableAutoSelect: () => void;
        };
      };
    };
  }
}

const GOOGLE_CLIENT_ID =
  process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ||
  "26181784006-8jpjghvn8s7727dqhlks8p1qqrdfs6q2.apps.googleusercontent.com";

export default function AdminModerationPage() {
  const [admin, setAdmin] = useState<AdminUser | null>(null);
  const [checkingSession, setCheckingSession] = useState(true);
  const [gisReady, setGisReady] = useState(false);
  const [loading, setLoading] = useState(false);
  const [actionLoadingId, setActionLoadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submissions, setSubmissions] = useState<EventSubmission[]>([]);
  const [filter, setFilter] = useState<
    "pending" | "approved" | "rejected" | "all"
  >("pending");
  const googleBtnRef = useRef<HTMLDivElement | null>(null);

  const loadSubmissions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/admin/submissions");
      const data = await res.json();
      if (!res.ok) {
        setError(data.error || "Yetkisiz erişim.");
        setAdmin(null);
        return;
      }
      setSubmissions(data.submissions || []);
    } catch {
      setError("Sunucuya bağlanılamadı.");
    } finally {
      setLoading(false);
    }
  }, []);

  const handleGoogleCredential = useCallback(
    async (response: { credential?: string }) => {
      if (!response.credential) {
        setError("Google giriş jetonu alınamadı.");
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const res = await fetch("/api/admin/auth", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ credential: response.credential }),
        });
        const data = await res.json();
        if (!res.ok || !data.authenticated) {
          setError(data.error || "Bu hesap moderatör listesinde değil.");
          setAdmin(null);
          return;
        }
        setAdmin(data.user);
        await loadSubmissions();
      } catch {
        setError("Google doğrulama isteği başarısız oldu.");
      } finally {
        setLoading(false);
      }
    },
    [loadSubmissions]
  );

  // Check existing HttpOnly session cookie on load
  useEffect(() => {
    fetch("/api/admin/auth")
      .then((res) => (res.ok ? res.json() : { authenticated: false }))
      .then(async (data) => {
        if (data.authenticated && data.user) {
          setAdmin(data.user);
          await loadSubmissions();
        }
      })
      .catch(() => {})
      .finally(() => setCheckingSession(false));
  }, [loadSubmissions]);

  // Render Google Sign-In button once GIS script is loaded and user is logged out
  useEffect(() => {
    if (checkingSession || admin || !gisReady || !googleBtnRef.current) return;
    if (!window.google?.accounts?.id) return;

    window.google.accounts.id.initialize({
      client_id: GOOGLE_CLIENT_ID,
      callback: handleGoogleCredential,
    });
    googleBtnRef.current.innerHTML = "";
    window.google.accounts.id.renderButton(googleBtnRef.current, {
      theme: "filled_black",
      size: "large",
      shape: "pill",
      text: "signin_with",
      locale: "tr",
      width: 300,
    });
  }, [checkingSession, admin, gisReady, handleGoogleCredential]);

  const handleLogout = async () => {
    await fetch("/api/admin/auth", { method: "DELETE" });
    window.google?.accounts?.id?.disableAutoSelect();
    setAdmin(null);
    setSubmissions([]);
    setError(null);
  };

  const handleDecision = async (
    trackingId: string,
    decision: "approved" | "rejected"
  ) => {
    let reviewNote = "";
    if (decision === "rejected") {
      reviewNote =
        window.prompt(
          "Reddetme nedeni (opsiyonel — başvuru takip ekranında görünür):"
        ) || "Resmi duyuru doğrulanamadı.";
    }

    setActionLoadingId(trackingId);
    try {
      const res = await fetch("/api/admin/submissions", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ trackingId, decision, reviewNote }),
      });
      if (res.ok) {
        await loadSubmissions();
      }
    } finally {
      setActionLoadingId(null);
    }
  };

  const filtered = submissions.filter((s) =>
    filter === "all" ? true : s.status === filter
  );
  const pendingCount = submissions.filter((s) => s.status === "pending").length;

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <Script
        src="https://accounts.google.com/gsi/client"
        strategy="afterInteractive"
        onLoad={() => setGisReady(true)}
      />

      <header className="border-b border-zinc-800 bg-zinc-950/90">
        <div className="max-w-5xl mx-auto px-3 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-2 sm:gap-3">
          <div className="flex items-center gap-1.5 sm:gap-2.5 min-w-0">
            <img
              src="/logo-icon.svg"
              alt="HackatonRadar Logo"
              className="w-8 h-8 sm:w-9 sm:h-9 shrink-0 object-contain drop-shadow-[0_0_8px_rgba(34,197,94,0.45)]"
            />
            <span className="font-bold text-white text-sm sm:text-base whitespace-nowrap truncate">
              <span className="italic font-black">
                Hackaton<span className="text-emerald-400">Radar</span>
              </span>
              <span className="hidden sm:inline"> • Doğrulama &amp; Moderasyon</span>
              <span className="sm:hidden text-xs font-normal text-zinc-400"> • Admin</span>
            </span>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-3 shrink-0">
            {admin && (
              <div className="flex items-center gap-1.5 sm:gap-2 text-xs text-zinc-300 bg-zinc-900 border border-zinc-800 px-2.5 sm:px-3 py-1.5 rounded-full">
                <span className="hidden sm:inline">{admin.email}</span>
                <button
                  onClick={handleLogout}
                  title="Çıkış Yap"
                  className="text-zinc-400 hover:text-rose-400 transition cursor-pointer"
                >
                  <LogOut className="w-3.5 h-3.5" />
                </button>
              </div>
            )}
            <Link
              href="/"
              className="flex items-center gap-1 sm:gap-1.5 text-[11px] sm:text-xs text-zinc-300 hover:text-white px-2.5 sm:px-3 py-1.5 rounded-lg sm:rounded-xl border border-zinc-800 whitespace-nowrap"
            >
              <ArrowLeft className="w-3.5 h-3.5 sm:w-4 sm:h-4 shrink-0" />
              Ana Sayfa
            </Link>
          </div>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 sm:px-6 py-8">
        {checkingSession ? (
          <div className="flex items-center justify-center py-24 text-zinc-400 text-sm gap-2">
            <Loader2 className="w-4 h-4 animate-spin" />
            Oturum kontrol ediliyor...
          </div>
        ) : !admin ? (
          <div className="max-w-md mx-auto mt-12 rounded-2xl border border-zinc-800 bg-zinc-900/70 p-7 space-y-5 text-center">
            <div className="w-12 h-12 mx-auto rounded-2xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center">
              <ShieldCheck className="w-6 h-6 text-emerald-400" />
            </div>

            <div className="space-y-1.5">
              <h1 className="text-lg font-bold text-white">
                Yetkili Moderatör Girişi
              </h1>
              <p className="text-xs text-zinc-400 leading-relaxed">
                Bu panele yalnızca <strong>izinli (whitelist) Google hesapları</strong>{" "}
                erişebilir. Şifre kullanılmaz; kimliğiniz sunucuda Google ID
                Token ile doğrulanır.
              </p>
            </div>

            <div className="flex justify-center pt-1">
              {loading ? (
                <div className="flex items-center gap-2 text-xs text-emerald-300 py-2">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Google hesabı doğrulanıyor...
                </div>
              ) : (
                <div ref={googleBtnRef} className="min-h-[44px]" />
              )}
            </div>

            {error && (
              <div className="flex items-start gap-2 text-left text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3.5 py-2.5">
                <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
                <span>{error}</span>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex gap-2">
                {(
                  [
                    ["pending", `Bekleyen (${pendingCount})`],
                    ["approved", "Onaylanan"],
                    ["rejected", "Reddedilen"],
                    ["all", "Tümü"],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    onClick={() => setFilter(key)}
                    className={`px-3.5 py-1.5 rounded-xl text-xs font-medium border transition cursor-pointer ${
                      filter === key
                        ? "bg-emerald-500/20 border-emerald-500/50 text-emerald-200"
                        : "bg-zinc-900 border-zinc-800 text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              <button
                onClick={() => loadSubmissions()}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-zinc-800 bg-zinc-900 text-xs text-zinc-300 hover:text-white cursor-pointer"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                Yenile
              </button>
            </div>

            {filtered.length === 0 ? (
              <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-10 text-center text-sm text-zinc-400">
                Bu sekmede görüntülenecek başvuru yok.
              </div>
            ) : (
              <div className="space-y-4">
                {filtered.map((sub) => {
                  const score = sub.verification.trustScore;
                  const scoreBadge =
                    score >= 75
                      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
                      : score >= 45
                      ? "bg-amber-500/15 text-amber-300 border-amber-500/40"
                      : "bg-rose-500/15 text-rose-300 border-rose-500/40";

                  return (
                    <div
                      key={sub.trackingId}
                      className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5 space-y-4"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <div className="flex flex-wrap items-center gap-2 mb-1">
                            <span className="font-mono text-xs text-zinc-400">
                              {sub.trackingId}
                            </span>
                            <span
                              className={`px-2.5 py-0.5 rounded-full text-xs font-bold border ${scoreBadge}`}
                            >
                              Güven Skoru: {score}/100
                            </span>
                            <span className="px-2 py-0.5 rounded-full text-[11px] bg-zinc-800 text-zinc-300">
                              {sub.channel === "organizer_form"
                                ? "Organizatör Formu"
                                : "AI Afiş"}
                            </span>
                          </div>
                          <h3 className="text-lg font-bold text-white">
                            {sub.event.title}
                          </h3>
                          <p className="text-xs text-zinc-400">
                            {sub.event.organizer} • {sub.event.city} • Son
                            Başvuru: {formatDateTR(sub.event.applicationDeadline)}
                            {sub.organizerEmail
                              ? ` • E-posta: ${sub.organizerEmail}`
                              : ""}
                          </p>
                        </div>

                        {sub.status === "pending" ? (
                          <div className="flex gap-2">
                            <button
                              disabled={actionLoadingId === sub.trackingId}
                              onClick={() =>
                                handleDecision(sub.trackingId, "approved")
                              }
                              className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-500 text-zinc-950 font-semibold text-xs hover:bg-emerald-400 disabled:opacity-50 transition cursor-pointer"
                            >
                              <CheckCircle2 className="w-4 h-4" />
                              Onayla &amp; Yayına Al
                            </button>
                            <button
                              disabled={actionLoadingId === sub.trackingId}
                              onClick={() =>
                                handleDecision(sub.trackingId, "rejected")
                              }
                              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-rose-500/15 border border-rose-500/40 text-rose-300 font-semibold text-xs hover:bg-rose-500/25 disabled:opacity-50 transition cursor-pointer"
                            >
                              <XCircle className="w-4 h-4" />
                              Reddet
                            </button>
                          </div>
                        ) : (
                          <span
                            className={`px-3 py-1 rounded-full text-xs font-semibold ${
                              sub.status === "approved"
                                ? "bg-emerald-500/15 text-emerald-300"
                                : "bg-rose-500/15 text-rose-300"
                            }`}
                          >
                            {sub.status === "approved"
                              ? "Onaylandı & Yayında"
                              : "Reddedildi"}
                          </span>
                        )}
                      </div>

                      <p className="text-sm text-zinc-300">
                        {sub.event.description}
                      </p>

                      <div className="flex flex-wrap gap-3 text-xs">
                        <a
                          href={sub.proofUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-cyan-300 hover:underline"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                          Resmi Kanıt Linki: {sub.proofUrl}
                        </a>
                        <a
                          href={sub.event.applyUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-emerald-300 hover:underline"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                          Başvuru Linki: {sub.event.applyUrl}
                        </a>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-2 border-t border-zinc-800">
                        {sub.verification.checks.map((c) => (
                          <div
                            key={c.code}
                            className="flex items-start gap-2 text-xs rounded-lg bg-zinc-950/70 border border-zinc-800/80 px-3 py-2"
                          >
                            {c.status === "pass" ? (
                              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0 mt-0.5" />
                            ) : c.status === "warn" ? (
                              <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                            ) : (
                              <XCircle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
                            )}
                            <div>
                              <span className="font-medium text-zinc-200">
                                {c.label}:{" "}
                              </span>
                              <span className="text-zinc-400">{c.detail}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
