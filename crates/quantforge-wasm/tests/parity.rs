use quantforge_wasm::evaluate;

#[test]
fn native_vectors() {
    for (i, input) in [
        include_str!("../../../fixtures/fx03.jsonl"),
        include_str!("../../../fixtures/fx04.jsonl"),
        include_str!("../../../fixtures/fx05.jsonl"),
    ]
    .iter()
    .enumerate()
    {
        let actual = quantforge_wasm::evaluate_market(input.as_bytes());
        assert!(actual.starts_with(r#"{"schema":"qf-market-report/1""#));
        println!("vector {} market {actual}", i + 3);
    }
    for (n, source) in [
        (1, include_str!("../../../fixtures/fx01.json")),
        (2, include_str!("../../../fixtures/fx02.json")),
    ] {
        for fee in 0..=15 {
            let input = source.replace("\"fee_minor\":\"1\"", &format!("\"fee_minor\":\"{fee}\""));
            let actual = evaluate(input.as_bytes(), false);
            let result: serde_json::Value = serde_json::from_str(&actual).unwrap();
            let cash = if n == 1 { 10020 - 2 * fee } else { 9900 - fee };
            assert_eq!(result["cash_minor"], cash.to_string());
            println!("vector {n} {fee} {actual}");
        }
    }
}

#[test]
fn structured_errors_and_json_lines() {
    assert_eq!(
        evaluate(include_bytes!("../../../fixtures/fx02.jsonl"), true),
        evaluate(include_bytes!("../../../fixtures/fx02.json"), false)
    );
    for (input, code) in [
        (b"{}".as_slice(), "InvalidRecord"),
        (&[0xff], "InvalidRecord"),
        (&vec![0; 1_048_577], "InputTooLarge"),
    ] {
        let response: serde_json::Value = serde_json::from_str(&evaluate(input, false)).unwrap();
        assert_eq!(response["error"]["code"], code);
    }
}
