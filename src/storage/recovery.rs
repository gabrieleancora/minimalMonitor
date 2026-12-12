//! Offline operator commands. The caller owns the same persistent lock as serve.
use super::{migrations, open};
use crate::{
    bounds::{DATABASE_BYTES, DISK_BYTES, WAL_BYTES, WARN_FREE_BYTES},
    error::{Error, Result},
    ownership::{StateOwner, verify_private},
};
use rusqlite::{Connection, OpenFlags};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{Read, Write},
    path::Path,
    time::{Duration, Instant},
};

const RESERVE: u64 = (128 + 64 + 800) * 1024 * 1024;

fn absent(path: &Path) -> Result<()> {
    match fs::symlink_metadata(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        _ => Err(Error::Conflict),
    }
}

fn budget(used: u64, database: u64, working: u64, extra: u64, free: u64) -> Result<()> {
    let growth = DATABASE_BYTES.saturating_sub(database) + WAL_BYTES.saturating_sub(working);
    let predicted = used
        .checked_add(growth)
        .and_then(|n| n.checked_add(extra))
        .and_then(|n| n.checked_add(RESERVE))
        .ok_or(Error::DiskPressure)?;
    if working > WAL_BYTES
        || database > DATABASE_BYTES
        || predicted > DISK_BYTES
        || free
            < extra
                .checked_add(WARN_FREE_BYTES)
                .ok_or(Error::DiskPressure)?
    {
        return Err(Error::DiskPressure);
    }
    Ok(())
}

fn preflight(root: &Path, extra: u64) -> Result<()> {
    budget(
        migrations::directory_bytes(root)?,
        migrations::file_bytes(&root.join("monitor.db"))?,
        migrations::file_bytes(&root.join("monitor.db-wal"))?
            + migrations::file_bytes(&root.join("monitor.db-shm"))?,
        extra,
        fs2::available_space(root).map_err(|_| Error::Io)?,
    )
}

fn sync_directory(root: &Path) -> Result<()> {
    #[cfg(unix)]
    fs::File::open(root)
        .and_then(|f| f.sync_all())
        .map_err(|_| Error::Io)?;
    #[cfg(not(unix))]
    let _ = root;
    Ok(())
}

fn checked(path: &Path) -> Result<Connection> {
    verify_private(path, false)?;
    if migrations::file_bytes(path)? > DATABASE_BYTES {
        return Err(Error::DiskPressure);
    }
    let mut db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)
        .map_err(|_| Error::Storage)?;
    db.busy_timeout(Duration::from_secs(2))
        .map_err(|_| Error::Storage)?;
    let deadline = Instant::now() + Duration::from_secs(30);
    db.progress_handler(1000, Some(move || Instant::now() >= deadline))
        .map_err(|_| Error::Storage)?;
    if migrations::inspect(&db)? != migrations::MIGRATIONS.len() {
        return Err(Error::Schema);
    }
    Ok(db)
}

/// Stop the service first. Publish exactly one complete snapshot; never overwrite.
pub fn backup(owner: StateOwner) -> Result<()> {
    let root = owner.root();
    for name in [
        "recovery.db",
        "recovery.tmp",
        "pre-migration.db",
        "restore.tmp",
        "restore-in-progress",
        "damaged.db",
    ] {
        absent(&root.join(name))?;
    }
    verify_private(&root.join("monitor.db"), false)?;
    preflight(root, DATABASE_BYTES)?;
    // Opening through the production path applies all schema, SQL and file guards.
    // Reject legacy versions: backup must not unexpectedly perform an upgrade.
    drop(checked(&root.join("monitor.db"))?);
    let source = open(root)?;
    let stage = root.join("recovery.tmp");
    migrations::snapshot(&source, &stage)?;
    drop(source);
    drop(checked(&stage)?);
    super::private_file(&stage)?
        .sync_all()
        .map_err(|_| Error::Io)?;
    fs::rename(&stage, root.join("recovery.db")).map_err(|_| Error::Io)?;
    sync_directory(root)
}

/// Restore only this binary's exact schema. No scheduler or sender runs here.
/// An interruption leaves a durable marker: ordinary startup must then refuse.
pub fn restore(owner: StateOwner) -> Result<()> {
    restore_inner(owner, |_| Ok(()))
}

