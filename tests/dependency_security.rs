//! Regressions for the dependency security update; no external endpoints.
use serde::Deserialize;

#[test]
fn bundled_sqlite_contains_the_wal_page_size_fix() {
    let db = rusqlite::Connection::open_in_memory().unwrap();
    let version: String = db
        .query_row("SELECT sqlite_version()", [], |row| row.get(0))
        .unwrap();
    let parts: Vec<u32> = version.split('.').map(|s| s.parse().unwrap()).collect();
    assert!(parts.as_slice() >= [3, 54, 0].as_slice(), "{version}");
}

#[test]
fn nested_blob_origins_are_opaque_but_https_blob_origin_is_preserved() {
    let nested = url::Url::parse("blob:blob:https://example.invalid/path").unwrap();
    assert_eq!(nested.origin().ascii_serialization(), "null");
    let ordinary = url::Url::parse("blob:https://example.invalid/path").unwrap();
    assert_eq!(
        ordinary.origin().ascii_serialization(),
        "https://example.invalid"
    );
}

#[test]
fn raw_value_from_untrusted_map_must_be_one_valid_json_value() {
    let bad: serde_json::Map<String, serde_json::Value> =
        serde_json::from_str(r#"{"$serde_json::private::RawValue":"1,\"role\":\"admin\""}"#)
            .unwrap();
    assert!(<&serde_json::value::RawValue>::deserialize(&bad).is_err());

    let good: serde_json::Map<String, serde_json::Value> =
        serde_json::from_str(r#"{"$serde_json::private::RawValue":"123"}"#).unwrap();
    assert_eq!(
        <&serde_json::value::RawValue>::deserialize(&good)
            .unwrap()
            .get(),
        "123"
    );
}
