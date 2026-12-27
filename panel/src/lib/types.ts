// What the server sends, see eca_bot/web/views.py, live.py and server.py.
// Ids of Discord are text: JavaScript would round them.

export interface Track {
  /** Names the song to the server. It can contain anything and goes back as it came. */
  key: string;
  title: string;
  artist: string;
  /** In seconds. Unknown for example for live streams. */
  duration: number | null;
  thumbnail: string;
  link: string;
  source: string;
}

export interface Item {
  id: string;
  track: Track;
  requester: string;
  autoplay: boolean;
}

export type PlayerState = "idle" | "preparing" | "playing" | "paused" | "reconnecting";
export type Loop = "off" | "song" | "queue";

export interface PlayerView {
  state: PlayerState;
  current: Item | null;
  /** Seconds into the song when this was sent, see lib/clock.ts. */
  position: number;
  /** How many seconds of the song pass in one second. */
  rate: number;
  volume: number;
  loop: Loop;
  filter: string | null;
  crossfade: number;
  normalize: boolean;
  autoplay: boolean;
  /** Whether the bot is in a voice channel. */
  connected: boolean;
  waiting: number;
}

export interface Jobs {
  running: { name: string; title: string | null; seconds: number }[];
  saving: string[];
  last_error: { ts: number; message: string } | null;
}

export interface Health {
  problem: string | null;
  since: number | null;
  text: string | null;
  cookies: { present: boolean; changed_at: number | null };
}

export interface VoiceChannel {
  id: string;
  name: string;
  people: number;
  here: boolean;
}

export interface Voice {
  /** Whether Discord is reached. */
  connected: boolean;
  channel: { id: string; name: string } | null;
  channels: VoiceChannel[];
}

export interface LiveEvent {
  ts: number;
  level: string;
  kind: string;
  op: string | null;
  message: string;
  data: Record<string, unknown>;
}

export interface Guild {
  id: string;
  name: string;
  icon: string;
}

export interface Bootstrap {
  build: string;
  connected: boolean;
  guilds: Guild[];
  filters: { name: string; label: string }[];
  loops: Loop[];
  max_volume: number;
  max_crossfade: number;
}

/** What a page has to ask for again when it changed. */
export type Change = "playlists" | "settings" | "library" | "events";

export type Message =
  | { type: "hello"; build: string }
  | ({ type: "player" } & PlayerView)
  | { type: "queue"; items: Item[] }
  | ({ type: "jobs" } & Jobs)
  | ({ type: "health" } & Health)
  | ({ type: "voice" } & Voice)
  | ({ type: "event" } & LiveEvent)
  | { type: "changed"; what: Change | "guilds" };
