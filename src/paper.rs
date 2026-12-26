//! Checkpoint immutable input and absolute progress. Replay never appends fills twice.
use crate::{
    Result,
    lab::{self, Policy, Tape},
};
use clap::Subcommand;
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde_json::{Value, json};
use std::path::PathBuf;

#[derive(Subcommand)]
pub enum Action {
    /// Save a new named simulation. The default consumes one event.
    Start {
        input: Option<PathBuf>,
        #[arg(long, default_value_t = 1)]
        to: u32,
    },
    /// Advance to an absolute event count or the end of the tape.
    Advance {
        #[arg(long)]
        to: Option<u32>,
    },
    /// Refuse further progress until resumed.
    Pause,
    /// Re-enable advance without moving the cursor.
    Resume,
    /// Retain the current portfolio permanently without forcing any exits.
    Stop,
    /// Rebuild the saved prefix without moving the cursor.
    Status,
}

pub fn execute(db: &mut Connection, name: &str, action: &Action, policy: &Policy) -> Result<Value> {
    if name.is_empty()
        || name.len() > 32
        || !name
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c))
    {
        return Err(
            "paper name must be 1..32 ASCII letters, digits, underscores or hyphens".into(),
        );
    }
    let source = if let Action::Start { input, .. } = action {
        Some(serde_json::to_string(&(
            crate::load(input.as_deref())?,
            policy,
        ))?)
    } else {
        None
    };
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let checksum = |state: &str, cursor: u32, data: &str| {
        lab::digest(&(
            "qf-paper/1",
            env!("CARGO_PKG_VERSION"),
            name,
            state,
            cursor,
            data,
        ))
    };
    let (data, mut state, mut cursor) = if let Some(source) = source {
        (source, "active".to_owned(), 0)
    } else {
        let (data, state, cursor, hash) = tx
            .query_row(
                "SELECT source,state,cursor,checksum FROM paper WHERE name=?",
                [name],
                |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, u32>(2)?,
                        r.get::<_, String>(3)?,
                    ))
                },
            )
            .optional()?
            .ok_or("unknown paper simulation")?;
        if checksum(&state, cursor, &data)? != hash {
            return Err("invalid paper checkpoint or incompatible engine".into());
        }
        (data, state, cursor)
    };
    let (mut tape, p): (Tape, Policy) =
        serde_json::from_str(&data).map_err(|_| "invalid checkpoint source")?;
    tape.validate()?;
    let total = u32::try_from(tape.ticks.len())?;
    let target = match action {
        Action::Start { to, .. } => *to,
        Action::Advance { to } if state == "active" || state == "finished" => to.unwrap_or(total),
        Action::Pause if state == "active" => {
            state = "paused".into();
            cursor
        }
        Action::Resume if state == "paused" => {
            state = "active".into();
            cursor
        }
        Action::Stop if state == "paused" || state == "active" => {
            state = "stopped".into();
            cursor
        }
        Action::Status => cursor,
        _ => return Err("invalid paper transition, check paper status".into()),
    };
    if target == 0 || target < cursor || target > total {
        return Err("expected current or later event count within tape".into());
    }
    cursor = target;
    if cursor == total {
        state = "finished".into()
    }
    tape.ticks.truncate(cursor as usize);
    let report = lab::compare(&tape, &p)?;
    let hash = checksum(&state, cursor, &data)?;
    match action {
        Action::Start { .. } => {
            if tx.execute(
                "INSERT INTO paper VALUES(?,?,?,?,?) ON CONFLICT(name) DO NOTHING",
                params![name, data, state, cursor, hash],
            )? != 1
            {
                return Err("paper name exists, choose another --name or use status".into());
            }
        }
        Action::Status => {}
        _ => {
            tx.execute(
                "UPDATE paper SET state=?,cursor=?,checksum=? WHERE name=?",
                params![state, cursor, hash, name],
            )?;
        }
    }
    tx.commit()?;
    Ok(
        json!({"schema":"qf-paper/1","simulation":true,"name":name,"state":state,"cursor":cursor,"total":total,"checkpoint":hash,"report":report}),
    )
}
