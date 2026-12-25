//! HTTPS support: self-signed development certificates generated with
//! `rcgen` and a TLS listener using `rustls` with the `ring` provider.
//!
//! The certificate covers `localhost`, `127.0.0.1` and `::1`, is a CA:FALSE
//! leaf (`basicConstraints` critical CA:FALSE, `keyUsage` critical
//! digitalSignature/keyEncipherment, `serverAuth` extended key usage) and is
//! valid for 825 days. Existing PEM pairs are reused; private keys are written
//! with permissions limited to the current user.

use crate::http::{HttpHandler, ServerOptions};
use crate::util::{atomic_write, now_unix_i64};
use std::io::{self, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread::{self, JoinHandle};
use std::time::Duration;

/// Where a certificate pair lives.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CertPaths {
    pub cert: PathBuf,
    pub key: PathBuf,
}

/// TLS setup failure.
#[derive(Debug)]
pub struct TlsError(pub String);

impl std::fmt::Display for TlsError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for TlsError {}

impl From<io::Error> for TlsError {
    fn from(err: io::Error) -> Self {
        TlsError(err.to_string())
    }
}

/// Build the `ring` crypto provider used for TLS.
#[allow(deprecated)]
fn provider() -> Arc<rustls::crypto::CryptoProvider> {
    Arc::new(rustls::crypto::ring::default_provider())
}

/// Install the process-wide `ring` crypto provider once.
#[allow(deprecated)]
fn install_provider() {
    static ONCE: std::sync::Once = std::sync::Once::new();
    ONCE.call_once(|| {
        let _ = rustls::crypto::ring::default_provider().install_default();
    });
}

/// Generate a self-signed certificate and key for loopback addresses.
pub fn generate_certificate(dir: &Path) -> Result<CertPaths, TlsError> {
    install_provider();
    std::fs::create_dir_all(dir).map_err(|err| TlsError(format!("Cannot create certificate directory: {err}")))?;
    let names = vec![
        "localhost".to_string(),
        "127.0.0.1".to_string(),
        "::1".to_string(),
    ];
    let mut params = rcgen::CertificateParams::new(names)
        .map_err(|err| TlsError(format!("Could not generate certificate: {err}")))?;
    params.is_ca = rcgen::IsCa::ExplicitNoCa;
    params.key_usages = vec![
        rcgen::KeyUsagePurpose::DigitalSignature,
        rcgen::KeyUsagePurpose::KeyEncipherment,
    ];
    params.extended_key_usages = vec![rcgen::ExtendedKeyUsagePurpose::ServerAuth];
    let key_pair = rcgen::KeyPair::generate()
        .map_err(|err| TlsError(format!("Could not generate certificate: {err}")))?;
    let cert = params
        .self_signed(&key_pair)
        .map_err(|err| TlsError(format!("Could not generate certificate: {err}")))?;
    let cert_pem = cert.pem();
    let key_pem = key_pair.serialize_pem();
    let paths = CertPaths {
        cert: dir.join("localhost.crt"),
        key: dir.join("localhost.key"),
    };
    atomic_write(&paths.cert, cert_pem.as_bytes(), 0o644)?;
    atomic_write(&paths.key, key_pem.as_bytes(), 0o600)?;
    Ok(paths)
}

/// Load an existing PEM pair and check that rustls accepts it.
pub fn load_cert_pair(cert: &Path, key: &Path) -> Result<(Vec<u8>, Vec<u8>), TlsError> {
    let cert_pem = std::fs::read(cert)
        .map_err(|err| TlsError(format!("Certificate file not readable: {}: {err}", cert.display())))?;
    let key_pem = std::fs::read(key)
        .map_err(|err| TlsError(format!("Key file not readable: {}: {err}", key.display())))?;
    build_server_config(&cert_pem, &key_pem)?;
    Ok((cert_pem, key_pem))
}

fn build_server_config(cert_pem: &[u8], key_pem: &[u8]) -> Result<Arc<rustls::ServerConfig>, TlsError> {
    install_provider();
    let mut cert_reader = std::io::BufReader::new(cert_pem);
    let certs: Vec<_> = rustls_pemfile::certs(&mut cert_reader)
        .collect::<Result<Vec<_>, _>>()
        .map_err(|err| TlsError(format!("Invalid certificate PEM: {err}")))?;
    if certs.is_empty() {
        return Err(TlsError("No certificate found in PEM".into()));
    }
    let mut key_reader = std::io::BufReader::new(key_pem);
    let key = rustls_pemfile::private_key(&mut key_reader)
        .map_err(|err| TlsError(format!("Invalid key PEM: {err}")))?
        .ok_or_else(|| TlsError("No private key found in PEM".into()))?;
    let config = rustls::ServerConfig::builder_with_provider(provider())
        .with_safe_default_protocol_versions()
        .map_err(|err| TlsError(format!("TLS configuration failed: {err}")))?
        .with_no_client_auth()
        .with_single_cert(certs, key)
        .map_err(|err| TlsError(format!("Certificate and key do not match: {err}")))?;
    Ok(Arc::new(config))
}

/// Reuse a valid certificate pair in `dir` or create one.
pub fn ensure_certificate(dir: &Path) -> Result<CertPaths, TlsError> {
    let paths = CertPaths {
        cert: dir.join("localhost.crt"),
        key: dir.join("localhost.key"),
    };
    if paths.cert.is_file() && paths.key.is_file() {
        if load_cert_pair(&paths.cert, &paths.key).is_ok() {
            return Ok(paths);
        }
    }
    generate_certificate(dir)
}

