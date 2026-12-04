import eventsData from "@/data/events.json";
import clubsData from "@/data/instagram_clubs.json";
import { HackathonEvent } from "@/types/event";
import { RadarApp } from "@/components/RadarApp";

export default function HomePage() {
  const initialEvents = eventsData as HackathonEvent[];
  const trackedClubsCount = clubsData.clubs.length;

  return (
    <RadarApp
      initialEvents={initialEvents}
      trackedClubsCount={trackedClubsCount}
    />
  );
}
