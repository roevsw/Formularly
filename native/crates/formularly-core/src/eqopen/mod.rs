//! Equation links, single-use open tokens and per-user configuration paths.
//!
//! A token names one equation object (id, optional document and revision),
//! where it should open (``panel`` or ``window``), which host asked for it and
//! when it expires.  Tokens are URL-safe and HMAC-SHA256 signed with a
//! per-user key stored in the user's configuration directory.

pub mod links;
pub mod locks;
pub mod settings;
pub mod tokens;

pub use links::{
    alt_text, build_id_link, build_protocol_url, build_web_url, extract_equation_ids,
    extract_links, is_loopback_host, marker, normalize_base, parse_link,
    parse_token_or_link, OpenLink,
};
pub use locks::FileLock;
pub use settings::{config_dir, runtime_dir, SettingsError};
pub use tokens::{
    b64url_decode, b64url_encode, generate_key, load_or_create_key, new_nonce, OpenToken,
    TokenCodec, TokenError, CLOCK_SKEW_SECONDS, DEFAULT_TTL, KEYFILE_NAME, MAX_TOKEN_LENGTH,
    MODES, TOKEN_VERSION,
};
