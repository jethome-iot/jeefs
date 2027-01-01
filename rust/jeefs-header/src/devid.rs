// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
// Copyright (c) 2026 JetHome. All rights reserved.
//! Device identity record operations, versions 1 and 2.
//!
//! A self-contained 256-byte signed blob stored as the JEEFS file
//! `device.id`. The header entry points gate on the JETHOME magic, so
//! the record has its own parallel module.

use core::mem::offset_of;

use crate::generated::*;
use crate::header::{detect_version, signature_for_layout, str_from_bytes};

pub const DEVID_RECORD_VERSION: u8 = 1;
/// Version of the record with an ECDSA P-384 signature.
pub const DEVID_RECORD_VERSION_2: u8 = 2;
// Both record versions have the same size and the same CRC position.
const DEVID_SIZE: usize = core::mem::size_of::<DeviceIdentityV1>();
const DEVID_CRC_OFFSET: usize = DEVID_SIZE - 4;

// The signed message: the record up to its signature, then the adjacent
// usid, cpuid and mac fields of the board header (the same offsets in v3
// and v4).
const SIGNED_RECORD_SIZE: usize = offset_of!(DeviceIdentityV2, signature);
const SIGNED_HEADER_START: usize = offset_of!(JeepromHeaderV4, usid);
const SIGNED_HEADER_END: usize = offset_of!(JeepromHeaderV4, reserved2);
const _: () = {
    assert!(core::mem::size_of::<DeviceIdentityV2>() == DEVID_SIZE);
    assert!(SIGNED_RECORD_SIZE + SIGNED_HEADER_END - SIGNED_HEADER_START == DEVID_SIGNING_SIZE);
    assert!(offset_of!(JeepromHeaderV3, usid) == offset_of!(JeepromHeaderV4, usid));
    assert!(offset_of!(JeepromHeaderV3, cpuid) == offset_of!(JeepromHeaderV4, cpuid));
    assert!(offset_of!(JeepromHeaderV3, mac) == offset_of!(JeepromHeaderV4, mac));
};

/// The algorithms a record version may carry; `None` for an unknown version.
fn record_signatures(record_version: u8) -> Option<&'static [SignatureAlgorithm]> {
    match record_version {
        DEVID_RECORD_VERSION => Some(DeviceIdentityV1::SIGNATURES),
        DEVID_RECORD_VERSION_2 => Some(DeviceIdentityV2::SIGNATURES),
        _ => None,
    }
}

/// Detect a device identity record. Returns the record_version — 1 for
/// [`DeviceIdentityV1`], 2 for [`DeviceIdentityV2`] — or `None` when the
/// magic or the record_version is unknown, or the signature_version is not
/// one this record version may carry. An erased (all-0x00/0xFF) buffer fails
/// the magic check — "no record", not "corrupt". Choose the type by the
/// returned version: the signature lies at a different offset in each.
pub fn devid_detect(data: &[u8]) -> Option<u8> {
    if data.len() < DEVID_SIZE {
        return None;
    }
    if &data[0..8] != DEVID_MAGIC {
        return None;
    }
    signature_for_layout(data[9], record_signatures(data[8])?).ok()?;
    Some(data[8])
}

/// Verify the record CRC32 (bytes 0-251, IEEE 802.3).
pub fn devid_verify_crc(data: &[u8]) -> bool {
    if devid_detect(data).is_none() {
        return false;
    }
    let stored = u32::from_le_bytes([
        data[DEVID_CRC_OFFSET],
        data[DEVID_CRC_OFFSET + 1],
        data[DEVID_CRC_OFFSET + 2],
        data[DEVID_CRC_OFFSET + 3],
    ]);
    stored == crc32fast::hash(&data[..DEVID_CRC_OFFSET])
}

/// Recalculate and store the record CRC32.
pub fn devid_update_crc(data: &mut [u8]) -> bool {
    if devid_detect(data).is_none() {
        return false;
    }
    let crc = crc32fast::hash(&data[..DEVID_CRC_OFFSET]);
    data[DEVID_CRC_OFFSET..DEVID_CRC_OFFSET + 4].copy_from_slice(&crc.to_le_bytes());
    true
}

