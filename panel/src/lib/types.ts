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
  cookies: Cookies;
}

/** The cookie file. Its content never leaves the bot. */
export interface Cookies {
  present: boolean;
  /** In seconds. */
  changed_at: number | null;
  /** Null if nothing is known. Whether YouTube takes a usable one, `problem` tells. */
  state: "missing" | "useless" | "no login" | "unproven" | "usable" | null;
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

/** An event of the log. */
export interface Stored extends LiveEvent {
  /** A later one has a higher id, but once the log is empty they start again at 1. */
  id: number;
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
  /** The largest file that can be uploaded, in bytes. */
  max_upload: number;
  version: string;
  /** In seconds, by the clock of the bot. */
  started_at: number;
}

/** The settings by the names that eca_bot/core/settings.py gives them. */
export interface Values {
  volume: number;
  crossfade: number;
  normalize: boolean;
  autoplay: boolean;
  loop: Loop;
  filter: string | null;
  leave_after: number;
  leave_channel: string | null;
  leave_message: string;
  card_channel: string | null;
  recap_channel: string | null;
  /** "21:00", where the bot is. */
  recap_time: string;
  weekly_recap: boolean;
  /** 0 is Monday. */
  weekly_day: number;
  monthly_recap: boolean;
  /** From 1 to 28, so that every month has it. */
  monthly_day: number;
  alert_channel: string | null;
  alert_user: string | null;
  timezone: string;
  log_days: number;
}

export type SettingKey = keyof Values;

export interface TextChannel {
  id: string;
  name: string;
  /** Whether the bot may write there. */
  writable: boolean;
  /** Whether it may also send the card and recaps there. */
  embeds: boolean;
}

export interface SettingsView {
  values: Values;
  names: Record<SettingKey, string>;
  /** Those that are the same for all servers. */
  of_the_bot: SettingKey[];
  /** For texts their length. */
  bounds: Partial<Record<SettingKey, { min: number; max: number }>>;
  text_channels: TextChannel[];
  /** Those who have added songs. */
  people: { id: string; name: string }[];
}

/** Something that YouTube Music shows. The same one can come twice in one answer. */
export interface Card {
  kind: "song" | "album" | "playlist";
  /** Of an album or a playlist: for explore/collection. */
  ref: string;
  title: string;
  subtitle: string;
  thumbnail: string;
  /** Only of a song. */
  track: Track | null;
}

export interface Section {
  title: string;
  cards: Card[];
}

/** Songs that the server could like, by what it listens to. */
export interface Shelf {
  title: string;
  songs: Track[];
}

/** An album or a playlist of YouTube. */
export interface Collection {
  ref: string;
  title: string;
  link: string;
  /** It has more songs than these. */
  cut: boolean;
  songs: Track[];
}

/** A list of this server. */
export interface Playlist {
  name: string;
  /** The songs of a linked one are those that YouTube has. */
  kind: "saved" | "linked";
  link: string | null;
  count: number | null;
}

/** The page of such a list. */
export interface PlaylistSongs extends Playlist {
  /** It has more songs than these. */
  cut: boolean;
  songs: Track[];
}

/** A song that was played, once, however often that was. */
export interface Heard {
  track: Track;
  /** Who added it the last time, or "". */
  requester: string;
  /** In seconds, the last time. */
  ended_at: number;
  times: number;
}

/** When a song was played and who added it, for its row. */
export interface Note {
  when: string;
  who: string;
}

/** A day or a month of the statistics. */
export interface Slice {
  /** In seconds. */
  start: number;
  /** Listened. */
  seconds: number;
}

/** How many songs an artist or a person has. */
export interface Counted {
  name: string;
  count: number;
}

export interface Stats {
  plays: number;
  /** In seconds. */
  listened: number;
  /** How many of the songs it chose. */
  autoplay: number;
  busiest_hour: number | null;
  songs: { track: Track; count: number }[];
  skipped: { track: Track; count: number }[];
  artists: Counted[];
  people: Counted[];
  /** Songs, by day of the week, the first is Monday, and by hour. */
  heatmap: number[][];
  timeline: Slice[];
  unit: "day" | "month";
}

/** `none` says that the song has none. */
export type Lyrics = { text: string; source: string } | { none: string };

/** Of a week or a month, in plain text. */
export interface Recap {
  title: string;
  intro: string;
  sections: { title: string; lines: string[] }[];
}

/** What a page has to ask for again when it changed. */
export type Change = "playlists" | "settings" | "library" | "favorites" | "blocks" | "events";

export type Message =
  | { type: "hello"; build: string; now: number }
  | ({ type: "player" } & PlayerView)
  | { type: "queue"; items: Item[] }
  | ({ type: "jobs" } & Jobs)
  | ({ type: "health" } & Health)
  | ({ type: "voice" } & Voice)
  | ({ type: "event" } & LiveEvent)
  | { type: "changed"; what: Change | "guilds" };
