// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
//! Header parsing, CRC verification, and field access utilities.

use crate::generated::*;

/// Detect header version from raw bytes. Returns `Some(1..=4)` or `None`.
pub fn detect_version(data: &[u8]) -> Option<u8> {
    if data.len() < core::mem::size_of::<JeepromHeaderVersion>() {
        return None;
    }
    if &data[0..8] != MAGIC {
        return None;
    }
    let ver = data[8];
    if (1..=4).contains(&ver) {
        Some(ver)
    } else {
        None
    }
}

/// Return the expected header size (in bytes) for a given version.
pub fn header_size(version: u8) -> Option<usize> {
    match version {
        1 => Some(core::mem::size_of::<JeepromHeaderV1>()),
        2 => Some(core::mem::size_of::<JeepromHeaderV2>()),
        3 => Some(core::mem::size_of::<JeepromHeaderV3>()),
        4 => Some(core::mem::size_of::<JeepromHeaderV4>()),
        _ => None,
    }
}

/// CRC32 coverage size for a given version (bytes before the crc32 field).
fn crc_coverage(version: u8) -> Option<usize> {
    match version {
        1 => Some(508), // 512 - 4
        2 => Some(252), // 256 - 4
        3 => Some(252), // 256 - 4
        4 => Some(252), // 256 - 4
        _ => None,
    }
}

/// Verify the CRC32 of a header buffer. Returns `true` if valid.
pub fn verify_crc(data: &[u8]) -> bool {
    let ver = match detect_version(data) {
        Some(v) => v,
        None => return false,
    };
    let hdr_size = match header_size(ver) {
        Some(s) => s,
        None => return false,
    };
    if data.len() < hdr_size {
        return false;
    }
    let coverage = match crc_coverage(ver) {
        Some(c) => c,
        None => return false,
    };

    let calc = crc32fast::hash(&data[..coverage]);
    let stored = u32::from_le_bytes([
        data[coverage],
        data[coverage + 1],
        data[coverage + 2],
        data[coverage + 3],
    ]);
    calc == stored
}

/// Initialize a header in a caller-provided buffer.
/// Zeros the buffer, sets magic + version byte, computes CRC.
/// Buffer must be at least `header_size(version)` bytes.
/// Returns `true` on success, `false` if version is unknown or buffer is too small.
pub fn initialize_header(buf: &mut [u8], version: u8) -> bool {
    let size = match header_size(version) {
        Some(s) => s,
        None => return false,
    };
    if buf.len() < size {
        return false;
    }
    for b in buf[..size].iter_mut() {
        *b = 0;
    }
    buf[0..8].copy_from_slice(MAGIC);
    buf[8] = version;
    update_crc(&mut buf[..size])
}

/// Distinguish a placeholder header from a provisioned one.
///
/// `Some(true)` when a header is detected and every identity byte
/// (offset 12 up to the CRC field) is zero — the empty header a
/// first-write claim leaves behind; `Some(false)` when detected and
/// populated; `None` when no valid header is detected. Emptiness is
/// independent of CRC validity — verify consistency separately.
pub fn header_is_empty(data: &[u8]) -> Option<bool> {
    let version = detect_version(data)?;
    let size = header_size(version)?;
    if data.len() < size {
        return None;
    }
    Some(data[12..size - 4].iter().all(|&b| b == 0))
}

/// Interpret a `signature_version` byte for a layout that may carry only
/// `allowed`. An algorithm the enum knows but the layout may not hold is as
/// much an error as an unknown one: its signature would not fit the field.
pub(crate) fn signature_for_layout(
    byte: u8,
    allowed: &[SignatureAlgorithm],
) -> Result<SignatureAlgorithm, u8> {
    let algorithm = SignatureAlgorithm::from_u8(byte)?;
    if allowed.contains(&algorithm) {
        Ok(algorithm)
    } else {
        Err(byte)
    }
}

