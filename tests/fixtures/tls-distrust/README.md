# Public-key distrust fixtures (WP07-R1)

These are public SubjectPublicKeyInfo **contents**, without the outer SEQUENCE
tag/length. There are no private keys, credentials or real monitored endpoints.
The test generates an unrelated signing CA in memory and gives otherwise valid
leaf certificates these public keys, requiring the specific `CertDistrusted`
result. Fresh unrelated keys are the positive control. No network is used.

The eight `EM*.spki.der` files are byte-for-byte copies from the crates.io
`rustls-webpki 0.103.16` package, `src/data/distrusted/`. See the
[upstream security change](https://github.com/rustls/webpki/pull/546) and retained
[license](LICENSE.webpki).

`emsign-g3-root.spki.der` is the public SPKI of the removed
`emSign ECC Root CA - G3` trust anchor, extracted from the crates.io
`webpki-roots 1.0.9` package's `src/lib.rs`. Its test ensures the current embedded
root set no longer includes this anchor. See the [advisory](https://rustsec.org/advisories/RUSTSEC-2026-0381.html)
and retained [license](LICENSE.webpki-roots).

SHA256:

| File | Digest |
| --- | --- |
| EMDVTLSCAG3B.spki.der | `2d5f988ee3ceaf696845a34299ca3e05816429cdb5de92427889533175f97b95` |
| EMDVTLSCAG3C.spki.der | `616e9a92539c40f454813f7fb8ae4a6db719498495215774f02d8b8b5a615d36` |
| EMEVTLSCAG3B.spki.der | `bdf5ab18303069ebc3e3ddbb0fc0613693acef01b2fb7be1a0624aab60fbff0d` |
| EMEVTLSCAG3C.spki.der | `b941c7577b918f7b9a9374aff3b02d8eda92545c86adb5b5268d1e121fe58ce2` |
| EMOVCSCAG3B.spki.der | `e8263cea915a92109a29fb497105dceeeb58fa099c2552c4082aff1e1a9a33b2` |
| EMOVCSCAG3C.spki.der | `09f75d128061fcdc6d31d8317ce3fe0aea4dab2c66777ce548858dd23f763ce7` |
| EMOVTLSCAG3B.spki.der | `7f09de2d155cc9fbc2dc4585f2c134ea3fc04ea9d9b3e31fa2d6bf9fdc0a02a2` |
| EMOVTLSCAG3C.spki.der | `6fc13706463e00b2cd2ae357f86de2441e59d501e322c7a02a531a9871e450f6` |
| emsign-g3-root.spki.der | `e5004cd7da050648e22344ab697f6975ad6a5a0c005428f1d6fca14e92c7582d` |