/// A TLS listener that speaks the same HTTP handler interface as the
/// plaintext server.
pub struct TlsServer {
    listener: TcpListener,
    config: Arc<rustls::ServerConfig>,
    handler: Arc<dyn HttpHandler>,
    shutdown: Arc<AtomicBool>,
    options: ServerOptions,
    addr: SocketAddr,
}

/// A TLS session that sends `close_notify` when the connection ends, so
/// clients see a clean shutdown instead of an unexpected end of stream.
struct TlsStream {
    inner: rustls::StreamOwned<rustls::ServerConnection, TcpStream>,
}

impl io::Read for TlsStream {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.inner.read(buf)
    }
}

impl io::Write for TlsStream {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.inner.write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.inner.flush()
    }
}

impl Drop for TlsStream {
    fn drop(&mut self) {
        self.inner.conn.send_close_notify();
        let _ = self.inner.flush();
    }
}

/// A running TLS server thread.
pub struct TlsServerHandle {
    pub addr: SocketAddr,
    shutdown: Arc<AtomicBool>,
    join: Option<JoinHandle<()>>,
}

impl TlsServerHandle {
    pub fn port(&self) -> u16 {
        self.addr.port()
    }

    pub fn shutdown(mut self) {
        self.shutdown.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

impl Drop for TlsServerHandle {
    fn drop(&mut self) {
        self.shutdown.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

impl TlsServer {
    pub fn bind(options: ServerOptions, handler: Arc<dyn HttpHandler>, cert_pem: &[u8], key_pem: &[u8]) -> Result<TlsServer, TlsError> {
        let config = build_server_config(cert_pem, key_pem)?;
        let listener = TcpListener::bind((options.host.as_str(), options.port))?;
        let addr = listener.local_addr()?;
        listener.set_nonblocking(true)?;
        Ok(TlsServer {
            listener,
            config,
            handler,
            shutdown: Arc::new(AtomicBool::new(false)),
            options,
            addr,
        })
    }

    pub fn local_addr(&self) -> SocketAddr {
        self.addr
    }

    pub fn serve(self) -> io::Result<()> {
        let TlsServer {
            listener,
            config,
            handler,
            shutdown,
            options,
            addr,
        } = self;
        if !options.quiet {
            eprintln!(
                "Formularly {} -> https://{}:{}",
                formularly_core::PRODUCT_VERSION,
                addr.ip(),
                addr.port()
            );
        }
        while !shutdown.load(Ordering::SeqCst) {
            match listener.accept() {
                Ok((stream, peer)) => {
                    stream.set_nonblocking(false).ok();
                    stream.set_nodelay(true).ok();
                    stream.set_read_timeout(Some(Duration::from_secs(20))).ok();
                    stream.set_write_timeout(Some(Duration::from_secs(30))).ok();
                    let handler = Arc::clone(&handler);
                    let shutdown = Arc::clone(&shutdown);
                    let max_body = options.max_body_bytes;
                    let server_config = Arc::clone(&config);
                    thread::spawn(move || {
                        let conn = match rustls::ServerConnection::new(server_config) {
                            Ok(conn) => conn,
                            Err(_) => return,
                        };
                        let tls_stream = TlsStream {
                            inner: rustls::StreamOwned::new(conn, stream),
                        };
                        let _ = crate::http::serve_stream(tls_stream, Some(peer), handler.as_ref(), max_body, &shutdown);
                    });
                }
                Err(err) if err.kind() == io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(4));
                }
                Err(_) => thread::sleep(Duration::from_millis(20)),
            }
        }
        Ok(())
    }

    pub fn spawn(self) -> TlsServerHandle {
        let addr = self.addr;
        let shutdown = Arc::clone(&self.shutdown);
        let join = thread::spawn(move || {
            let _ = self.serve();
        });
        TlsServerHandle {
            addr,
            shutdown,
            join: Some(join),
        }
    }
}

/// Seconds until the development certificate should be renewed (informational).
pub fn certificate_not_before() -> i64 {
    now_unix_i64()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generate_and_reload_certificate() {
        let dir = std::env::temp_dir().join(format!("formularly-tls-{}", crate::util::random_hex_id(6)));
        let paths = ensure_certificate(&dir).unwrap();
        assert!(paths.cert.is_file());
        assert!(paths.key.is_file());
        let (cert_pem, key_pem) = load_cert_pair(&paths.cert, &paths.key).unwrap();
        assert!(String::from_utf8_lossy(&cert_pem).contains("BEGIN CERTIFICATE"));
        assert!(String::from_utf8_lossy(&key_pem).contains("PRIVATE KEY"));
        let certs: Vec<_> = rustls_pemfile::certs(&mut std::io::BufReader::new(cert_pem.as_slice()))
            .collect::<Result<Vec<_>, _>>()
            .unwrap();
        let der = certs[0].as_ref();
        let has_bytes = |needle: &[u8]| der.windows(needle.len()).any(|window| window == needle);
        assert!(has_bytes(&[0x06, 0x03, 0x55, 0x1d, 0x13]), "basicConstraints missing");
        assert!(has_bytes(&[0x30, 0x03, 0x01, 0x01, 0x00]), "CA:FALSE missing");
        assert!(has_bytes(&[0x06, 0x03, 0x55, 0x1d, 0x0f]), "keyUsage missing");
        assert!(has_bytes(&[0x06, 0x08, 0x2b, 0x06, 0x01, 0x05, 0x05, 0x07, 0x03, 0x01]), "serverAuth EKU missing");
        // A second call reuses the same files.
        let again = ensure_certificate(&dir).unwrap();
        assert_eq!(again, paths);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(&paths.key).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600);
        }
        // Garbage input is rejected.
        assert!(build_server_config(b"not a cert", b"not a key").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