/// Store an algorithm and its raw r‖s signature in a header v3/v4; the rest
/// of the signature field is zeroed. Returns `false` and leaves the buffer
/// untouched when there is no complete v3/v4 header, the layout may not
/// carry the algorithm, or the signature is not exactly its size. The CRC is
/// not refreshed: call [`update_crc`] when done.
pub fn header_set_signature(
    data: &mut [u8],
    algorithm: SignatureAlgorithm,
    signature: &[u8],
) -> bool {
    let allowed = match detect_version(data) {
        Some(3) => JeepromHeaderV3::SIGNATURES,
        Some(4) => JeepromHeaderV4::SIGNATURES,
        _ => return false,
    };
    // v3 and v4 share the tail layout.
    const OFFSET: usize = core::mem::offset_of!(JeepromHeaderV4, signature);
    if data.len() < core::mem::size_of::<JeepromHeaderV4>()
        || !allowed.contains(&algorithm)
        || signature.len() != algorithm.signature_size()
    {
        return false;
    }
    let field = &mut data[OFFSET..OFFSET + SIGNATURE_FIELD_SIZE];
    field.fill(0);
    field[..signature.len()].copy_from_slice(signature);
    data[core::mem::offset_of!(JeepromHeaderV4, signature_version)] = algorithm as u8;
    true
}

/// Update the CRC32 field in a mutable header buffer. Returns `true` on success.
pub fn update_crc(data: &mut [u8]) -> bool {
    let ver = match detect_version(data) {
        Some(v) => v,
        None => return false,
    };
    let hdr_size = match header_size(ver) {
        Some(s) => s,
        None => return false,
    };
    if data.len() < hdr_size {
        return false;
    }
    let coverage = match crc_coverage(ver) {
        Some(c) => c,
        None => return false,
    };

    let calc = crc32fast::hash(&data[..coverage]);
    let bytes = calc.to_le_bytes();
    data[coverage..coverage + 4].copy_from_slice(&bytes);
    true
}

/// Extract a null-terminated string from a byte slice.
pub(crate) fn str_from_bytes(bytes: &[u8]) -> &str {
    let end = bytes.iter().position(|&b| b == 0).unwrap_or(bytes.len());
    core::str::from_utf8(&bytes[..end]).unwrap_or("")
}

// --- Accessor traits / impls for common header fields ---

impl JeepromHeaderV1 {
    /// Interpret raw bytes as a V1 header reference (zero-copy).
    ///
    /// # Safety
    /// Caller must ensure `data` is at least 512 bytes and properly aligned
    /// for a packed struct (which has alignment 1, so any alignment works).
    pub fn from_bytes(data: &[u8]) -> Option<&Self> {
        if data.len() < core::mem::size_of::<Self>() {
            return None;
        }
        // Safety: repr(C, packed) has alignment 1, so any pointer is valid.
        Some(unsafe { &*(data.as_ptr() as *const Self) })
    }

    pub fn boardname_str(&self) -> &str {
        str_from_bytes(&self.boardname)
    }

    pub fn boardversion_str(&self) -> &str {
        str_from_bytes(&self.boardversion)
    }

    pub fn serial_str(&self) -> &str {
        str_from_bytes(&self.serial)
    }

    pub fn usid_str(&self) -> &str {
        str_from_bytes(&self.usid)
    }

    pub fn cpuid_str(&self) -> &str {
        str_from_bytes(&self.cpuid)
    }
}

impl JeepromHeaderV2 {
    pub fn from_bytes(data: &[u8]) -> Option<&Self> {
        if data.len() < core::mem::size_of::<Self>() {
            return None;
        }
        Some(unsafe { &*(data.as_ptr() as *const Self) })
    }

    pub fn boardname_str(&self) -> &str {
        str_from_bytes(&self.boardname)
    }

    pub fn boardversion_str(&self) -> &str {
        str_from_bytes(&self.boardversion)
    }

    pub fn serial_str(&self) -> &str {
        str_from_bytes(&self.serial)
    }

    pub fn usid_str(&self) -> &str {
        str_from_bytes(&self.usid)
    }

    pub fn cpuid_str(&self) -> &str {
        str_from_bytes(&self.cpuid)
    }
}

impl JeepromHeaderV3 {
    pub fn from_bytes(data: &[u8]) -> Option<&Self> {
        if data.len() < core::mem::size_of::<Self>() {
            return None;
        }
        Some(unsafe { &*(data.as_ptr() as *const Self) })
    }

    pub fn boardname_str(&self) -> &str {
        str_from_bytes(&self.boardname)
    }

    pub fn boardversion_str(&self) -> &str {
        str_from_bytes(&self.boardversion)
    }

    pub fn serial_str(&self) -> &str {
        str_from_bytes(&self.serial)
    }

