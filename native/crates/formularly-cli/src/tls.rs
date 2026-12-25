#![allow(deprecated)]
//! TLS helpers for the loopback development certificate.
//!
//! HTTPS on the local server uses a self-signed development certificate made
//! with `rcgen` (or a supplied pair); the loopback client accepts that
//! certificate so command line tools and the readiness check can talk to the
//! local HTTPS endpoint without a system trust store entry.

use crate::args::{CliError, CliResult};
use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::pki_types::{CertificateDer, PrivateKeyDer, ServerName, UnixTime};
use rustls::{
    ClientConfig, ClientConnection, DigitallySignedStruct, ServerConfig, ServerConnection,
    SignatureScheme, StreamOwned,
};
use std::io::BufReader;
use std::net::TcpStream;
use std::sync::{Arc, Once};

static PROVIDER: Once = Once::new();

pub fn install_provider() {
    PROVIDER.call_once(|| {
        let _ = rustls::crypto::ring::default_provider().install_default();
    });
}

pub fn load_certs(pem: &[u8]) -> CliResult<Vec<CertificateDer<'static>>> {
    let mut reader = BufReader::new(pem);
    let certs: Result<Vec<_>, _> = rustls_pemfile::certs(&mut reader).collect();
    let certs = certs.map_err(|error| CliError::failure(format!("invalid certificate PEM: {error}")))?;
    if certs.is_empty() {
        return Err(CliError::failure("certificate PEM holds no certificates"));
    }
    Ok(certs)
}

pub fn load_key(pem: &[u8]) -> CliResult<PrivateKeyDer<'static>> {
    let mut reader = BufReader::new(pem);
    rustls_pemfile::private_key(&mut reader)
        .map_err(|error| CliError::failure(format!("invalid private key PEM: {error}")))?
        .ok_or_else(|| CliError::failure("private key PEM holds no key"))
}

pub fn server_config(cert_pem: &[u8], key_pem: &[u8]) -> CliResult<Arc<ServerConfig>> {
    install_provider();
    let certs = load_certs(cert_pem)?;
    let key = load_key(key_pem)?;
    let config = ServerConfig::builder()
        .with_no_client_auth()
        .with_single_cert(certs, key)
        .map_err(|error| CliError::failure(format!("cannot build TLS server: {error}")))?;
    Ok(Arc::new(config))
}

pub fn accept(
    config: Arc<ServerConfig>,
    stream: TcpStream,
) -> CliResult<StreamOwned<ServerConnection, TcpStream>> {
    install_provider();
    let connection = ServerConnection::new(config)
        .map_err(|error| CliError::failure(format!("TLS handshake setup failed: {error}")))?;
    Ok(StreamOwned::new(connection, stream))
}

/// Accepts any certificate: only used for loopback development certificates.
#[derive(Debug)]
struct LoopbackVerifier;

impl ServerCertVerifier for LoopbackVerifier {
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
        rustls::crypto::ring::default_provider()
            .signature_verification_algorithms
            .supported_schemes()
    }
}

pub fn connect(host: &str, stream: TcpStream) -> CliResult<StreamOwned<ClientConnection, TcpStream>> {
    install_provider();
    let config = ClientConfig::builder()
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(LoopbackVerifier))
        .with_no_client_auth();
    let server_name = ServerName::try_from(host.to_string())
        .or_else(|_| ServerName::try_from("localhost".to_string()))
        .map_err(|error| CliError::failure(format!("invalid TLS server name {host}: {error}")))?;
    let connection = ClientConnection::new(Arc::new(config), server_name)
        .map_err(|error| CliError::failure(format!("TLS client setup failed: {error}")))?;
    Ok(StreamOwned::new(connection, stream))
}
