import {
  Eligibility,
  EventType,
  HackathonEvent,
  MatchResult,
  SkillTag,
  TeamProfile,
} from "@/types/event";

export const SKILL_LABELS: Record<SkillTag, string> = {
  ai_ml: "Yapay Zeka / LLM",
  web_mobile: "Web & Mobil",
  game_dev: "Oyun Geliştirme",
  cyber_ctf: "Siber Güvenlik / CTF",
  ideathon_biz: "Fikir & İş Geliştirme",
  data_science: "Veri Bilimi",
  hardware_iot: "Donanım / IoT / Robotik",
  web3_fintech: "Fintech & Web3",
};

export const EVENT_TYPE_LABELS: Record<EventType, string> = {
  hackathon: "Hackathon",
  game_jam: "Game Jam",
  ideathon: "Ideathon",
  ctf: "CTF",
  datathon: "Datathon",
};

export const ELIGIBILITY_LABELS: Record<Eligibility, string> = {
  all: "Herkese Açık",
  university: "Üniversite Öğrencileri",
  high_school: "Lise Öğrencileri",
  professionals: "Mezun / Profesyonel",
};

export const SOURCE_LABELS: Record<string, string> = {
  instagram_brightdata: "Instagram (Radar)",
  gdg_bevy: "GDG Türkiye API",
  ctftime: "CTFtime API",
  itchio: "Itch.io Jams",
  luma: "Luma API",
  devpost: "Devpost API",
  mlh: "MLH 2027",
  teknofest: "TEKNOFEST",
  link_in_bio: "Link-in-Bio Radar",
  google_news: "Google News TR",
  coderspace: "Coderspace",
  techcareer: "Techcareer",
  kommunity: "Kommunity",
  telegram: "Telegram Duyuru",
  community_submit: "Topluluk (Doğrulanmış)",
  organizer_portal: "Organizatör (Doğrulanmış)",
};

export function getDaysLeft(
  isoDate: string,
  referenceNowMs: number | null
): number | null {
  if (referenceNowMs === null || !isoDate) return null;
  // Calendar-day difference in Turkey time (UTC+3)
  const trNow = new Date(referenceNowMs + 3 * 60 * 60 * 1000);
  const todayUtcMidnight = Date.UTC(
    trNow.getUTCFullYear(),
    trNow.getUTCMonth(),
    trNow.getUTCDate()
  );
  const parts = isoDate.slice(0, 10).split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
  const targetUtcMidnight = Date.UTC(parts[0], parts[1] - 1, parts[2]);
  return Math.round((targetUtcMidnight - todayUtcMidnight) / (1000 * 60 * 60 * 24));
}

export function matchEventToTeam(
  event: HackathonEvent,
  profile: TeamProfile,
  referenceNowMs: number | null = null
): MatchResult {
  let score = 0;
  const reasons: string[] = [];
  const warnings: string[] = [];

  // 1. Skill Overlap (40 points)
  if (profile.skills.length === 0) {
    score += 28;
  } else {
    const matchedSkills = event.skills.filter((s) =>
      profile.skills.includes(s)
    );
    if (matchedSkills.length > 0) {
      const ratio = Math.min(
        1,
        matchedSkills.length / Math.min(profile.skills.length, event.skills.length)
      );
      score += Math.round(18 + ratio * 22);
      const labels = matchedSkills.slice(0, 2).map((s) => SKILL_LABELS[s]);
      reasons.push(`${labels.join(" + ")} yeteneklerinizle uyumlu`);
    } else {
      warnings.push("Seçtiğiniz yetenek alanlarıyla doğrudan örtüşmüyor");
    }
  }

  // 2. Event Type Preference (15 points)
  if (
    profile.eventTypes.length === 0 ||
    profile.eventTypes.includes(event.type)
  ) {
    score += 15;
  } else {
    score += 2;
  }

  // 3. Location & Format Fit (20 points)
  const selectedCityNorm = profile.city.toLocaleLowerCase("tr-TR");
  const eventCityNorm = event.city.toLocaleLowerCase("tr-TR");
  const isExactCityMatch =
    profile.city !== "Hepsi" &&
    profile.city !== "Online" &&
    (eventCityNorm === selectedCityNorm || eventCityNorm.includes(selectedCityNorm));

  if (isExactCityMatch) {
    score += 20;
    reasons.push(`${event.city} içi fiziksel/hibrit katılım`);
  } else if (profile.city === "Online") {
    if (event.format === "online" || eventCityNorm === "online") {
      score += 20;
      reasons.push("Türkiye genelinden online katılım");
    } else if (event.format === "hybrid") {
      score += 14;
      reasons.push(`Hibrit format (${event.city} / Online)`);
    } else {
      score += 2;
      warnings.push(`Sadece ${event.city} fiziksel katılım`);
    }
  } else if (profile.city === "Hepsi") {
    if (event.format === "online") {
      score += 20;
      reasons.push("Türkiye genelinden online katılım");
    } else {
      score += 17;
      reasons.push(`${event.city} (${event.format === "hybrid" ? "Hibrit" : "Fiziksel"})`);
    }
  } else if (event.format === "online" || eventCityNorm === "online") {
    // Online events are accessible from the selected city, but ranked below exact city matches
    score += 14;
    reasons.push("Online katılım (şehrinizden katılabilirsiniz)");
  } else if (event.format === "hybrid") {
    score += 11;
    reasons.push(`Hibrit format (${event.city} / Online)`);
  } else {
    score += 2;
    warnings.push(`Sadece ${event.city} fiziksel katılım`);
  }

  // 4. Team Size Compatibility (15 points)
  if (
    profile.teamSize >= event.minTeamSize &&
    profile.teamSize <= event.maxTeamSize
  ) {
    score += 15;
    reasons.push(
      `${profile.teamSize} kişilik ekibiniz için uygun (${event.minTeamSize}-${event.maxTeamSize} kişi)`
    );
  } else if (profile.teamSize < event.minTeamSize) {
    score += 5;
    warnings.push(
      `En az ${event.minTeamSize} kişi gerekli (${event.minTeamSize - profile.teamSize} kişi daha bulmalısınız)`
    );
  } else {
    score += 4;
    warnings.push(`Maksimum ${event.maxTeamSize} kişilik ekip kabul ediliyor`);
  }

  // 5. Eligibility & Prize Bonus (10 points)
  const eligible =
    event.eligibility === "all" ||
    profile.level === "all" ||
    event.eligibility === profile.level;

  if (eligible) {
    score += 6;
  } else {
    warnings.push(`Katılım şartı: ${ELIGIBILITY_LABELS[event.eligibility]}`);
  }

  if (profile.prioritizeCashPrize) {
    if (event.prizeTypes.includes("cash")) {
      score += 4;
      reasons.push("Nakit ödüllü");
    }
  } else {
    score += 4;
  }

  const finalScore = Math.max(0, Math.min(100, score));
  const daysLeft = getDaysLeft(event.applicationDeadline, referenceNowMs);

  return {
    event,
    score: finalScore,
    reasons: reasons.slice(0, 3),
    warnings: warnings.slice(0, 2),
    daysLeft,
  };
}

export function formatDateTR(isoDate?: string): string {
  if (!isoDate) return "";
  const match = isoDate.slice(0, 10).match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return isoDate;
  return `${match[3]}-${match[2]}-${match[1]}`;
}