    pub fn usid_str(&self) -> &str {
        str_from_bytes(&self.usid)
    }

    pub fn cpuid_str(&self) -> &str {
        str_from_bytes(&self.cpuid)
    }

    pub fn signature_algorithm(&self) -> Result<SignatureAlgorithm, u8> {
        signature_for_layout(self.signature_version, Self::SIGNATURES)
    }
}

impl JeepromHeaderV4 {
    pub fn from_bytes(data: &[u8]) -> Option<&Self> {
        if data.len() < core::mem::size_of::<Self>() {
            return None;
        }
        Some(unsafe { &*(data.as_ptr() as *const Self) })
    }

    pub fn boardname_str(&self) -> &str {
        str_from_bytes(&self.boardname)
    }

    pub fn boardversion_str(&self) -> &str {
        str_from_bytes(&self.boardversion)
    }

    /// This board's serial (the v4 name of the v3 `serial` slot).
    pub fn board_serial_str(&self) -> &str {
        str_from_bytes(&self.board_serial)
    }

    pub fn usid_str(&self) -> &str {
        str_from_bytes(&self.usid)
    }

    pub fn cpuid_str(&self) -> &str {
        str_from_bytes(&self.cpuid)
    }

    pub fn signature_algorithm(&self) -> Result<SignatureAlgorithm, u8> {
        signature_for_layout(self.signature_version, Self::SIGNATURES)
    }
}

impl JeefsFileHeaderV1 {
    pub fn from_bytes(data: &[u8]) -> Option<&Self> {
        if data.len() < core::mem::size_of::<Self>() {
            return None;
        }
        Some(unsafe { &*(data.as_ptr() as *const Self) })
    }

    pub fn name_str(&self) -> &str {
        str_from_bytes(&self.name)
    }
}

#[cfg(test)]
extern crate alloc;

#[cfg(test)]
mod tests {
    use super::*;
    use alloc::vec;
    use alloc::vec::Vec;

    #[test]
    fn le_accessors_decode_wire_bytes() {
        // Wire bytes are little-endian by spec; the accessors must decode
        // them identically on any host (from_le is a no-op on LE hosts,
        // a swap on BE hosts — this locks the accessor path itself).
        let mut raw = [0u8; 28];
        raw[16] = 0x34; // data_size = 0x1234 LE
        raw[17] = 0x12;
        raw[18] = 0x78; // crc32 = 0x12345678 LE
        raw[19] = 0x56;
        raw[20] = 0x34;
        raw[21] = 0x12;
        raw[22] = 0xCD; // next_file_address = 0xABCD LE
        raw[23] = 0xAB;
        raw[24] = 0xEF; // header_crc32 = 0x0BADBEEF LE
        raw[25] = 0xBE;
        raw[26] = 0xAD;
        raw[27] = 0x0B;
        let fh = JeefsFileHeaderV1::from_bytes(&raw).expect("28 bytes fit the header");
        assert_eq!(fh.data_size(), 0x1234);
        assert_eq!(fh.crc32(), 0x12345678);
        assert_eq!(fh.next_file_address(), 0xABCD);
        assert_eq!(fh.header_crc32(), 0x0BADBEEF);
    }

    #[test]
    fn v4_init_detect_verify_round_trip() {
        let mut buf = vec![0u8; 256];
        assert!(initialize_header(&mut buf, 4));
        assert_eq!(detect_version(&buf), Some(4));
        assert_eq!(header_size(4), Some(256));
        assert!(verify_crc(&buf));
    }

    fn make_v3_header() -> Vec<u8> {
        let mut buf = vec![0u8; 256];
        // Magic
        buf[0..8].copy_from_slice(MAGIC);
        // Version = 3
        buf[8] = 3;
        // signature_version = 0
        buf[9] = 0;
        // boardname at offset 12
        let name = b"TestBoard";
        buf[12..12 + name.len()].copy_from_slice(name);
        // boardversion at offset 44
        let ver = b"1.0";
        buf[44..44 + ver.len()].copy_from_slice(ver);
        // serial at offset 76
        let serial = b"SN-001";
        buf[76..76 + serial.len()].copy_from_slice(serial);
        // MAC at offset 172
        buf[172..178].copy_from_slice(&[0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF]);
        // Calculate and set CRC
        let crc = crc32fast::hash(&buf[..252]);
        buf[252..256].copy_from_slice(&crc.to_le_bytes());
        buf
    }

