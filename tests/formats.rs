use quantforge::{ErrorKind, ReplayError, Scenario, replay};
use quantforge_core::wire::{self, Error, Format::*, MAX_BYTES, MAX_EVENTS, MAX_LINE_BYTES};

const BUY_SELL: &str = include_str!("../fixtures/fx01.json");
const NO_EXIT: &str = include_str!("../fixtures/fx02.jsonl");

#[test]
fn old_and_new_apis_agree_with_fixed_reference_reports() {
    for (json, lines, scenario, output, expected) in [
        (
            BUY_SELL,
            include_str!("../fixtures/fx01.jsonl"),
            Scenario::fx01(),
            Json,
            include_str!("../fixtures/fx01.report.json").trim_end(),
        ),
        (
            include_str!("../fixtures/fx02.json"),
            NO_EXIT,
            Scenario::fx02(),
            JsonLines,
            include_str!("../fixtures/fx02.report.jsonl"),
        ),
    ] {
        assert_eq!(Scenario::from_json(json).unwrap(), scenario);
        assert_eq!(Scenario::from_jsonl(lines).unwrap(), scenario);
        let proof = wire::run(json.as_bytes(), Json).unwrap();
        assert_eq!(proof.report(), &replay(&scenario).unwrap());
        assert_eq!(wire::export(&proof, output).unwrap(), expected);
        let crlf = lines.trim_end().replace('\n', "\r\n");
        let other = wire::run(crlf.as_bytes(), JsonLines).unwrap();
        for f in [Json, JsonLines] {
            assert_eq!(wire::export(&proof, f), wire::export(&other, f));
        }
    }
}

#[test]
fn invalid_structure_is_never_silently_normalized() {
    for invalid in [
        BUY_SELL.replace("\"seq\":1", "\"seq\":3,\"seq\":1"),
        BUY_SELL.replace("\"events\"", "\"events\":[],\"events\""),
        BUY_SELL.replace("10000", "010000"),
        BUY_SELL.replace("\"10000\"", "10000"),
        BUY_SELL.replace("10000", "+1"),
        BUY_SELL.replace("10000", "1.1"),
        BUY_SELL.replace("10000", "1e2"),
        BUY_SELL.replace("10000", "-0"),
        BUY_SELL.replace("10000", &format!("{}0", u128::MAX)),
        BUY_SELL.replace("\"seq\":1", "\"seq\":9007199254740992"),
        BUY_SELL.replace("buy_fill", "other"),
        BUY_SELL.replace("true", "false"),
        BUY_SELL.replace("DEMO_A", "DEMO_B"),
        BUY_SELL.replace("USD", "SOL"),
        BUY_SELL.replace("scale\": 3", "scale\": 4"),
        BUY_SELL.replace("\"asset\"", "\"extra\":0,\"asset\""),
        BUY_SELL.replace("\"units\"", "\"extra\":0,\"units\""),
        BUY_SELL.replace("\"fee_minor\"", "\"fee\""),
        format!("{BUY_SELL}{{}}"),
    ] {
        assert!(Scenario::from_json(&invalid).is_err(), "{invalid}");
    }
    for invalid in [
        "",
        "\n",
        "{}\n",
        &NO_EXIT.replace("\n", "\n\n"),
        &NO_EXIT.replace("\"seq\":2", "\"seq\":2,\"units\":\"1\""),
    ] {
        assert!(Scenario::from_jsonl(invalid).is_err());
    }
    assert!(matches!(
        wire::run(b"\xff", Json),
        Err(Error::InvalidRecord { .. })
    ));
    assert!(matches!(
        Scenario::from_jsonl(&format!("{NO_EXIT}bad")),
        Err(Error::InvalidRecord { line: 4, .. })
    ));
    assert!(
        matches!(Scenario::from_json(&BUY_SELL.replace("scenario/1","scenario/2")), Err(Error::UnsupportedVersion {received, ..}) if received=="qf-scenario/2")
    );
}

#[test]
fn integers_beyond_js_precision_survive_and_overflow_is_rejected() {
    let source = BUY_SELL
        .replace("10000", &u128::MAX.to_string())
        .replace("\"12\"", "\"10\"");
    let proof = wire::run(source.as_bytes(), Json).unwrap();
    assert_eq!(proof.report().cash_minor(), u128::MAX - 2);
    let output = wire::export(&proof, Json).unwrap();
    assert!(output.contains(&format!("\"cash_minor\":\"{}\"", u128::MAX - 2)));
    assert!(matches!(
        Scenario::from_json(&source.replace("\"100\"", &format!("\"{}\"", u128::MAX))),
        Err(Error::Replay(ReplayError {
            seq: 1,
            kind: ErrorKind::ArithmeticOverflow
        }))
    ));
}