/// Initialize an empty version 1 record: magic, record_version = 1, zeros, CRC.
pub fn devid_init(data: &mut [u8]) -> bool {
    devid_init_version(data, DEVID_RECORD_VERSION)
}

/// Initialize an empty record of the given version. Returns `false` for an
/// unknown version or a short buffer.
pub fn devid_init_version(data: &mut [u8], record_version: u8) -> bool {
    if data.len() < DEVID_SIZE || record_signatures(record_version).is_none() {
        return false;
    }
    data[..DEVID_SIZE].fill(0);
    data[0..8].copy_from_slice(DEVID_MAGIC);
    data[8] = record_version;
    devid_update_crc(data)
}

/// Store an algorithm and its raw r‖s signature; the rest of the signature
/// field is zeroed. With an empty `signature` only the algorithm is stored
/// and the field is zeroed: a record states its algorithm before the message
/// to sign is built.
///
/// Returns `false` and leaves the buffer untouched when it holds no record,
/// the record version may not carry the algorithm, or the signature is
/// neither empty nor exactly the algorithm's size. The CRC is not refreshed:
/// call [`devid_update_crc`] when done.
pub fn devid_set_signature(
    data: &mut [u8],
    algorithm: SignatureAlgorithm,
    signature: &[u8],
) -> bool {
    let Some(record_version) = devid_detect(data) else {
        return false;
    };
    let allowed = record_signatures(record_version).unwrap_or(&[]);
    if !allowed.contains(&algorithm)
        || !(signature.is_empty() || signature.len() == algorithm.signature_size())
    {
        return false;
    }
    let start = match record_version {
        DEVID_RECORD_VERSION_2 => offset_of!(DeviceIdentityV2, signature),
        _ => offset_of!(DeviceIdentityV1, signature),
    };
    // The signature field ends where the timestamp starts, in both versions.
    let field = &mut data[start..offset_of!(DeviceIdentityV1, timestamp)];
    field.fill(0);
    field[..signature.len()].copy_from_slice(signature);
    data[9] = algorithm as u8;
    true
}

/// Build the message a [`DeviceIdentityV2`] signature covers: bytes 0-147 of
/// the record followed by the usid, cpuid and mac fields of the board header
/// v3/v4 from the same EEPROM. Signer and verifier hash it with SHA-384; the
/// library does no cryptography.
///
/// Returns `None` when there is no complete header v3/v4, the record is not
/// a `DeviceIdentityV2` with signature_version `SECP384R1`, or the header has
/// no cpuid (the signature would be bound to no chip). The CRCs are not
/// checked: verify both before trusting what was read.
pub fn devid_signing_bytes(header: &[u8], record: &[u8]) -> Option<[u8; DEVID_SIGNING_SIZE]> {
    if !matches!(detect_version(header), Some(3 | 4))
        || header.len() < core::mem::size_of::<JeepromHeaderV4>()
    {
        return None;
    }
    if devid_detect(record) != Some(DEVID_RECORD_VERSION_2)
        || record[9] != SignatureAlgorithm::SECP384R1 as u8
    {
        return None;
    }
    if matches!(
        header[offset_of!(JeepromHeaderV4, cpuid)],
        EMPTYBYTE | ERASEDBYTE
    ) {
        return None;
    }
    let mut out = [0u8; DEVID_SIGNING_SIZE];
    out[..SIGNED_RECORD_SIZE].copy_from_slice(&record[..SIGNED_RECORD_SIZE]);
    out[SIGNED_RECORD_SIZE..].copy_from_slice(&header[SIGNED_HEADER_START..SIGNED_HEADER_END]);
    Some(out)
}

impl DeviceIdentityV1 {
    /// Interpret raw bytes as a version 1 record reference (zero-copy,
    /// align 1). Only the length is checked: call [`devid_detect`] first and
    /// use this type for `Some(1)`.
    pub fn from_bytes(data: &[u8]) -> Option<&Self> {
        if data.len() < DEVID_SIZE {
            return None;
        }
        Some(unsafe { &*(data.as_ptr() as *const Self) })
    }