    #[test]
    fn test_detect_version() {
        let buf = make_v3_header();
        assert_eq!(detect_version(&buf), Some(3));
    }

    #[test]
    fn test_detect_version_too_short() {
        assert_eq!(detect_version(&[0; 4]), None);
    }

    #[test]
    fn test_detect_version_bad_magic() {
        let mut buf = make_v3_header();
        buf[0] = b'X';
        assert_eq!(detect_version(&buf), None);
    }

    #[test]
    fn test_header_size() {
        assert_eq!(header_size(1), Some(512));
        assert_eq!(header_size(2), Some(256));
        assert_eq!(header_size(3), Some(256));
        assert_eq!(header_size(4), Some(256));
        assert_eq!(header_size(5), None);
    }

    #[test]
    fn test_verify_crc() {
        let buf = make_v3_header();
        assert!(verify_crc(&buf));
    }

    #[test]
    fn test_verify_crc_corrupted() {
        let mut buf = make_v3_header();
        buf[20] ^= 0xFF; // corrupt a byte
        assert!(!verify_crc(&buf));
    }

    #[test]
    fn test_update_crc() {
        let mut buf = make_v3_header();
        buf[20] = 0x42; // modify data
        assert!(!verify_crc(&buf));
        assert!(update_crc(&mut buf));
        assert!(verify_crc(&buf));
    }

    #[test]
    fn test_v3_field_access() {
        let buf = make_v3_header();
        let hdr = JeepromHeaderV3::from_bytes(&buf).unwrap();
        assert_eq!(hdr.boardname_str(), "TestBoard");
        assert_eq!(hdr.boardversion_str(), "1.0");
        assert_eq!(hdr.serial_str(), "SN-001");
        assert_eq!(hdr.mac, [0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF]);
        assert_eq!(hdr.signature_algorithm(), Ok(SignatureAlgorithm::NONE));
    }

    #[test]
    fn test_struct_sizes() {
        assert_eq!(core::mem::size_of::<JeepromHeaderVersion>(), 12);
        assert_eq!(core::mem::size_of::<JeepromHeaderV1>(), 512);
        assert_eq!(core::mem::size_of::<JeepromHeaderV2>(), 256);
        assert_eq!(core::mem::size_of::<JeepromHeaderV3>(), 256);
        assert_eq!(core::mem::size_of::<JeefsFileHeaderV1>(), 28);
    }

    #[test]
    fn test_initialize_header() {
        for ver in [1u8, 2, 3, 4] {
            let size = header_size(ver).unwrap();
            let mut buf = vec![0xFFu8; size];
            assert!(initialize_header(&mut buf, ver));
            assert_eq!(detect_version(&buf), Some(ver));
            assert!(verify_crc(&buf));
        }
        let mut buf = [0u8; 512];
        assert!(!initialize_header(&mut buf, 0));
        assert!(!initialize_header(&mut buf, 5));
        // Buffer too small
        let mut small = [0u8; 100];
        assert!(!initialize_header(&mut small, 3));
    }

    #[test]
    fn test_enum_from_u8() {
        assert_eq!(SignatureAlgorithm::from_u8(0), Ok(SignatureAlgorithm::NONE));
        assert_eq!(
            SignatureAlgorithm::from_u8(2),
            Ok(SignatureAlgorithm::SECP256R1)
        );
        assert_eq!(SignatureAlgorithm::from_u8(99), Err(99));
    }

    #[test]
    fn test_signature_size() {
        assert_eq!(SignatureAlgorithm::NONE.signature_size(), 0);
        assert_eq!(SignatureAlgorithm::SECP192R1.signature_size(), 48);
        assert_eq!(SignatureAlgorithm::SECP256R1.signature_size(), 64);
    }
    #[test]
    fn test_header_is_empty() {
        let mut buf = [0u8; 256];
        assert_eq!(header_is_empty(&buf), None); // no magic
        buf[0..8].copy_from_slice(b"JETHOME\0");
        buf[8] = 4;
        assert_eq!(header_is_empty(&buf), Some(true));
        buf[10] = 1; // fs_version is prologue, not identity
        assert_eq!(header_is_empty(&buf), Some(true));
        buf[12] = b'x'; // boardname byte
        assert_eq!(header_is_empty(&buf), Some(false));
    }
}