fn restore_inner(
    owner: StateOwner,
    mut boundary: impl FnMut(Boundary) -> Result<()>,
) -> Result<()> {
    let root = owner.root();
    for name in [
        "restore.tmp",
        "restore-in-progress",
        "damaged.db",
        "pre-migration.db",
    ] {
        absent(&root.join(name))?;
    }
    // A completed backup must be a standalone file, never a live DB/WAL pair.
    for name in ["recovery.db-wal", "recovery.db-shm", "recovery.db-journal"] {
        absent(&root.join(name))?;
    }
    let source = checked(&root.join("recovery.db"))?;
    // Reserve the full copied snapshot plus bounded session-revocation journal.
    let snapshot_bytes = migrations::file_bytes(&root.join("recovery.db"))?;
    budget(
        migrations::directory_bytes(root)?,
        snapshot_bytes,
        0,
        snapshot_bytes + 1024 * 1024,
        fs2::available_space(root).map_err(|_| Error::Io)?,
    )?;
    let stage = root.join("restore.tmp");
    migrations::snapshot(&source, &stage)?;
    drop(source);
    let mut staged = Connection::open(&stage).map_err(|_| Error::Storage)?;
    staged
        .execute_batch(
            "PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;",
        )
        .map_err(|_| Error::Storage)?;
    let deadline = Instant::now() + Duration::from_secs(30);
    staged
        .progress_handler(1000, Some(move || Instant::now() >= deadline))
        .map_err(|_| Error::Storage)?;
    let tx = staged.transaction().map_err(|_| Error::Storage)?;
    tx.execute("DELETE FROM sessions", [])
        .map_err(|_| Error::Storage)?;
    tx.commit().map_err(|_| Error::Storage)?;
    if migrations::inspect(&staged)? != migrations::MIGRATIONS.len() {
        return Err(Error::Schema);
    }
    staged.close().map_err(|_| Error::Storage)?;
    super::private_file(&stage)?
        .sync_all()
        .map_err(|_| Error::Io)?;
    let mut marker = super::private_file(&root.join("restore-in-progress"))?;
    marker
        .write_all(&fingerprint(&stage)?)
        .map_err(|_| Error::Io)?;
    marker.sync_all().map_err(|_| Error::Io)?;
    drop(marker);
    sync_directory(root)?;
    boundary(Boundary::BeforeOriginalRenames)?;
    complete(root, &mut boundary)
}

const SIDECARS: [&str; 4] = ["", "-wal", "-shm", "-journal"];
#[derive(Clone, Copy, PartialEq, Eq)]
enum Boundary {
    BeforeOriginalRenames,
    OriginalRenamed(usize),
    NewMainInstalled,
}