    pub fn device_model_str(&self) -> &str {
        str_from_bytes(&self.device_model)
    }

    pub fn device_serial_str(&self) -> &str {
        str_from_bytes(&self.device_serial)
    }

    pub fn hw_revision_str(&self) -> &str {
        str_from_bytes(&self.hw_revision)
    }

    pub fn signature_algorithm(&self) -> Result<SignatureAlgorithm, u8> {
        signature_for_layout(self.signature_version, Self::SIGNATURES)
    }
}

impl DeviceIdentityV2 {
    /// Interpret raw bytes as a version 2 record reference (zero-copy,
    /// align 1). `None` unless [`devid_detect`] finds a version 2 record.
    pub fn from_bytes(data: &[u8]) -> Option<&Self> {
        if devid_detect(data) != Some(DEVID_RECORD_VERSION_2) {
            return None;
        }
        // SAFETY: devid_detect() checked the length; the packed struct has
        // alignment 1 and every bit pattern of its fields is valid.
        Some(unsafe { &*(data.as_ptr() as *const Self) })
    }

    pub fn device_model_str(&self) -> &str {
        str_from_bytes(&self.device_model)
    }

    pub fn device_serial_str(&self) -> &str {
        str_from_bytes(&self.device_serial)
    }

    pub fn hw_revision_str(&self) -> &str {
        str_from_bytes(&self.hw_revision)
    }

    pub fn signature_algorithm(&self) -> Result<SignatureAlgorithm, u8> {
        signature_for_layout(self.signature_version, Self::SIGNATURES)
    }
}

#[cfg(test)]
mod tests {
    extern crate alloc;

    use super::*;
    use alloc::vec;

    #[test]
    fn init_detect_verify_round_trip() {
        let mut buf = vec![0xFFu8; 256];
        assert!(devid_init(&mut buf));
        assert_eq!(devid_detect(&buf), Some(1));
        assert!(devid_verify_crc(&buf));
        assert_eq!(&buf[0..8], b"JHDEVID\0");
    }

    #[test]
    fn erased_buffers_are_no_record() {
        assert_eq!(devid_detect(&[0u8; 256]), None);
        assert_eq!(devid_detect(&[0xFFu8; 256]), None);
    }

    #[test]
    fn unknown_versions_rejected() {
        let mut buf = vec![0u8; 256];
        assert!(devid_init(&mut buf));
        for version in [0, 3, 255] {
            buf[8] = version;
            assert_eq!(devid_detect(&buf), None);
        }
        // Each record version has its own algorithms.
        for (version, allowed) in [(1, &[0u8, 1, 2][..]), (2, &[0, 3][..])] {
            for algorithm in 0..=255 {
                buf[8] = version;
                buf[9] = algorithm;
                let expected = allowed.contains(&algorithm).then_some(version);
                assert_eq!(devid_detect(&buf), expected);
            }
        }
    }

    #[test]
    fn init_version_leaves_the_rest_alone() {
        let mut buf = vec![0xA5u8; 257];
        assert!(devid_init_version(&mut buf, 2));
        assert_eq!(devid_detect(&buf), Some(2));
        assert!(devid_verify_crc(&buf));
        assert!(buf[9..252].iter().all(|b| *b == 0));
        assert_eq!(buf[256], 0xA5);
        let before = buf.clone();
        assert!(!devid_init_version(&mut buf, 0));
        assert!(!devid_init_version(&mut buf, 3));
        assert!(!devid_init_version(&mut buf[..255], 2));
        assert_eq!(buf, before);
    }

