// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
package jeefs

import (
	"bytes"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/sha512"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"os"
	"testing"
)

const vectorsDir = "../test-vectors/vectors/"

func readVector(t *testing.T, name string) []byte {
	t.Helper()
	b, e := os.ReadFile(vectorsDir + name + ".bin")
	if e != nil {
		t.Fatal(e)
	}
	return b
}

// with returns a copy of b with one byte replaced.
func with(b []byte, at int, value byte) []byte {
	out := bytes.Clone(b)
	out[at] = value
	return out
}

func TestRecordVersions(t *testing.T) {
	allowed := map[byte][]byte{1: {0, 1, 2}, 2: {0, 3}}
	b := make([]byte, 256)
	if e := InitRecord(b); e != nil {
		t.Fatal(e)
	}
	for version := 0; version < 256; version++ {
		for algorithm := 0; algorithm < 256; algorithm++ {
			b[8], b[9] = byte(version), byte(algorithm)
			want := byte(0)
			if bytes.IndexByte(allowed[byte(version)], byte(algorithm)) >= 0 {
				want = byte(version)
			}
			if got := DetectRecordVersion(b); got != want || DetectRecord(b) != (want != 0) {
				t.Fatal(version, algorithm, got)
			}
		}
	}
	for _, version := range []byte{0, 3, 255} {
		if InitRecordVersion(b, version) != ErrRecord {
			t.Fatal(version)
		}
	}
	if InitRecordVersion(b[:255], 2) != ErrShortBuffer {
		t.Fatal("short buffer")
	}
}

func TestRecordV2Fields(t *testing.T) {
	b := make([]byte, 257)
	b[256] = 0xa5
	if e := InitRecordVersion(b, 2); e != nil {
		t.Fatal(e)
	}
	r, e := NewRecord(b)
	if e != nil || !r.VerifyCRC() {
		t.Fatal(e)
	}
	if v, e := r.Version(); e != nil || v != 2 {
		t.Fatal(v, e)
	}
	if e := r.SetKeyID(7); e != nil {
		t.Fatal(e)
	}
	if e := r.SetTimestamp(9); e != nil {
		t.Fatal(e)
	}
	sig := bytes.Repeat([]byte{0x11}, 96)
	if e := r.SetSignature(SignatureSECP384R1, sig); e != nil {
		t.Fatal(e)
	}
	if id, e := r.KeyID(); e != nil || id != 7 {
		t.Fatal(id, e)
	}
	if b[9] != 3 || b[10] != 7 || b[147] != 0 || b[244] != 9 || b[256] != 0xa5 || !bytes.Equal(b[148:244], sig) {
		t.Fatal("layout")
	}
	before := bytes.Clone(b)
	if r.SetSignature(SignatureSECP256R1, sig[:64]) == nil || r.SetSignature(SignatureSECP384R1, sig[:95]) == nil ||
		r.SetSignatureAlgorithm(SignatureSECP192R1) == nil {
		t.Fatal("accepted a wrong signature")
	}
	if !bytes.Equal(b, before) {
		t.Fatal("a refused signature changed the record")
	}
	out, e := r.Bytes()
	if e != nil || !bytes.Equal(out[:252], b[:252]) {
		t.Fatal("serialization", e)
	}
	if e := r.SetSignatureAlgorithm(SignatureSECP384R1); e != nil {
		t.Fatal(e)
	}
	if b[9] != 3 || !bytes.Equal(b[148:244], make([]byte, 96)) {
		t.Fatal("the signature is not zeroed")
	}
	// The view follows the version it was made for.
	if e := InitRecord(b); e != nil {
		t.Fatal(e)
	}
	if _, e := r.Version(); e == nil {
		t.Fatal("stale view")
	}
}

