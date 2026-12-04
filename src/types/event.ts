export type EventType = "hackathon" | "game_jam" | "ideathon" | "ctf" | "datathon";

export type EventFormat = "online" | "in_person" | "hybrid";

export type Eligibility = "all" | "university" | "high_school" | "professionals";

export type SkillTag =
  | "ai_ml"
  | "web_mobile"
  | "game_dev"
  | "cyber_ctf"
  | "ideathon_biz"
  | "data_science"
  | "hardware_iot"
  | "web3_fintech";

export type PrizeType = "cash" | "internship" | "hardware" | "certificate";

export type SourcePlatform =
  | "instagram_brightdata"
  | "gdg_bevy"
  | "ctftime"
  | "itchio"
  | "coderspace"
  | "techcareer"
  | "kommunity"
  | "telegram"
  | "community_submit";

export interface HackathonEvent {
  id: string;
  title: string;
  organizer: string;
  type: EventType;
  format: EventFormat;
  city: string; // e.g. "İstanbul", "Ankara", "İzmir", "Online"
  applicationDeadline: string; // ISO date YYYY-MM-DD
  eventStartDate: string; // ISO date YYYY-MM-DD
  eventEndDate: string; // ISO date YYYY-MM-DD
  minTeamSize: number;
  maxTeamSize: number;
  eligibility: Eligibility;
  skills: SkillTag[];
  prizeSummary: string;
  prizeTypes: PrizeType[];
  applyUrl: string;
  sourcePlatform: SourcePlatform;
  sourceHandle?: string; // e.g. "@ituieee"
  sourceUrl: string;
  description: string;
  isVerified: boolean;
  deadlineExtended?: boolean;
  updatedAt: string;
}

export interface TeamProfile {
  teamSize: number; // 1 to 6
  level: Eligibility;
  city: string; // "Hepsi" | "Online" | "İstanbul" | "Ankara" | ...
  preferOnline: boolean;
  skills: SkillTag[];
  eventTypes: EventType[];
  prioritizeCashPrize: boolean;
}

export interface MatchResult {
  event: HackathonEvent;
  score: number; // 0 - 100
  reasons: string[];
  warnings: string[];
  daysLeft: number | null;
}
