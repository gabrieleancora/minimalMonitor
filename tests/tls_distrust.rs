//! WP07-R1: exercise distrust independently of expiry, name and signature errors.
//! Public SPKIs only; certificates and unrelated issuer keys are generated in memory.
use rcgen::{
    BasicConstraints, CertificateParams, CertifiedIssuer, IsCa, KeyPair, PublicKeyData,
    SignatureAlgorithm,
};
use std::{sync::Arc, time::Duration};
use tokio_rustls::rustls::{
    CertificateError, Error, OtherError, RootCertStore,
    client::{WebPkiServerVerifier, danger::ServerCertVerifier},
    pki_types::{ServerName, UnixTime},
};

const DISTRUSTED: &[&[u8]] = &[
    include_bytes!("fixtures/tls-distrust/EMDVTLSCAG3B.spki.der"),
    include_bytes!("fixtures/tls-distrust/EMDVTLSCAG3C.spki.der"),
    include_bytes!("fixtures/tls-distrust/EMEVTLSCAG3B.spki.der"),
    include_bytes!("fixtures/tls-distrust/EMEVTLSCAG3C.spki.der"),
    include_bytes!("fixtures/tls-distrust/EMOVTLSCAG3B.spki.der"),
    include_bytes!("fixtures/tls-distrust/EMOVTLSCAG3C.spki.der"),
    include_bytes!("fixtures/tls-distrust/EMOVCSCAG3B.spki.der"),
    include_bytes!("fixtures/tls-distrust/EMOVCSCAG3C.spki.der"),
];

struct PublicPoint<'a>(&'a [u8]);
impl PublicKeyData for PublicPoint<'_> {
    fn der_bytes(&self) -> &[u8] {
        // These reviewed fixtures contain an 18-byte P-384 AlgorithmIdentifier,
        // followed by BIT STRING tag/length/unused-bits and the 97-byte point.
        assert_eq!(
            &self.0[..21],
            &[
                0x30, 0x10, 0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02, 0x01, 0x06, 0x05, 0x2b,
                0x81, 0x04, 0x00, 0x22, 0x03, 0x62, 0x00,
            ]
        );
        assert_eq!(self.0.len(), 118);
        &self.0[21..]
    }
    fn algorithm(&self) -> &'static SignatureAlgorithm {
        &rcgen::PKCS_ECDSA_P384_SHA384
    }
}

#[test]
fn bundled_public_roots_exclude_distrusted_emsign_anchor() {
    let old_anchor = include_bytes!("fixtures/tls-distrust/emsign-g3-root.spki.der");
    assert!(!webpki_roots::TLS_SERVER_ROOTS.is_empty());
    assert!(
        webpki_roots::TLS_SERVER_ROOTS
            .iter()
            .all(|anchor| { anchor.subject_public_key_info.as_ref() != old_anchor.as_slice() })
    );
}

#[test]
fn distrusted_public_keys_fail_verification_while_fresh_keys_pass() {
    let mut params = CertificateParams::default();
    params.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
    let issuer = CertifiedIssuer::self_signed(params, KeyPair::generate().unwrap()).unwrap();
    let mut roots = RootCertStore::from_iter(webpki_roots::TLS_SERVER_ROOTS.iter().cloned());
    roots.add(issuer.der().clone()).unwrap();
    let verifier = WebPkiServerVerifier::builder(Arc::new(roots))
        .build()
        .unwrap();
    let now = UnixTime::since_unix_epoch(Duration::from_secs(1_700_000_000));

    // Exercise the ordinary probe name and fixed notification name without DNS,
    // connections, token provisioning, remote sends or disabled verification.
    for hostname in ["fixture.invalid", "api.telegram.org"] {
        let params = CertificateParams::new(vec![hostname.into()]).unwrap();
        let server_name = ServerName::try_from(hostname).unwrap();
        let fresh = params
            .signed_by(&KeyPair::generate().unwrap(), &issuer)
            .unwrap();
        verifier
            .verify_server_cert(fresh.der(), &[], &server_name, &[], now)
            .unwrap();

        for spki in DISTRUSTED {
            let cert = params.signed_by(&PublicPoint(spki), &issuer).unwrap();
            // A well-formed, in-date and correctly signed certificate must be
            // rejected for its public key, not an unrelated validation failure.
            let error = verifier
                .verify_server_cert(cert.der(), &[], &server_name, &[], now)
                .unwrap_err();
            match error {
                Error::InvalidCertificate(CertificateError::Other(OtherError(error))) => {
                    assert_eq!(format!("{error:?}"), "CertDistrusted");
                }
                other => panic!("expected specific public-key distrust, got {other:?}"),
            }
        }
    }
}