func TestP384OutsideV2(t *testing.T) {
	sig := make([]byte, 96)
	b := make([]byte, 256)
	if e := InitRecord(b); e != nil {
		t.Fatal(e)
	}
	r, _ := NewRecord(b)
	before := bytes.Clone(b)
	if r.SetSignature(SignatureSECP384R1, sig) == nil || r.SetSignatureAlgorithm(SignatureSECP384R1) == nil || !bytes.Equal(b, before) {
		t.Fatal("v1 record took P-384")
	}
	if _, e := r.KeyID(); e != ErrField {
		t.Fatal(e)
	}
	if r.SetKeyID(1) != ErrField {
		t.Fatal("v1 record took a key_id")
	}
	for _, version := range []byte{3, 4} {
		if e := InitHeader(b, version); e != nil {
			t.Fatal(e)
		}
		h, _ := NewHeader(b)
		if h.SetSignature(SignatureSECP384R1, sig) == nil {
			t.Fatal("header took P-384")
		}
		b[9] = byte(SignatureSECP384R1)
		if _, e := h.Signature(); e != ErrValue {
			t.Fatal(e)
		}
		// An uninterpreted algorithm byte is no reason to lose the header.
		if out, e := h.Bytes(); e != nil || out[9] != 3 {
			t.Fatal(e)
		}
	}
}

func TestRecordSigningBytesVectors(t *testing.T) {
	for _, name := range []string{"devid_signing_v3", "devid_signing_v4"} {
		b := readVector(t, name)
		header, record, message := b[:256], b[256:512], b[512:]
		if len(message) != WireDEVID_SIGNING_SIZE || !VerifyCRC(header) {
			t.Fatal("vector")
		}
		got, e := RecordSigningBytes(header, record)
		if e != nil || !bytes.Equal(got, message) {
			t.Fatal(name, e)
		}
		r, e := NewRecord(record)
		if e != nil || !r.VerifyCRC() {
			t.Fatal(e)
		}
		sig, e := r.Signature()
		if e != nil || len(sig) != 96 {
			t.Fatal(e)
		}

		raw, e := os.ReadFile(vectorsDir + name + ".json")
		if e != nil {
			t.Fatal(e)
		}
		var meta struct {
			PublicKey string `json:"public_key_hex"`
		}
		if e := json.Unmarshal(raw, &meta); e != nil {
			t.Fatal(e)
		}
		point, e := hex.DecodeString(meta.PublicKey)
		if e != nil || len(point) != 97 || point[0] != 4 {
			t.Fatal("public key", e)
		}
		integer := func(b []byte) *big.Int { return new(big.Int).SetBytes(b) }
		key := ecdsa.PublicKey{Curve: elliptic.P384(), X: integer(point[1:49]), Y: integer(point[49:])}
		verify := func(message []byte) bool {
			digest := sha512.Sum384(message)
			return ecdsa.Verify(&key, digest[:], integer(sig[:48]), integer(sig[48:]))
		}
		if !verify(got) {
			t.Fatal(name, "signature")
		}
		// The same record next to the header of another chip.
		other, e := RecordSigningBytes(with(header, 140, header[140]^1), record)
		if e != nil || verify(other) {
			t.Fatal(name, "the signature holds for another cpuid", e)
		}
	}
}

func TestRecordSigningBytesRefusals(t *testing.T) {
	b := readVector(t, "devid_signing_v4")
	header, record := b[:256], b[256:512]
	v1 := make([]byte, 256)
	_ = InitRecord(v1)
	for name, c := range map[string][2][]byte{
		"empty":           {nil, nil},
		"short header":    {header[:255], record},
		"short record":    {header, record[:255]},
		"header v2":       {with(header, 8, 2), record},
		"no header":       {with(header, 0, 0), record},
		"v1 record":       {header, v1},
		"unsigned record": {header, with(record, 9, 0)},
		"cpuid 0x00":      {with(header, 140, 0), record},
		"cpuid 0xff":      {with(header, 140, 255), record},
	} {
		if out, e := RecordSigningBytes(c[0], c[1]); e == nil || out != nil {
			t.Fatal(name)
		}
	}
	// An absent usid and mac are the caller's decision.
	bare := bytes.Clone(header)
	clear(bare[108:140])
	clear(bare[172:178])
	if out, e := RecordSigningBytes(bare, record); e != nil || !bytes.Equal(out[148:180], make([]byte, 32)) {
		t.Fatal(e)
	}
}

func TestRecordRejectionVectors(t *testing.T) {
	for _, name := range []string{"devid_reject_v1_secp384r1", "devid_reject_v2_secp256r1", "devid_reject_version3"} {
		b := readVector(t, name)
		if _, e := NewRecord(b); e != ErrRecord || DetectRecord(b) {
			t.Fatal(name, e)
		}
	}
	r, e := NewRecord(readVector(t, "devid_reject_v2_crc"))
	if e != nil || r.VerifyCRC() {
		t.Fatal("bad CRC", e)
	}
}
