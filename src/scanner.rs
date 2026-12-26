//! Read-only Solana pair sampling. Provider metadata never controls a URL.
use crate::Result;
use rusqlite::{Connection, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use time::{OffsetDateTime, format_description::well_known::Rfc2822};

const BASE: &str = "https://api.dexscreener.com";
const SOURCE: &str = "dexscreener";
const TTL: i64 = 60_000;

fn now() -> Result<i64> {
    Ok(SystemTime::now()
        .duration_since(UNIX_EPOCH)?
        .as_millis()
        .try_into()?)
}

fn address(text: &str) -> bool {
    const ALPHABET: &[u8] = b"123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
    if !(32..=44).contains(&text.len()) {
        return false;
    }
    let mut bytes = [0u8; 32];
    for c in text.bytes() {
        let Some(digit) = ALPHABET.iter().position(|b| *b == c) else {
            return false;
        };
        let mut carry = digit;
        for byte in bytes.iter_mut().rev() {
            carry += 58 * usize::from(*byte);
            *byte = (carry % 256) as u8;
            carry /= 256;
        }
        if carry != 0 {
            return false;
        }
    }
    text.bytes().take_while(|c| *c == b'1').count() == bytes.iter().take_while(|b| **b == 0).count()
}

trait MarketDataProvider {
    fn profiles(&mut self) -> Result<Vec<String>>;
    fn pairs(&mut self, mints: &[String]) -> Result<Vec<Pair>>;
}

struct Dex {
    agent: ureq::Agent,
    retry_at: i64,
}

fn retry_at(value: &str, t: i64) -> Option<i64> {
    if let Ok(seconds) = value.parse::<u32>() {
        return t.checked_add(i64::from(seconds) * 1000);
    }
    OffsetDateTime::parse(value, &Rfc2822)
        .ok()?
        .unix_timestamp()
        .checked_mul(1000)
}

impl Dex {
    fn new() -> Self {
        let config = ureq::Agent::config_builder()
            .max_redirects(0)
            .proxy(None)
            .timeout_global(Some(Duration::from_secs(7)))
            .http_status_as_error(false)
            .build();
        Self {
            agent: config.into(),
            retry_at: 0,
        }
    }
    fn get<T: serde::de::DeserializeOwned>(&mut self, path: &str) -> Result<T> {
        for attempt in 0..=2 {
            let response = self
                .agent
                .get(format!("{BASE}{path}"))
                .header("accept", "application/json")
                .call();
            if let Ok(mut response) = response {
                let status = response.status().as_u16();
                if status == 200 {
                    let data = response
                        .body_mut()
                        .with_config()
                        .limit(1 << 20)
                        .read_to_vec()
                        .map_err(|_| "invalid or oversized provider body")?;
                    return Ok(
                        serde_json::from_slice(&data).map_err(|_| "malformed provider response")?
                    );
                }
                if status == 429 || response.headers().contains_key("Retry-After") {
                    let t = now()?;
                    self.retry_at = response
                        .headers()
                        .get("Retry-After")
                        .and_then(|v| v.to_str().ok())
                        .and_then(|v| retry_at(v, t))
                        .unwrap_or(t + TTL);
                    return Err(format!(
                        "provider HTTP {status}, collection suspended until at least {} ms UTC",
                        self.retry_at.max(t + TTL)
                    )
                    .into());
                }
                if !(500..600).contains(&status) {
                    return Err(format!("provider HTTP {status}, no redirect or retry").into());
                }
            }
            if attempt < 2 {
                std::thread::sleep(Duration::from_secs(1 << attempt));
            }
        }
        Err("provider unavailable after three attempts".into())
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Profile {
    chain_id: String,
    token_address: String,
}
#[derive(Deserialize)]
struct Token {
    address: String,
    symbol: Option<String>,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Pair {
    chain_id: String,
    dex_id: String,
    pair_address: String,
    base_token: Token,
    quote_token: Token,
    price_usd: Option<String>,
    liquidity: Option<Liquidity>,
    volume: Option<Volume>,
    txns: Option<Transactions>,
    pair_created_at: Option<i64>,
    fdv: Option<f64>,
    market_cap: Option<f64>,
}

impl MarketDataProvider for Dex {
    fn profiles(&mut self) -> Result<Vec<String>> {
        let profiles: Vec<Profile> = self.get("/token-profiles/latest/v1")?;
        Ok(profiles
            .into_iter()
            .filter(|x| x.chain_id == "solana" && address(&x.token_address))
            .map(|x| x.token_address)
            .collect())
    }

    fn pairs(&mut self, mints: &[String]) -> Result<Vec<Pair>> {
        if mints.is_empty() || mints.len() > 10 || !mints.iter().all(|m| address(m)) {
            return Err("invalid Solana mint list".into());
        }
        self.get(&format!("/tokens/v1/solana/{}", mints.join(",")))
    }
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Sample {
    mint: String,
    pool: String,
    dex: String,
    quote: String,
    symbol: Option<String>,
    price_usd: Option<String>,
    liquidity_usd: Option<f64>,
    volume_5m_usd: Option<f64>,
    buys_5m: Option<u64>,
    sells_5m: Option<u64>,
    created_ms: Option<i64>,
    market_cap_usd: Option<f64>,
    fdv_usd: Option<f64>,
}

#[derive(Deserialize)]
struct Liquidity {
    usd: Option<f64>,
}
#[derive(Deserialize)]
struct Volume {
    m5: Option<f64>,
}
#[derive(Deserialize)]
struct Transactions {
    m5: Option<Activity>,
}
#[derive(Deserialize)]
struct Activity {
    buys: Option<u64>,
    sells: Option<u64>,
}

fn safe_symbol(s: &str) -> bool {
    s.len() <= 32 && !s.is_empty() && s.chars().all(|c| c.is_alphanumeric() || "_-.".contains(c))
}

impl Sample {
    fn validate_row(&self, row: &rusqlite::Row, offset: usize, t: i64) -> Result<()> {
        self.validate()?;
        if !(0..=quantforge_core::wire::MAX_SAFE_INTEGER as i64).contains(&t)
            || self.created_ms.is_some_and(|ms| ms > t)
            || [&self.mint, &self.pool, &self.dex, &self.quote]
                .into_iter()
                .enumerate()
                .any(|(i, id)| row.get::<_, String>(offset + i).ok().as_ref() != Some(id))
        {
            return Err("corrupt cached identity or time".into());
        }
        Ok(())
    }

    fn validate(&self) -> Result<()> {
        if !address(&self.mint)
            || !address(&self.pool)
            || !address(&self.quote)
            || self.mint == self.quote
            || self.dex.is_empty()
            || self.dex.len() > 48
            || !self
                .dex
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
            || self.symbol.as_ref().is_some_and(|s| !safe_symbol(s))
            || self.created_ms.is_some_and(|t| t < 0)
            || [
                self.fdv_usd,
                self.market_cap_usd,
                self.liquidity_usd,
                self.volume_5m_usd,
            ]
            .into_iter()
            .flatten()
            .any(|v| !v.is_finite() || v < 0.0)
            || [self.buys_5m, self.sells_5m]
                .into_iter()
                .flatten()
                .any(|n| n > quantforge_core::wire::MAX_SAFE_INTEGER)
            || self.price_usd.as_ref().is_some_and(|s| {
                s.len() > 64
                    || !s.bytes().all(|b| b.is_ascii_digit() || b == b'.')
                    || !s.parse::<f64>().is_ok_and(|v| v.is_finite() && v > 0.0)
            })
        {
            return Err("invalid provider identity or measurement".into());
        }
        Ok(())
    }
}

fn collect(provider: &mut impl MarketDataProvider, requested: &[String]) -> Result<Vec<Sample>> {
    let mut mints = if requested.is_empty() {
        provider.profiles()?
    } else {
        requested.to_vec()
    };
    let mut seen = BTreeSet::new();
    mints.retain(|m| seen.insert(m.clone()));
    mints.truncate(10);
    if mints.is_empty() {
        return Err("no Solana profiles available in the sample".into());
    }
    let pairs = provider.pairs(&mints)?;
    let mut keys = BTreeSet::new();
    let mut samples = Vec::new();
    for p in pairs {
        if p.chain_id != "solana" || !mints.contains(&p.base_token.address) {
            continue;
        }
        let activity = p.txns.and_then(|v| v.m5);
        let sample = Sample {
            mint: p.base_token.address,
            dex: p.dex_id,
            pool: p.pair_address,
            quote: p.quote_token.address,
            symbol: p.base_token.symbol.filter(|s| safe_symbol(s)),
            price_usd: p.price_usd,
            liquidity_usd: p.liquidity.and_then(|v| v.usd),
            volume_5m_usd: p.volume.and_then(|v| v.m5),
            buys_5m: activity.as_ref().and_then(|v| v.buys),
            sells_5m: activity.and_then(|v| v.sells),
            created_ms: p.pair_created_at,
            market_cap_usd: p.market_cap,
            fdv_usd: p.fdv,
        };
        sample.validate()?;
        let key = (
            sample.mint.clone(),
            sample.dex.clone(),
            sample.pool.clone(),
            sample.quote.clone(),
        );
        if keys.insert(key) {
            samples.push(sample);
        }
        if samples.len() > 256 {
            return Err("provider batch too large".into());
        }
    }
    if samples.is_empty() {
        return Err("no matching base-token pools".into());
    }
    Ok(samples)
}

fn save(db: &mut Connection, samples: &[Sample], time: i64) -> Result<()> {
    let tx = db.transaction()?;
    for s in samples {
        if s.created_ms.is_some_and(|ms| ms > time) {
            return Err("pool creation after reception".into());
        }
        tx.execute(
            "INSERT INTO snapshots VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
            params![
                time,
                s.mint,
                s.pool,
                s.dex,
                s.quote,
                serde_json::to_string(s)?
            ],
        )?;
    }
    tx.execute(
        "UPDATE feed SET last_batch=?,failures=0,next_ms=? WHERE id=1",
        params![time, time + TTL],
    )?;
    tx.commit()?;
    Ok(())
}

pub fn history(db: &Connection, mint: Option<&str>) -> Result<Value> {
    if mint.is_some_and(|m| !address(m)) {
        return Err("invalid mint address".into());
    }
    let mut stmt=db.prepare("SELECT received_ms,payload,
        (SELECT min(received_ms) FROM snapshots y WHERE (y.mint,y.pool,y.dex,y.quote)=(s.mint,s.pool,s.dex,s.quote)),
        (SELECT payload FROM snapshots y WHERE (y.mint,y.pool,y.dex,y.quote)=(s.mint,s.pool,s.dex,s.quote) AND y.received_ms<s.received_ms ORDER BY received_ms DESC LIMIT 1),
        (SELECT min(received_ms) FROM snapshots y WHERE y.mint=s.mint),mint,pool,dex,quote
        FROM snapshots s WHERE (CASE WHEN ?1 IS NULL THEN received_ms=(SELECT last_batch FROM feed) ELSE mint=?1 END)
        ORDER BY received_ms DESC,mint,pool,dex,quote LIMIT 256")?;
    let mut rows = stmt.query([mint])?;
    let mut samples = Vec::new();
    let clock = now()?;
    while let Some(row) = rows.next()? {
        let t: i64 = row.get(0)?;
        let s: Sample =
            serde_json::from_str(&row.get::<_, String>(1)?).map_err(|_| "corrupt cached sample")?;
        let prev: Option<Sample> = row
            .get::<_, Option<String>>(3)?
            .map(|x| serde_json::from_str(&x))
            .transpose()
            .map_err(|_| "corrupt preceding sample")?;
        for sample in std::iter::once(&s).chain(prev.as_ref()) {
            sample.validate_row(row, 5, t)?;
        }
        let mut item = serde_json::to_value(&s)?;
        item["mint_first_seen_ms"] = json!(row.get::<_, i64>(4)?);
        item["received_ms"] = json!(t);
        item["first_seen_ms"] = json!(row.get::<_, i64>(2)?);
        item["risk"] = assess(&s, prev.as_ref(), clock, t);
        samples.push(item);
    }
    Ok(
        json!({"schema":"qf-scan/1","source":SOURCE,"network":"solana","synthetic":false,"read_only":true,"samples":samples}),
    )
}

fn assess(s: &Sample, prev: Option<&Sample>, clock: i64, t: i64) -> Value {
    let mut flags = Vec::new();
    let mut missing = vec![
        "mint_authority",
        "freeze_authority",
        "token_extensions",
        "holder_concentration",
        "executable_depth",
        "source_time",
    ];
    if clock < t || clock.saturating_sub(t) > 120000 {
        flags.push("stale_or_clock_skew");
    }
    if s.price_usd.is_none() {
        missing.push("price_usd");
    }
    match s.liquidity_usd {
        None => missing.push("liquidity"),
        Some(v) if v < 25000.0 => flags.push("low_liquidity"),
        _ => {}
    }
    let change = prev
        .and_then(|x| x.liquidity_usd)
        .filter(|v| *v > 0.0)
        .zip(s.liquidity_usd)
        .map(|(old, new)| new / old - 1.0)
        .filter(|x| x.is_finite());
    if change.is_some_and(|v| v <= -0.5) {
        flags.push("liquidity_drop");
    }
    if let (Some(v), Some(l)) = (s.volume_5m_usd, s.liquidity_usd)
        && l > 0.0
        && v / l >= 3.0
    {
        flags.push("high_turnover");
    }
    json!({"model":"evidence/1","state":if flags.is_empty(){"UNKNOWN"}else{"FLAGGED"},"flags":flags,"missing":missing,"liquidity_change":change,"execution_permitted":false})
}

pub fn scan(db: &mut Connection, requested: &[String], offline: bool) -> Result<Value> {
    if requested.len() > 10 || !requested.iter().all(|m| address(m)) {
        return Err("expected at most ten Solana mints".into());
    }
    let t = now()?;
    if !offline {
        let admitted = db.execute(
            "UPDATE feed SET next_ms=? WHERE id=1 AND next_ms<=?",
            params![t + TTL, t],
        )?;
        if admitted == 1 {
            let mut provider = Dex::new();
            match collect(&mut provider, requested) {
                Ok(samples) => save(db, &samples, now()?)?,
                Err(e) => {
                    let end = now()?;
                    db.execute("UPDATE feed SET failures=min(failures+1,3),next_ms=max(?,?+CASE WHEN failures>=2 THEN 300000 ELSE 60000 END)",params![provider.retry_at,end])?;
                    return Err(e);
                }
            }
        } else if db.query_row("SELECT failures FROM feed", [], |row| row.get::<_, u32>(0))? > 0 {
            return Err(
                "provider cooling down, use --offline to inspect cached observations".into(),
            );
        }
    }
    let mut report = history(db, None)?;
    let samples = report["samples"].as_array_mut().ok_or("invalid cache")?;
    if !requested.is_empty() {
        samples.retain(|sample| requested.iter().any(|m| sample["mint"] == *m));
    }
    if samples.is_empty() {
        return Err("no matching saved batch, retry after the 60-second cooldown".into());
    }
    report["cached"] =
        json!(offline || samples[0]["received_ms"].as_i64().is_some_and(|ms| ms < t));
    Ok(report)
}

/// Count continuous price coverage, preserving every observed market identity.
pub fn coverage(db: &Connection, horizon: usize) -> Result<Value> {
    let mut statement=db.prepare("SELECT mint,pool,dex,quote,received_ms,payload FROM snapshots ORDER BY mint,pool,dex,quote,received_ms")?;
    let mut rows = statement.query([])?;
    let (mut mints, mut pools, mut observations, mut gaps, mut missing, mut eligible) =
        (0, 0, 0, 0, 0, 0);
    let mut last: Option<(Sample, i64)> = None;
    let mut streak = 0;
    let mut longest = 0;
    let required = horizon + 4;
    let mut counted = false;
    while let Some(row) = rows.next()? {
        let t = row.get::<_, i64>(4)?;
        let s: Sample = serde_json::from_str(&row.get::<_, String>(5)?)
            .map_err(|_| "invalid stored observation")?;
        s.validate_row(row, 0, t)?;
        observations += 1;
        if last.as_ref().is_none_or(|(prev, _)| prev.mint != s.mint) {
            mints += 1;
        }
        if let Some((prev, before)) = &last
            && (prev.mint.as_str(), &prev.pool, &prev.dex, &prev.quote)
                == (s.mint.as_str(), &s.pool, &s.dex, &s.quote)
        {
            let interval = t - before;
            if interval > 90000 {
                gaps += 1;
            }
            if !(45000..=90000).contains(&interval) {
                streak = 0;
            }
        } else {
            pools += 1;
            counted = false;
            streak = 0;
        }
        if s.price_usd.is_none() {
            missing += 1;
            streak = 0;
        } else {
            streak += 1;
        }
        longest = longest.max(streak);
        if !counted && streak >= required {
            eligible += 1;
            counted = true;
        }
        last = Some((s, t));
    }
    Ok(
        json!({"schema":"qf-coverage/1","synthetic":false,"network":"solana","source":SOURCE,
        "observations":observations,"mints":mints,"pools":pools,"missing_prices":missing,
        "gaps_over_90s":gaps,"longest_price_run":longest,"required_observations":required,"eligible_pools":eligible,
        "training":"disabled","limitation":"Coverage screen only. Independent outcomes, executable depth and a time split are required."}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    const MINT: &str = "So11111111111111111111111111111111111111112";
    const ADDR: &str = "11111111111111111111111111111111";
    const POOL: &str = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA";
    struct Mock(Vec<Value>);
    impl MarketDataProvider for Mock {
        fn profiles(&mut self) -> Result<Vec<String>> {
            Ok(vec![MINT.into(), MINT.into()])
        }
        fn pairs(&mut self, mints: &[String]) -> Result<Vec<Pair>> {
            assert_eq!(mints, [MINT]);
            if self.0.is_empty() {
                return Err("offline".into());
            }
            Ok(serde_json::from_value(json!(self.0))?)
        }
    }
    fn pair(pool: &str) -> Value {
        json!({"chainId":"solana","dexId":"synthetic","pairAddress":pool,
        "baseToken":{"address":MINT,"symbol":"</script>"},"quoteToken":{"address":ADDR}})
    }
    #[test]
    fn rejects_bad_feeds_and_respects_cooldowns() {
        assert_eq!(retry_at("45", 300), Some(45300));
        assert_eq!(retry_at("Thu, 01 Jan 1970 00:01:00 GMT", 0), Some(60000));
        assert_eq!(retry_at("junk", 0), None);
        for bad in [
            "abcd",
            "111111111111111111111111111111111",
            "So1111111111111111111111111111111111111111/",
        ] {
            assert!(!address(bad));
        }
        assert!(collect(&mut Mock(vec![]), &[]).is_err());
        for malformed in [
            json!({"priceUsd":"NaN"}),
            json!({"liquidity":{"usd":-1}}),
            json!({"txns":{"m5":{"buys":"2"}}}),
            json!({"volume":1}),
        ] {
            let mut p = pair(POOL);
            p.as_object_mut()
                .unwrap()
                .extend(malformed.as_object().unwrap().clone());
            assert!(collect(&mut Mock(vec![p]), &[]).is_err());
        }
    }
    #[test]
    fn multi_pool_snapshot_is_atomic_and_missing_evidence_is_unknown() {
        let mut db = Connection::open_in_memory().unwrap();
        crate::store::init(&mut db).unwrap();
        assert!(scan(&mut db, &[], true).is_err());
        let mut batch = collect(&mut Mock(vec![pair(POOL), pair(POOL), pair(ADDR)]), &[]).unwrap();
        assert_eq!(batch.len(), 2);
        let t = now().unwrap();
        batch[1].created_ms = Some(t + 1);
        assert!(save(&mut db, &batch, t).is_err());
        assert_eq!(
            db.query_row("SELECT count(*) FROM snapshots", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            0
        );
        batch[1].created_ms = None;
        batch[0].liquidity_usd = Some(100000.0);
        save(&mut db, &batch, t - 10).unwrap();
        batch[0].liquidity_usd = Some(10000.0);
        save(&mut db, &batch, t).unwrap();
        save(&mut db, &batch, t).unwrap();
        let data = scan(&mut db, &[MINT.into()], true).unwrap();
        let rows = data["samples"].as_array().unwrap();
        assert_eq!(rows.len(), 2);
        assert!(rows[0]["symbol"].is_null());
        assert_eq!(rows[0]["risk"]["state"], "UNKNOWN");
        assert_eq!(
            rows[1]["risk"]["flags"],
            json!(["low_liquidity", "liquidity_drop"])
        );
        assert_eq!(rows[1]["first_seen_ms"], t - 10);
        assert_eq!(
            history(&db, Some(MINT)).unwrap()["samples"]
                .as_array()
                .unwrap()
                .len(),
            4
        );
        let report = coverage(&db, 10).unwrap();
        assert_eq!(report["pools"], 2);
        assert_eq!(report["mints"], 1);
        assert_eq!(report["missing_prices"], 4);
        assert_eq!(report["eligible_pools"], 0);
        batch[0].price_usd = Some("0.001".into());
        for i in 1..=14 {
            save(&mut db, &batch[..1], t + 60000 * i).unwrap();
        }
        assert_eq!(coverage(&db, 10).unwrap()["eligible_pools"], 1);
        save(&mut db, &batch[..1], t + 60000 * 20).unwrap();
        assert_eq!(coverage(&db, 10).unwrap()["gaps_over_90s"], 1);
        db.execute("UPDATE snapshots SET payload='{}'", []).unwrap();
        assert!(history(&db, None).is_err());
    }
}
