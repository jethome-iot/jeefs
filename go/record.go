// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
package jeefs

import "bytes"

func recordLayout(version byte) (wireLayout, bool) {
	switch version {
	case 1:
		return layoutDeviceIdentityV1, true
	case 2:
		return layoutDeviceIdentityV2, true
	}
	return wireLayout{}, false
}

// DetectRecordVersion returns the version of a complete device identity record:
// 1 for DeviceIdentityV1, 2 for DeviceIdentityV2, zero for no recognized record.
// A signature algorithm the record version may not carry is no record. Reserved
// bits and CRC do not participate in detection.
func DetectRecordVersion(b []byte) byte {
	if len(b) < layoutDeviceIdentityV1.size || string(b[:8]) != WireDEVID_MAGIC+"\x00" {
		return 0
	}
	l, ok := recordLayout(b[8])
	if !ok {
		return 0
	}
	if _, ok := l.signatureSize(SignatureAlgorithm(b[9])); !ok {
		return 0
	}
	return b[8]
}

// DetectRecord reports whether b holds a device identity record of a known version.
func DetectRecord(b []byte) bool { return DetectRecordVersion(b) != 0 }

// InitRecord zeroes and seals one DeviceIdentityV1, preserving trailing bytes.
func InitRecord(b []byte) error { return InitRecordVersion(b, 1) }

// InitRecordVersion zeroes and seals one record of the given version, preserving
// trailing bytes.
func InitRecordVersion(b []byte, version byte) error {
	l, ok := recordLayout(version)
	if !ok {
		return ErrRecord
	}
	if len(b) < l.size {
		return ErrShortBuffer
	}
	clear(b[:l.size])
	copy(b, WireDEVID_MAGIC)
	b[8] = version
	seal(b, l)
	return nil
}

// Record aliases a caller-owned device identity record; mutations invalidate CRC.
// Use Bytes to serialize with all reserved fields cleared and CRC refreshed.
type Record struct{ view }

// NewRecord checks size and both versions. VerifyCRC remains an explicit step.
func NewRecord(b []byte) (Record, error) {
	if len(b) < layoutDeviceIdentityV1.size {
		return Record{}, ErrShortBuffer
	}
	version := DetectRecordVersion(b)
	if version == 0 {
		return Record{}, ErrRecord
	}
	l, _ := recordLayout(version)
	return Record{view{b: b[:l.size], version: version, record: true}}, nil
}

// Version returns the record version, 1 or 2.
func (r Record) Version() (byte, error) {
	if _, e := r.layout(); e != nil {
		return 0, e
	}
	return r.version, nil
}

// KeyID returns the signing key number of a DeviceIdentityV2, zero when it is not
// stated. The package gives the numbers no meaning. A v1 record has no such field.
func (r Record) KeyID() (byte, error) {
	f, e := r.field("key_id")
	if e != nil {
		return 0, e
	}
	return f[0], nil
}

// SetKeyID stores the signing key number of a DeviceIdentityV2 verbatim.
func (r Record) SetKeyID(id byte) error {
	f, e := r.field("key_id")
	if e != nil {
		return e
	}
	f[0] = id
	return nil
}

// SetSignatureAlgorithm stores the algorithm and zeroes the signature: a record
// states its algorithm before RecordSigningBytes builds the message to sign.
func (r Record) SetSignatureAlgorithm(a SignatureAlgorithm) error {
	l, e := r.layout()
	if e != nil {
		return e
	}
	n, ok := l.signatureSize(a)
	if !ok {
		return ErrValue
	}
	return r.SetSignature(a, make([]byte, n))
}

// RecordSigningBytes builds the message a DeviceIdentityV2 signature covers: bytes
// 0-147 of the record followed by the usid, cpuid and mac fields of the board
// header v3/v4 from the same EEPROM. Signer and verifier hash it with SHA-384; the
// package does no cryptography.
//
// It fails without a complete header v3/v4 or a DeviceIdentityV2 whose algorithm is
// SignatureSECP384R1, and when the header has no cpuid: the signature would be bound
// to no chip. CRCs are not checked; verify both before trusting what was read.
func RecordSigningBytes(header, record []byte) ([]byte, error) {
	hl, e := headerBytes(header)
	if e != nil {
		return nil, e
	}
	if header[8] != 3 && header[8] != 4 {
		return nil, ErrHeader
	}
	if len(record) < layoutDeviceIdentityV2.size {
		return nil, ErrShortBuffer
	}
	if DetectRecordVersion(record) != 2 {
		return nil, ErrRecord
	}
	if SignatureAlgorithm(record[9]) != SignatureSECP384R1 {
		return nil, ErrValue
	}
	if c := header[hl.fields["cpuid"].offset]; c == WireEMPTYBYTE || c == WireERASEDBYTE {
		return nil, ErrValue
	}
	// usid, cpuid and mac are adjacent in v3 and v4.
	mac := hl.fields["mac"]
	return bytes.Join([][]byte{
		record[:layoutDeviceIdentityV2.fields["signature"].offset],
		header[hl.fields["usid"].offset : mac.offset+mac.size],
	}, nil), nil
}
