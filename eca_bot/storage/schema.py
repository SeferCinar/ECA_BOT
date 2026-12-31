"""The tables, and how a database of an older release gets them."""

# Entry n brings the schema from version n to n + 1. Never edit one that was released.
MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """CREATE TABLE tracks (
            key TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            artist TEXT NOT NULL DEFAULT '',
            duration INTEGER,
            url TEXT NOT NULL DEFAULT '',
            thumbnail TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT ''
        )""",
        """CREATE TABLE plays (
            id INTEGER PRIMARY KEY,
            guild_id INTEGER NOT NULL,
            track_key TEXT NOT NULL REFERENCES tracks (key),
            requester_id INTEGER,
            requester_name TEXT,
            autoplay INTEGER NOT NULL,
            skipped_by_id INTEGER,
            skipped_by_name TEXT,
            listened REAL NOT NULL,
            reason TEXT NOT NULL,
            ended_at REAL NOT NULL
        )""",
        "CREATE INDEX plays_guild_ended ON plays (guild_id, ended_at)",
        """CREATE TABLE events (
            id INTEGER PRIMARY KEY,
            ts REAL NOT NULL,
            level TEXT NOT NULL,
            kind TEXT NOT NULL,
            guild_id INTEGER,
            op TEXT,
            message TEXT NOT NULL,
            data TEXT NOT NULL
        )""",
        "CREATE INDEX events_ts ON events (ts)",
        "CREATE INDEX events_op ON events (op)",
    ),
    (
        "CREATE TABLE meta (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL)",
        # The value is JSON.
        """CREATE TABLE settings (
            guild_id INTEGER NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (guild_id, key)
        )""",
        """CREATE TABLE player_state (
            guild_id INTEGER PRIMARY KEY,
            channel_id INTEGER,
            active INTEGER NOT NULL,
            saved_at REAL NOT NULL
        )""",
        # The position is where the song goes on, in seconds.
        """CREATE TABLE queue_items (
            guild_id INTEGER NOT NULL,
            place INTEGER NOT NULL,
            item_id TEXT NOT NULL,
            track_key TEXT NOT NULL REFERENCES tracks (key),
            requester_id INTEGER NOT NULL,
            requester_name TEXT NOT NULL,
            autoplay INTEGER NOT NULL,
            position REAL NOT NULL,
            PRIMARY KEY (guild_id, place)
        )""",
        # `folded` is the name as storage.playlists.folded() makes it, `ref` the address of a
        # linked list.
        """CREATE TABLE playlists (
            id INTEGER PRIMARY KEY,
            guild_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            folded TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('saved', 'linked')),
            ref TEXT,
            created_at REAL NOT NULL,
            UNIQUE (guild_id, folded)
        )""",
        """CREATE TABLE playlist_items (
            playlist_id INTEGER NOT NULL REFERENCES playlists (id) ON DELETE CASCADE,
            place INTEGER NOT NULL,
            track_key TEXT NOT NULL REFERENCES tracks (key),
            PRIMARY KEY (playlist_id, place)
        )""",
    ),
    (
        # The owner is a user, or storage.marks.SHARED.
        """CREATE TABLE favorites (
            guild_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            track_key TEXT NOT NULL REFERENCES tracks (key),
            added_at REAL NOT NULL,
            PRIMARY KEY (guild_id, owner_id, track_key)
        )""",
        """CREATE TABLE autoplay_blocks (
            guild_id INTEGER NOT NULL,
            track_key TEXT NOT NULL REFERENCES tracks (key),
            added_at REAL NOT NULL,
            PRIMARY KEY (guild_id, track_key)
        )""",
    ),
)