#[test]
fn replay_errors_keep_the_rejected_identifier() {
    for (seq, kind) in [
        (1, ErrorKind::DuplicateEvent),
        (0, ErrorKind::InvalidSequence),
    ] {
        let bad = NO_EXIT.replace("\"seq\":2", &format!("\"seq\":{seq}"));
        assert_eq!(
            Scenario::from_jsonl(&bad),
            Err(Error::Replay(ReplayError { seq, kind }))
        );
    }
    let bad = BUY_SELL.replace("10000", "0");
    assert_eq!(
        wire::run(bad.as_bytes(), Json).unwrap_err(),
        Error::Replay(ReplayError {
            seq: 1,
            kind: ErrorKind::InsufficientCash
        })
    );
    assert!(matches!(
        Scenario::from_json(&BUY_SELL.replace("2000", "999")),
        Err(Error::ClockRegression { seq: 2 })
    ));
    assert!(Scenario::from_json(&BUY_SELL.replace("2000", "1000")).is_ok());
}

#[test]
fn byte_line_and_event_limits_are_inclusive() {
    let mut input = BUY_SELL.as_bytes().to_vec();
    input.resize(MAX_BYTES, b' ');
    assert!(wire::run(&input, Json).is_ok());
    input.push(b' ');
    assert_eq!(wire::run(&input, Json).unwrap_err(), Error::InputTooLarge);
    let header = NO_EXIT.lines().next().unwrap();
    let mut line = header.as_bytes().to_vec();
    line.resize(MAX_LINE_BYTES, b' ');
    assert!(wire::run(&line, JsonLines).is_ok());
    line.push(b' ');
    assert!(matches!(
        wire::run(&line, JsonLines),
        Err(Error::LineTooLong { line: 1 })
    ));
    let events: Vec<_> = (0..=MAX_EVENTS)
        .map(|seq| format!(r#"{{"type":"market_unavailable","seq":{seq},"received_ms":0}}"#))
        .collect();
    for count in [MAX_EVENTS, MAX_EVENTS + 1] {
        let lines = format!("{header}\n{}", events[..count].join("\n"));
        let doc = format!(
            r#"{},"events":[{}]}}"#,
            &header[..header.len() - 1],
            events[..count].join(",")
        );
        for (s, f) in [(lines, JsonLines), (doc, Json)] {
            let result = wire::run(s.as_bytes(), f);
            if count == MAX_EVENTS {
                assert!(result.is_ok());
            } else {
                assert_eq!(result.unwrap_err(), Error::TooManyEvents);
            }
        }
    }
}

#[test]
fn separated_duplicate_is_not_an_unseen_backwards_id() {
    let source = format!(
        "{NO_EXIT}{}\n",
        NO_EXIT.lines().nth(1).unwrap().replace("1000", "3000")
    );
    assert_eq!(
        Scenario::from_jsonl(&source),
        Err(Error::Replay(ReplayError {
            seq: 1,
            kind: ErrorKind::DuplicateEvent
        }))
    );
}

#[test]
fn framing_and_depth_are_strict() {
    let header = NO_EXIT.lines().next().unwrap();
    let nested = format!("{}0{}", "[".repeat(500), "]".repeat(500));
    for event in [
        r#"["market_unavailable",1,1000]"#,
        r#"{"type":"buy_fill","type":"market_unavailable","seq":1,"received_ms":0}"#,
        &format!(r#"{{"type":"buy_fill","seq":{nested}}}"#),
    ] {
        let doc = format!(r#"{},"events":[{}]}}"#, &header[..header.len() - 1], event);
        assert!(Scenario::from_json(&doc).is_err());
    }
    for value in ["null", "[]"] {
        let line = format!(r#"{},"events":{value}}}"#, &header[..header.len() - 1]);
        assert!(Scenario::from_jsonl(&line).is_err());
    }
    assert!(Scenario::from_json(header).is_err());
}

#[test]
fn rounding_is_adverse_and_reported_in_ticks() {
    let source = BUY_SELL
        .replace("\"100\"", "\"1\"")
        .replace("\"10\"", "\"11\"");
    let proof = wire::run(source.as_bytes(), Json).unwrap();
    assert_eq!(proof.report().cash_minor(), 9997);
    let output = wire::export(&proof, Json).unwrap();
    assert!(output.contains(r#""gross_minor":"2","rounding_ticks":"9""#));
    assert!(output.contains(r#""gross_minor":"1","rounding_ticks":"2""#));
    assert!(matches!(
        Scenario::from_json(&source.replace("\"12\"", "\"1\"")),
        Err(Error::Replay(ReplayError {
            seq: 2,
            kind: ErrorKind::InvalidAmount
        }))
    ));
}

#[test]
fn bounded_mutations_are_rejected_or_replay_deterministically() {
    for (input, format) in [(BUY_SELL, Json), (NO_EXIT, JsonLines)] {
        for n in 0..input.len() {
            let mut mutated = input.as_bytes().to_vec();
            mutated[n] = n as u8;
            for data in [&mutated[..], &mutated[..n]] {
                let execute = || wire::run(data, format).and_then(|p| wire::export(&p, Json));
                assert_eq!(execute(), execute());
            }
        }
    }
}
