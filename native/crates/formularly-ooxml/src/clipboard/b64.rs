//! Base64url helpers shared by the clipboard picture carriers.

use base64::engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD};
use base64::Engine;

/// Base64url without padding; safe inside attributes, RTF and PNG text.
pub fn b64url_encode(data: &[u8]) -> String {
    URL_SAFE_NO_PAD.encode(data)
}

/// Decode base64url or standard base64, with or without padding.
pub fn b64url_decode(text: &str) -> Result<Vec<u8>, String> {
    let cleaned: String = text.chars().filter(|c| !c.is_whitespace()).collect();
    if cleaned.is_empty() {
        return Err("empty base64 payload".to_string());
    }
    let mut normalised: String = cleaned
        .replace('-', "+")
        .replace('_', "/")
        .trim_end_matches('=')
        .to_string();
    while normalised.len() % 4 != 0 {
        normalised.push('=');
    }
    STANDARD
        .decode(normalised.as_bytes())
        .map_err(|_| "invalid base64 payload".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trip_and_variants() {
        let data = b"{\"ast\": true}";
        let encoded = b64url_encode(data);
        assert!(!encoded.contains('='));
        assert_eq!(b64url_decode(&encoded).unwrap(), data);
        assert_eq!(b64url_decode(&format!("{}\n", encoded)).unwrap(), data);
        let standard = STANDARD.encode(data);
        assert_eq!(b64url_decode(&standard).unwrap(), data);
        assert!(b64url_decode("").is_err());
        assert!(b64url_decode("!!!").is_err());
    }
}