    #[test]
    fn set_signature_v2() {
        let sig: [u8; 96] = core::array::from_fn(|i| i as u8 + 1);
        let mut buf = vec![0u8; 256];
        assert!(devid_init_version(&mut buf, 2));
        buf[10] = 7; // key_id
        buf[244] = 9; // timestamp
        assert!(devid_set_signature(
            &mut buf,
            SignatureAlgorithm::SECP384R1,
            &sig
        ));
        assert_eq!((buf[9], buf[10], buf[147], buf[244]), (3, 7, 0, 9));
        assert_eq!(buf[148..244], sig);

        let before = buf.clone();
        for (algorithm, len) in [
            (SignatureAlgorithm::SECP256R1, 64),
            (SignatureAlgorithm::SECP256R1, 0),
            (SignatureAlgorithm::SECP384R1, 95),
            (SignatureAlgorithm::NONE, 96),
        ] {
            assert!(!devid_set_signature(&mut buf, algorithm, &sig[..len]));
        }
        assert_eq!(buf, before);

        assert!(devid_set_signature(
            &mut buf,
            SignatureAlgorithm::SECP384R1,
            &[]
        ));
        assert_eq!(buf[9], 3);
        assert!(buf[148..244].iter().all(|b| *b == 0));
    }

    #[test]
    fn set_signature_v1_keeps_its_field() {
        let sig = [0x11u8; 96];
        let mut buf = vec![0u8; 256];
        assert!(devid_init(&mut buf));
        let before = buf.clone();
        for len in [96, 64, 0] {
            assert!(!devid_set_signature(
                &mut buf,
                SignatureAlgorithm::SECP384R1,
                &sig[..len]
            ));
        }
        assert_eq!(buf, before);
        buf[180..244].fill(0xEE);
        assert!(devid_set_signature(
            &mut buf,
            SignatureAlgorithm::SECP192R1,
            &sig[..48]
        ));
        assert_eq!((buf[9], buf[179]), (1, 0));
        assert_eq!(buf[180..228], sig[..48]);
        assert!(buf[228..244].iter().all(|b| *b == 0));
    }

    const SIGNING_V3: &[u8] = include_bytes!("../../../test-vectors/vectors/devid_signing_v3.bin");
    const SIGNING_V4: &[u8] = include_bytes!("../../../test-vectors/vectors/devid_signing_v4.bin");

    #[test]
    fn signing_bytes_match_the_vectors() {
        // header, record and the message, back to back
        for (version, vector) in [(3, SIGNING_V3), (4, SIGNING_V4)] {
            let (header, rest) = vector.split_at(256);
            let (record, message) = rest.split_at(256);
            assert_eq!(detect_version(header), Some(version));
            assert!(crate::header::verify_crc(header));
            assert!(devid_verify_crc(record));
            assert_eq!(DeviceIdentityV2::from_bytes(record).unwrap().key_id, 1);
            assert_eq!(devid_signing_bytes(header, record).unwrap(), message);

            // Neither the signature nor the timestamp nor the CRC is covered.
            let mut unsigned = record.to_vec();
            unsigned[148..].fill(0);
            assert_eq!(devid_signing_bytes(header, &unsigned).unwrap(), message);
        }
    }

    #[test]
    fn signing_bytes_refusals() {
        let header = &SIGNING_V4[..256];
        let record = &SIGNING_V4[256..512];
        let changed = |bytes: &[u8], at: usize, value: u8| {
            let mut out = bytes.to_vec();
            out[at] = value;
            out
        };
        assert_eq!(devid_signing_bytes(&header[..255], record), None);
        assert_eq!(devid_signing_bytes(header, &record[..255]), None);
        assert_eq!(devid_signing_bytes(&[], &[]), None);
        // a header before v3, an unsigned v2 record, a v1 record
        assert_eq!(devid_signing_bytes(&changed(header, 8, 2), record), None);
        assert_eq!(devid_signing_bytes(header, &changed(record, 9, 0)), None);
        let v1 = changed(&changed(record, 9, 0), 8, 1);
        assert_eq!(devid_signing_bytes(header, &v1), None);
        // no cpuid
        assert_eq!(devid_signing_bytes(&changed(header, 140, 0), record), None);
        assert_eq!(
            devid_signing_bytes(&changed(header, 140, 0xFF), record),
            None
        );
        // An absent usid and mac are the caller's decision.
        let mut bare = header.to_vec();
        bare[108..140].fill(0);
        bare[172..178].fill(0xFF);
        let message = devid_signing_bytes(&bare, record).unwrap();
        assert_eq!(message[148..180], [0; 32]);
        assert_eq!(message[212..], [0xFF; 6]);
    }

