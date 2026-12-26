//! Bounded, local simulation state. All migrations are transactional.
use crate::Result;
use rusqlite::{Connection, OpenFlags};
use std::path::Path;

pub fn open() -> Result<Connection> {
    let dir = Path::new(".quantforge");
    if !dir.exists() {
        std::fs::create_dir(dir)?;
    }
    if !dir.symlink_metadata()?.is_dir() {
        return Err("invalid local data directory".into());
    }
    let mut db = Connection::open_with_flags(
        dir.join("research.sqlite3"),
        OpenFlags::SQLITE_OPEN_READ_WRITE
            | OpenFlags::SQLITE_OPEN_CREATE
            | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )?;
    init(&mut db)?;
    Ok(db)
}

pub fn init(db: &mut Connection) -> Result<()> {
    db.busy_timeout(std::time::Duration::from_secs(2))?;
    db.execute_batch("PRAGMA trusted_schema=OFF; PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA max_page_count=16384;")?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    let version = tx.query_row("PRAGMA user_version", [], |row| row.get::<_, u32>(0))?;
    if version > 2 {
        return Err("unsupported database schema".into());
    }
    if version == 0 {
        tx.execute_batch("CREATE TABLE snapshots(
          received_ms INTEGER NOT NULL, mint TEXT NOT NULL, pool TEXT NOT NULL,
          dex TEXT NOT NULL, quote TEXT NOT NULL, payload TEXT NOT NULL CHECK(length(payload)<=4096),
          PRIMARY KEY(mint,pool,dex,quote,received_ms)) STRICT;
          CREATE TABLE feed(id INTEGER PRIMARY KEY CHECK(id=1), next_ms INTEGER NOT NULL, failures INTEGER NOT NULL, last_batch INTEGER) STRICT;
          INSERT INTO feed VALUES(1,0,0,NULL);
          PRAGMA user_version=1;")?;
    }
    if version < 2 {
        tx.execute_batch(
            "CREATE TABLE paper(
        name TEXT PRIMARY KEY, source TEXT NOT NULL CHECK(length(source)<=1048576),
        state TEXT NOT NULL CHECK(state IN ('active','paused','finished','stopped')),
        cursor INTEGER NOT NULL CHECK(cursor BETWEEN 1 AND 1500),
        checksum TEXT NOT NULL CHECK(length(checksum)=64)) STRICT;
        PRAGMA user_version=2;",
        )?;
    }
    tx.commit()?;
    Ok(())
}