fn present(path: &Path) -> Result<bool> {
    match fs::symlink_metadata(path) {
        Ok(_) => {
            verify_private(path, false)?;
            Ok(true)
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(_) => Err(Error::Io),
    }
}

fn fingerprint(path: &Path) -> Result<[u8; 32]> {
    verify_private(path, false)?;
    if migrations::file_bytes(path)? > DATABASE_BYTES {
        return Err(Error::DiskPressure);
    }
    let mut input = fs::File::open(path)
        .map_err(|_| Error::Io)?
        .take(DATABASE_BYTES + 1);
    let mut hash = Sha256::new();
    let mut buffer = [0; 65536];
    let deadline = Instant::now() + Duration::from_secs(30);
    let mut total = 0u64;
    loop {
        if Instant::now() >= deadline {
            return Err(Error::Deadline);
        }
        let n = input.read(&mut buffer).map_err(|_| Error::Io)?;
        if n == 0 {
            break;
        }
        total += n as u64;
        if total > DATABASE_BYTES {
            return Err(Error::DiskPressure);
        }
        hash.update(&buffer[..n]);
    }
    Ok(hash.finalize().into())
}

/// A prepared replacement must be standalone, compatible and already revoked.
/// Never open a partial original main/WAL set while determining the phase.
fn ready(path: &Path) -> Result<()> {
    for suffix in &SIDECARS[1..] {
        absent(&path.with_file_name(
            format!("{}{}", path.file_name().ok_or(Error::Io)?.to_str().ok_or(Error::Io)?, suffix),
        ))?;
    }
    verify_private(path, false)?;
    let mut header = [0; 20];
    fs::File::open(path)
        .and_then(|mut f| f.read_exact(&mut header))
        .map_err(|_| Error::Io)?;
    if &header[..16] != b"SQLite format 3\0" || header[18..20] != [1, 1] {
        return Err(Error::Conflict);
    }
    let db = checked(path)?;
    let sessions: i64 = db
        .query_row("SELECT count(*) FROM sessions", [], |r| r.get(0))
        .map_err(|_| Error::Storage)?;
    if sessions != 0 {
        return Err(Error::Conflict);
    }
    Ok(())
}

/// Explicit offline continuation, including the original empty-marker format.
/// Owns owner.lock until every SQLite handle is closed and the marker is retired.
pub fn resume(owner: StateOwner) -> Result<()> {
    complete(owner.root(), &mut |_| Ok(()))
}

fn complete(root: &Path, boundary: &mut impl FnMut(Boundary) -> Result<()>) -> Result<()> {
    let marker = root.join("restore-in-progress");
    verify_private(&marker, false)?;
    let mut recorded = Vec::new();
    fs::File::open(&marker)
        .map_err(|_| Error::Io)?
        .take(33)
        .read_to_end(&mut recorded)
        .map_err(|_| Error::Io)?;
    if !matches!(recorded.len(), 0 | 32) {
        return Err(Error::Conflict);
    }
    let staged = present(&root.join("restore.tmp"))?;
    let candidate = root.join(if staged { "restore.tmp" } else { "monitor.db" });
    ready(&candidate)?;
    if recorded.len() == 32 && recorded.as_slice() != fingerprint(&candidate)? {
        return Err(Error::Conflict);
    }
    // Count all retained originals, remaining source sidecars and staging. Moving
    // names adds no copy. Reserve future growth against the installed candidate.
    budget(
        migrations::directory_bytes(root)?,
        migrations::file_bytes(&candidate)?,
        0,
        0,
        fs2::available_space(root).map_err(|_| Error::Io)?,
    )?;
    for suffix in SIDECARS {
        let from = present(&root.join(format!("monitor.db{suffix}")))?;
        let saved = present(&root.join(format!("damaged.db{suffix}")))?;
        if staged && from && saved {
            return Err(Error::Conflict);
        }
    }
    if staged {
        // A stage is consumed only after EVERY original component is moved.
        // Each rename is durable and restartable; never overwrite either set.
        for (index, suffix) in SIDECARS.iter().enumerate() {
            let from = root.join(format!("monitor.db{suffix}"));
            if present(&from)? {
                fs::rename(from, root.join(format!("damaged.db{suffix}")))
                    .map_err(|_| Error::Io)?;
                sync_directory(root)?;
                boundary(Boundary::OriginalRenamed(index))?;
            }
        }
        fs::rename(&candidate, root.join("monitor.db")).map_err(|_| Error::Io)?;
        sync_directory(root)?;
        boundary(Boundary::NewMainInstalled)?;
    }
    ready(&root.join("monitor.db"))?;
    super::private_file(&root.join("monitor.db"))?
        .sync_all()
        .map_err(|_| Error::Io)?;
    sync_directory(root)?;
    fs::remove_file(marker).map_err(|_| Error::Io)?;
    sync_directory(root)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn budget_counts_existing_snapshot_and_restore_stage_without_spending_reserve() {
        let mib = 1024 * 1024;
        assert!(budget(mib, mib, 0, DATABASE_BYTES, 2 * DISK_BYTES).is_ok());
        assert!(budget(2 * mib, mib, mib, DATABASE_BYTES, 2 * DISK_BYTES).is_ok());
        assert_eq!(
            budget(0, 0, WAL_BYTES + 1, 0, 2 * DISK_BYTES),
            Err(Error::DiskPressure)
        );
        assert!(budget(2 * mib, mib, 0, mib, 2 * DISK_BYTES).is_ok());
        assert_eq!(
            budget(1024 * mib, 512 * mib, 0, 512 * mib, 2 * DISK_BYTES),
            Err(Error::DiskPressure)
        );
        assert_eq!(
            budget(0, 0, 0, DATABASE_BYTES, DATABASE_BYTES),
            Err(Error::DiskPressure)
        );
        assert_eq!(
            budget(u64::MAX, 0, 0, 1, u64::MAX),
            Err(Error::DiskPressure)
        );
    }

    fn interrupted_fixture() -> tempfile::TempDir {
        let dir = tempfile::tempdir().unwrap();
        let owner = StateOwner::acquire(&dir.path().join("state")).unwrap();
        let root = owner.root();
        drop(super::super::private_file(&root.join("monitor.db")).unwrap());
        let mut db = Connection::open(root.join("monitor.db")).unwrap();
        for (index, (name, sql)) in migrations::MIGRATIONS.iter().enumerate() {
            migrations::apply(&mut db, index as i64 + 1, name, sql).unwrap();
        }
        db.execute_batch("INSERT INTO admin VALUES(1,'fixture','unused-hash',1,0,0);
            INSERT INTO sessions VALUES(zeroblob(32),1,zeroblob(32),0,0,100);
            UPDATE settings SET revision=8;
            UPDATE telegram_state SET cooldown_until_ms=9999999999999;
            INSERT INTO notification_outbox(event_identity,kind,destination_revision,payload,state,attempts,next_attempt_at_ms,created_at_ms,expires_at_ms,message_id,terminal_at_ms)
                VALUES('retained-receipt','test',1,'{}','delivered',1,1000,1000,2000,42,1000);").unwrap();
        migrations::snapshot(&db, &root.join("recovery.db")).unwrap();
        drop(db);
        for suffix in SIDECARS {
            let mut file =
                super::super::private_file(&root.join(format!("monitor.db{suffix}"))).unwrap();
            file.set_len(0).unwrap();
            file.write_all(format!("original{suffix}").as_bytes())
                .unwrap();
        }
        drop(owner);
        dir
    }

    #[test]
    fn resumes_real_restore_at_every_durable_replacement_boundary() {
        for stop in [
            Boundary::BeforeOriginalRenames,
            Boundary::OriginalRenamed(0),
            Boundary::OriginalRenamed(1),
            Boundary::OriginalRenamed(2),
            Boundary::OriginalRenamed(3),
            Boundary::NewMainInstalled,
        ] {
            let dir = interrupted_fixture();
            let root = dir.path().join("state");
            let original_snapshot = fingerprint(&root.join("recovery.db")).unwrap();
            #[cfg(unix)]
            let inode = {
                use std::os::unix::fs::MetadataExt;
                fs::metadata(root.join("owner.lock")).unwrap().ino()
            };
            let stopped = restore_inner(StateOwner::acquire(&root).unwrap(), |at| {
                assert!(matches!(
                    StateOwner::acquire(&root),
                    Err(Error::AlreadyOwned)
                ));
                if at == stop {
                    Err(Error::Unavailable)
                } else {
                    Ok(())
                }
            });
            assert_eq!(stopped, Err(Error::Unavailable));
            assert!(root.join("restore-in-progress").exists());
            assert_eq!(
                restore(StateOwner::acquire(&root).unwrap()),
                Err(Error::Conflict)
            );
            resume(StateOwner::acquire(&root).unwrap()).unwrap();
            assert!(!root.join("restore-in-progress").exists());
            assert!(!root.join("restore.tmp").exists());
            for suffix in SIDECARS {
                assert_eq!(
                    fs::read(root.join(format!("damaged.db{suffix}"))).unwrap(),
                    format!("original{suffix}").as_bytes()
                );
            }
            assert_eq!(
                fingerprint(&root.join("recovery.db")).unwrap(),
                original_snapshot
            );
            let db = checked(&root.join("monitor.db")).unwrap();
            let row:(i64,i64,i64,i64) = db.query_row("SELECT (SELECT count(*) FROM sessions),revision,(SELECT cooldown_until_ms FROM telegram_state),(SELECT message_id FROM notification_outbox WHERE event_identity='retained-receipt') FROM settings", [], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).unwrap();
            assert_eq!(row, (0, 8, 9999999999999, 42));
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt;
                assert_eq!(fs::metadata(root.join("owner.lock")).unwrap().ino(), inode);
            }
        }
    }

    #[test]
    fn interrupted_resume_can_resume_again_and_legacy_empty_marker_is_supported() {
        let dir = interrupted_fixture();
        let root = dir.path().join("state");
        assert_eq!(
            restore_inner(StateOwner::acquire(&root).unwrap(), |_| Err(
                Error::Unavailable
            )),
            Err(Error::Unavailable)
        );
        // Original WP-06 format: no digest, but the same private file protocol.
        super::super::private_file(&root.join("restore-in-progress"))
            .unwrap()
            .set_len(0)
            .unwrap();
        let owner = StateOwner::acquire(&root).unwrap();
        assert_eq!(
            complete(
                owner.root(),
                &mut |at| if at == Boundary::OriginalRenamed(1) {
                    Err(Error::Unavailable)
                } else {
                    Ok(())
                }
            ),
            Err(Error::Unavailable)
        );
        drop(owner);
        resume(StateOwner::acquire(&root).unwrap()).unwrap();
        ready(&root.join("monitor.db")).unwrap();
    }
}
