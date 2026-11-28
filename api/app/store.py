"""Where polls and votes live.

Two implementations with the same methods:
  * MemoryStore   - a dict in RAM. For tests and quick hacking on a laptop. Data dies with the process.
  * PostgresStore - the real thing. All state lives in PostgreSQL; the API itself is stateless.
"""

import logging
import threading
import time
from datetime import datetime, timezone
from enum import Enum

log = logging.getLogger("tally.store")


class VoteResult(str, Enum):
    OK = "ok"
    NO_POLL = "no_poll"
    NO_OPTION = "no_option"
    CLOSED = "closed"
    DUPLICATE = "duplicate"


class StoreUnavailable(RuntimeError):
    """The database cannot be reached right now."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _summary(poll: dict) -> dict:
    return {k: poll[k] for k in ("id", "question", "closed", "created_at", "total_votes")}


# --------------------------------------------------------------------------------------------
class MemoryStore:
    kind = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._polls: dict[int, dict] = {}
        self._votes: dict[int, dict[str, int]] = {}  # poll_id -> {voter_id: option_id}
        self._next_poll = 1
        self._next_option = 1

    def init(self, retries: int = 1) -> None:  # nothing to prepare
        return None

    def close(self) -> None:
        return None

    def ping(self) -> bool:
        return True

    def _render(self, poll: dict) -> dict:
        counts: dict[int, int] = {}
        for option_id in self._votes.get(poll["id"], {}).values():
            counts[option_id] = counts.get(option_id, 0) + 1
        options = [{"id": o["id"], "label": o["label"], "votes": counts.get(o["id"], 0)} for o in poll["options"]]
        return {
            "id": poll["id"],
            "question": poll["question"],
            "closed": poll["closed"],
            "created_at": poll["created_at"],
            "total_votes": sum(o["votes"] for o in options),
            "options": options,
        }

    def list_polls(self) -> list[dict]:
        with self._lock:
            polls = [self._render(p) for p in self._polls.values()]
        polls.sort(key=lambda p: p["id"], reverse=True)
        return [_summary(p) for p in polls]

    def create_poll(self, question: str, options: list[str]) -> dict:
        with self._lock:
            poll_id = self._next_poll
            self._next_poll += 1
            opts = []
            for label in options:
                opts.append({"id": self._next_option, "label": label})
                self._next_option += 1
            poll = {"id": poll_id, "question": question, "closed": False, "created_at": _now(), "options": opts}
            self._polls[poll_id] = poll
            self._votes[poll_id] = {}
            return self._render(poll)

    def get_poll(self, poll_id: int) -> dict | None:
        with self._lock:
            poll = self._polls.get(poll_id)
            return self._render(poll) if poll else None

    def vote(self, poll_id: int, option_id: int, voter_id: str) -> VoteResult:
        with self._lock:
            poll = self._polls.get(poll_id)
            if poll is None:
                return VoteResult.NO_POLL
            if option_id not in {o["id"] for o in poll["options"]}:
                return VoteResult.NO_OPTION
            if poll["closed"]:
                return VoteResult.CLOSED
            if voter_id in self._votes[poll_id]:
                return VoteResult.DUPLICATE
            self._votes[poll_id][voter_id] = option_id
            return VoteResult.OK

    def close_poll(self, poll_id: int) -> bool:
        with self._lock:
            poll = self._polls.get(poll_id)
            if poll is None:
                return False
            poll["closed"] = True
            return True

    def delete_poll(self, poll_id: int) -> bool:
        with self._lock:
            self._votes.pop(poll_id, None)
            return self._polls.pop(poll_id, None) is not None

    def stats(self) -> dict:
        with self._lock:
            return {"polls": len(self._polls), "votes": sum(len(v) for v in self._votes.values())}


# --------------------------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS polls (
    id          BIGSERIAL PRIMARY KEY,
    question    TEXT        NOT NULL,
    closed      BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS options (
    id        BIGSERIAL PRIMARY KEY,
    poll_id   BIGINT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
    position  INT    NOT NULL,
    label     TEXT   NOT NULL
);
CREATE TABLE IF NOT EXISTS votes (
    poll_id    BIGINT      NOT NULL REFERENCES polls(id)   ON DELETE CASCADE,
    option_id  BIGINT      NOT NULL REFERENCES options(id) ON DELETE CASCADE,
    voter_id   TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (poll_id, voter_id)
);
CREATE INDEX IF NOT EXISTS options_poll_idx ON options (poll_id);
CREATE INDEX IF NOT EXISTS votes_option_idx ON votes (option_id);
"""

LIST_POLLS_SQL = """
SELECT p.id, p.question, p.closed, p.created_at,
       (SELECT count(*) FROM votes v WHERE v.poll_id = p.id) AS total_votes
FROM polls p
ORDER BY p.id DESC
LIMIT 200
"""

GET_POLL_SQL = """
SELECT p.id, p.question, p.closed, p.created_at,
       (SELECT count(*) FROM votes v WHERE v.poll_id = p.id) AS total_votes
FROM polls p
WHERE p.id = %s
"""


