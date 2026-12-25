#![cfg(feature = "tls")]
//! HTTPS tests: a development certificate is generated with `rcgen`, the
//! server terminates TLS with `rustls`, and a real TLS client checks the
//! health response.

mod common;

use common::TestEnv;
use formularly_server::http::ServerOptions;
use formularly_server::tls::{ensure_certificate, load_cert_pair, TlsServer};
use formularly_server::ServerBuilder;
use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::pki_types::{CertificateDer, ServerName, UnixTime};
use rustls::{DigitallySignedStruct, SignatureScheme};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::Arc;
use std::time::Duration;

#[derive(Debug)]
struct AcceptAnyCert;

impl ServerCertVerifier for AcceptAnyCert {
    fn verify_server_cert(
        &self,
        _end_entity: &CertificateDer<'_>,
        _intermediates: &[CertificateDer<'_>],
        _server_name: &ServerName<'_>,
        _ocsp_response: &[u8],
        _now: UnixTime,
    ) -> Result<ServerCertVerified, rustls::Error> {
        Ok(ServerCertVerified::assertion())
    }

    fn verify_tls12_signature(
        &self,
        _message: &[u8],
        _cert: &CertificateDer<'_>,
        _dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        Ok(HandshakeSignatureValid::assertion())
    }

    fn verify_tls13_signature(
        &self,
        _message: &[u8],
        _cert: &CertificateDer<'_>,
        _dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        Ok(HandshakeSignatureValid::assertion())
    }

    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        vec![
            SignatureScheme::RSA_PKCS1_SHA256,
            SignatureScheme::RSA_PSS_SHA256,
            SignatureScheme::ECDSA_NISTP256_SHA256,
            SignatureScheme::ED25519,
        ]
    }
}

#[allow(deprecated)]
fn client_config() -> Arc<rustls::ClientConfig> {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let config = rustls::ClientConfig::builder_with_provider(provider)
        .with_safe_default_protocol_versions()
        .unwrap()
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(AcceptAnyCert))
        .with_no_client_auth();
    Arc::new(config)
}

#[test]
fn https_health_round_trip() {
    let env = TestEnv::new("tls");
    let state = ServerBuilder::new(&env.root)
        .config(formularly_server::ServerConfig::new(&env.root))
        .port(0)
        .quiet(true)
        .config_dir(&env.config_dir)
        .runtime_dir(&env.runtime_dir)
        .build();
    let certs = ensure_certificate(&env.base.join("tls")).unwrap();
    let (cert_pem, key_pem) = load_cert_pair(&certs.cert, &certs.key).unwrap();
    let options = ServerOptions {
        host: "127.0.0.1".into(),
        port: 0,
        max_body_bytes: formularly_server::http::DEFAULT_MAX_BODY_BYTES,
        quiet: true,
    };
    let server = TlsServer::bind(options, state.clone(), &cert_pem, &key_pem).unwrap();
    let port = server.local_addr().port();
    let handle = server.spawn();

    let stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    let conn = rustls::ClientConnection::new(client_config(), ServerName::try_from("localhost").unwrap()).unwrap();
    let mut tls = rustls::StreamOwned::new(conn, stream);
    let request = format!("GET /api/health HTTP/1.1\r\nHost: localhost:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\n\r\n");
    tls.write_all(request.as_bytes()).unwrap();
    tls.flush().unwrap();
    let mut response = Vec::new();
    tls.read_to_end(&mut response).unwrap();
    let text = String::from_utf8_lossy(&response);
    assert!(text.starts_with("HTTP/1.1 200 OK"), "{}", &text[..text.len().min(200)]);
    let body = text.split("\r\n\r\n").nth(1).unwrap();
    let parsed: serde_json::Value = serde_json::from_str(body).unwrap();
    assert_eq!(parsed["ok"], true);
    assert_eq!(parsed["version"], "0.4.1.0");
    assert_eq!(parsed["tools"], 43);
    handle.shutdown();
    env.cleanup();
}