    #[test]
    fn committed_v2_vectors() {
        let raw: &[u8] = include_bytes!("../../../test-vectors/vectors/devid_record_v2.bin");
        assert!(devid_verify_crc(raw));
        let rec = DeviceIdentityV2::from_bytes(raw).unwrap();
        assert_eq!(rec.signature_algorithm(), Ok(SignatureAlgorithm::NONE));
        assert_eq!(rec.key_id, 0);

        let raw: &[u8] =
            include_bytes!("../../../test-vectors/vectors/devid_record_v2_secp384r1.bin");
        assert!(devid_verify_crc(raw));
        let rec = DeviceIdentityV2::from_bytes(raw).unwrap();
        assert_eq!(rec.signature_algorithm(), Ok(SignatureAlgorithm::SECP384R1));
        assert_eq!(rec.key_id, 1);
        assert_eq!(rec.device_model_str(), "JetHub-D2");
        assert_eq!(rec.device_serial_str(), "DSN-2026-000440");
        assert_eq!(rec.hw_revision_str(), "1.2a");
        assert_eq!(rec.signature[..], raw[148..244]);
    }

    #[test]
    fn rejection_vectors() {
        let no_record: [&[u8]; 3] = [
            include_bytes!("../../../test-vectors/vectors/devid_reject_v1_secp384r1.bin"),
            include_bytes!("../../../test-vectors/vectors/devid_reject_v2_secp256r1.bin"),
            include_bytes!("../../../test-vectors/vectors/devid_reject_version3.bin"),
        ];
        for raw in no_record {
            assert_eq!(devid_detect(raw), None);
            assert!(DeviceIdentityV2::from_bytes(raw).is_none());
        }
        let raw: &[u8] = include_bytes!("../../../test-vectors/vectors/devid_reject_v2_crc.bin");
        assert_eq!(devid_detect(raw), Some(2));
        assert!(!devid_verify_crc(raw));
    }

    #[test]
    fn header_refuses_p384() {
        let sig = [0x11u8; 96];
        for version in [3, 4] {
            let mut header = vec![0u8; 256];
            assert!(crate::header::initialize_header(&mut header, version));
            let before = header.clone();
            assert!(!crate::header::header_set_signature(
                &mut header,
                SignatureAlgorithm::SECP384R1,
                &sig
            ));
            assert_eq!(header, before);
        }
        let mut header = vec![0u8; 256];
        header[9] = 3;
        assert_eq!(
            JeepromHeaderV3::from_bytes(&header)
                .unwrap()
                .signature_algorithm(),
            Err(3)
        );
        assert_eq!(
            JeepromHeaderV4::from_bytes(&header)
                .unwrap()
                .signature_algorithm(),
            Err(3)
        );
    }

    #[test]
    fn committed_vector_parses() {
        // Expectations mirror test-vectors/vectors/devid_record_v1.json
        let raw: &[u8] = include_bytes!("../../../test-vectors/vectors/devid_record_v1.bin");
        assert_eq!(devid_detect(raw), Some(1));
        assert!(devid_verify_crc(raw));
        let rec = DeviceIdentityV1::from_bytes(raw).unwrap();
        assert_eq!(rec.device_model_str(), "JetHub-D2");
        assert_eq!(rec.device_serial_str(), "DSN-2026-000042");
        assert_eq!(rec.hw_revision_str(), "1.2a");
    }

    #[test]
    fn crc_gates_content() {
        let mut buf = vec![0u8; 256];
        assert!(devid_init(&mut buf));
        buf[12] = b'X';
        assert!(!devid_verify_crc(&buf));
        assert!(devid_update_crc(&mut buf));
        assert!(devid_verify_crc(&buf));
        let rec = DeviceIdentityV1::from_bytes(&buf).unwrap();
        assert_eq!(rec.device_model_str(), "X");
    }
}