class PostgresStore:
    kind = "postgres"

    def __init__(self, url: str) -> None:
        # Imported here so the test suite (memory store) never needs a database driver.
        import psycopg
        from psycopg_pool import ConnectionPool, PoolTimeout

        self._psycopg = psycopg
        self._pool_timeout = PoolTimeout
        self._url = url
        self._pool = ConnectionPool(url, min_size=1, max_size=5, open=False, timeout=5, kwargs={"connect_timeout": 3})

    # -- lifecycle ------------------------------------------------------------------------
    def init(self, retries: int = 30) -> None:
        """Wait for the database (it may still be starting), then create the schema."""
        last_error: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                with self._psycopg.connect(self._url, connect_timeout=3, autocommit=True) as conn:
                    conn.execute("SELECT pg_advisory_lock(7461)")  # one replica migrates at a time
                    try:
                        conn.execute(SCHEMA)
                    finally:
                        conn.execute("SELECT pg_advisory_unlock(7461)")
                break
            except self._psycopg.OperationalError as exc:
                last_error = exc
                log.warning("database not reachable yet (attempt %d/%d): %s", attempt, retries, str(exc).strip())
                time.sleep(1)
        else:
            raise StoreUnavailable(f"gave up waiting for the database after {retries} attempts: {last_error}")
        self._pool.open(wait=True, timeout=10)
        log.info("connected to PostgreSQL, schema ready")

    def close(self) -> None:
        self._pool.close()

    def _run(self, fn):
        try:
            with self._pool.connection() as conn:
                return fn(conn)
        except (self._psycopg.OperationalError, self._pool_timeout) as exc:
            raise StoreUnavailable(str(exc)) from exc

    def ping(self) -> bool:
        try:
            return self._run(lambda c: c.execute("SELECT 1").fetchone()[0] == 1)
        except StoreUnavailable:
            return False

    # -- queries --------------------------------------------------------------------------
    @staticmethod
    def _row_to_summary(row) -> dict:
        return {"id": row[0], "question": row[1], "closed": row[2], "created_at": row[3], "total_votes": int(row[4])}

    def list_polls(self) -> list[dict]:
        rows = self._run(lambda c: c.execute(LIST_POLLS_SQL).fetchall())
        return [self._row_to_summary(r) for r in rows]

    def _get(self, conn, poll_id: int) -> dict | None:
        row = conn.execute(GET_POLL_SQL, (poll_id,)).fetchone()
        if row is None:
            return None
        poll = self._row_to_summary(row)
        opts = conn.execute(
            """SELECT o.id, o.label, count(v.voter_id)
               FROM options o LEFT JOIN votes v ON v.option_id = o.id
               WHERE o.poll_id = %s GROUP BY o.id, o.label, o.position ORDER BY o.position""",
            (poll_id,),
        ).fetchall()
        poll["options"] = [{"id": o[0], "label": o[1], "votes": int(o[2])} for o in opts]
        return poll

    def get_poll(self, poll_id: int) -> dict | None:
        return self._run(lambda c: self._get(c, poll_id))

    def create_poll(self, question: str, options: list[str]) -> dict:
        def tx(conn):
            with conn.transaction():
                poll_id = conn.execute("INSERT INTO polls (question) VALUES (%s) RETURNING id", (question,)).fetchone()[0]
                for position, label in enumerate(options):
                    conn.execute(
                        "INSERT INTO options (poll_id, position, label) VALUES (%s, %s, %s)", (poll_id, position, label)
                    )
            return self._get(conn, poll_id)

        return self._run(tx)

    def vote(self, poll_id: int, option_id: int, voter_id: str) -> VoteResult:
        def tx(conn):
            row = conn.execute("SELECT closed FROM polls WHERE id = %s", (poll_id,)).fetchone()
            if row is None:
                return VoteResult.NO_POLL
            ok = conn.execute("SELECT 1 FROM options WHERE id = %s AND poll_id = %s", (option_id, poll_id)).fetchone()
            if ok is None:
                return VoteResult.NO_OPTION
            if row[0]:
                return VoteResult.CLOSED
            cur = conn.execute(
                "INSERT INTO votes (poll_id, option_id, voter_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                (poll_id, option_id, voter_id),
            )
            conn.commit()
            return VoteResult.OK if cur.rowcount == 1 else VoteResult.DUPLICATE

        return self._run(tx)

    def close_poll(self, poll_id: int) -> bool:
        def tx(conn):
            cur = conn.execute("UPDATE polls SET closed = TRUE WHERE id = %s", (poll_id,))
            conn.commit()
            return cur.rowcount == 1

        return self._run(tx)

    def delete_poll(self, poll_id: int) -> bool:
        def tx(conn):
            cur = conn.execute("DELETE FROM polls WHERE id = %s", (poll_id,))
            conn.commit()
            return cur.rowcount == 1

        return self._run(tx)

    def stats(self) -> dict:
        def q(conn):
            polls = conn.execute("SELECT count(*) FROM polls").fetchone()[0]
            votes = conn.execute("SELECT count(*) FROM votes").fetchone()[0]
            version = conn.execute("SHOW server_version").fetchone()[0]
            return {"polls": int(polls), "votes": int(votes), "postgres": version}

        return self._run(q)


def make_store(database_url: str):
    if database_url.startswith("memory://"):
        return MemoryStore()
    return PostgresStore(database_url)
