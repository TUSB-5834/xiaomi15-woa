// SPDX-License-Identifier: GPL-3.0-or-later
//! Pure-Rust Windows Authenticode signer & ASN.1 DER .cat CTL catalog generator.
//! Uses system OpenSSL 3.x (for local test cert management) + osslsigncode
//! (for PE & catalog PKCS#7 signing/verification). Zero Python or external crates!

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::util::{
    hex_encode, json_escape, pe_authenticode_digests, resolve_env, run_capture, sha1_bytes,
    sha256_bytes, sha256_file,
};

pub struct SubPackageSpec {
    pub subdir: &'static str,
    pub inf: &'static str,
    pub cat: &'static str,
    pub pes: &'static [&'static str],
    pub extra_dir: Option<&'static str>,
}

pub struct SignSpec {
    pub name: &'static str,
    pub subpackages: &'static [SubPackageSpec],
    pub top_pes: &'static [&'static str],
    pub copy_to_top: &'static [&'static str],
}

pub const SIGN_SPECS: &[SignSpec] = &[
    SignSpec { name: "winufs", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_winufs.inf", cat: "dada_winufs.cat", pes: &["dada_winufs.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "winvdisks", subpackages: &[
        SubPackageSpec { subdir: "wvdufs", inf: "wvdufs.inf", cat: "wvdufs.cat", pes: &["wvdufs.sys"], extra_dir: None },
        SubPackageSpec { subdir: "wvdhide", inf: "wvdhide.inf", cat: "wvdhide.cat", pes: &["wvdhide.sys"], extra_dir: None },
        SubPackageSpec { subdir: "winvdisks", inf: "winvdisks.inf", cat: "winvdisks.cat", pes: &["winvdisks.sys"], extra_dir: None },
    ], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "audio", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_audio.inf", cat: "dada_audio.cat", pes: &["dada_audio.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "battery", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_battery.inf", cat: "dada_battery.cat", pes: &["dada_battery.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "bluetooth", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_bluetooth.inf", cat: "dada_bluetooth.cat", pes: &["dada_bluetooth.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "cpupwr", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_cpupwr.inf", cat: "dada_cpupwr.cat", pes: &["dada_cpupwr.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "fp", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_fp.inf", cat: "dada_fp.cat", pes: &["dada_fp.sys", "dada_fp_cli.exe", "dada_fp_overlay.exe", "dada_fp_sensor.dll", "dada_fp_engine.dll", "dada_fp_storage.dll"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "haptics", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_haptics.inf", cat: "dada_haptics.cat", pes: &["dada_haptics.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "ir", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_ir.inf", cat: "dada_ir.cat", pes: &["dada_ir.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec {
        name: "isp",
        subpackages: &[
            SubPackageSpec { subdir: "package", inf: "dada_isp.inf", cat: "dada_isp.cat", pes: &["dada_isp.sys", "dada_isp_collector.exe"], extra_dir: None },
            SubPackageSpec { subdir: "package", inf: "dada_cam_avstream.inf", cat: "dada_cam_avstream.cat", pes: &["dada_cam_avstream.sys"], extra_dir: None },
        ],
        top_pes: &[],
        copy_to_top: &["dada_isp_collector.exe"],
    },
    SignSpec { name: "keys", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_keys.inf", cat: "dada_keys.cat", pes: &["dada_keys.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "modem", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_modem.inf", cat: "dada_modem.cat", pes: &["dada_modem.sys", "dada_modem_service.exe"], extra_dir: None }], top_pes: &["dada_modem_collector.exe"], copy_to_top: &[] },
    SignSpec {
        name: "nfc",
        subpackages: &[
            SubPackageSpec { subdir: "package-hw", inf: "dada_nfc_hw.inf", cat: "dada_nfc_hw.cat", pes: &["dada_nfc_hw.sys"], extra_dir: None },
            SubPackageSpec { subdir: "package", inf: "dada_nfc.inf", cat: "dada_nfc.cat", pes: &["dada_nfc.dll"], extra_dir: None },
        ],
        top_pes: &[],
        copy_to_top: &[],
    },
    SignSpec { name: "power", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_power.inf", cat: "dada_power.cat", pes: &["dada_power.sys"], extra_dir: None }], top_pes: &["dada_power_cli.exe"], copy_to_top: &[] },
    SignSpec { name: "sensors", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_sensors.inf", cat: "dada_sensors.cat", pes: &["dada_sensors.sys", "dada_sensors_service.exe"], extra_dir: None }], top_pes: &["dada_sensors_collector.exe"], copy_to_top: &[] },
    SignSpec { name: "smmu", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_smmu.inf", cat: "dada_smmu.cat", pes: &["dada_smmu.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "touch", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_touch.inf", cat: "dada_touch.cat", pes: &["dada_touch.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "wlan", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_wlan.inf", cat: "dada_wlan.cat", pes: &["dada_wlan.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "wwan", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_wwan.inf", cat: "dada_wwan.cat", pes: &["dada_wwan.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "dada_cdsp", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_cdsp.inf", cat: "dada_cdsp.cat", pes: &["dada_cdsp.sys"], extra_dir: Some("CDSP") }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "dada_npu_mcdm", subpackages: &[SubPackageSpec { subdir: "package", inf: "dada_npu_mcdm.inf", cat: "dada_npu_mcdm.cat", pes: &["dada_npu_mcdm.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
    SignSpec { name: "qcdxkm8750", subpackages: &[SubPackageSpec { subdir: "driver", inf: "qcdxkm8750.inf", cat: "qcdxkm8750.cat", pes: &["qcdxkm8750.sys"], extra_dir: None }], top_pes: &[], copy_to_top: &[] },
];

// ---- Minimal ASN.1 DER primitives ----
fn der(tag: u8, data: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + 6);
    out.push(tag);
    let len = data.len();
    if len < 128 {
        out.push(len as u8);
    } else {
        let mut buf = [0u8; 8];
        let mut n = 0usize;
        let mut v = len;
        while v > 0 {
            buf[n] = (v & 0xff) as u8;
            v >>= 8;
            n += 1;
        }
        out.push(0x80 | (n as u8));
        for i in (0..n).rev() {
            out.push(buf[i]);
        }
    }
    out.extend_from_slice(data);
    out
}

fn der_oid(arcs: &[u32]) -> Vec<u8> {
    let mut body = Vec::new();
    body.push((arcs[0] * 40 + arcs[1]) as u8);
    for &arc in &arcs[2..] {
        let mut tmp = [0u8; 8];
        let mut n = 0usize;
        let mut v = arc;
        tmp[n] = (v & 0x7f) as u8;
        n += 1;
        v >>= 7;
        while v > 0 {
            tmp[n] = ((v & 0x7f) as u8) | 0x80;
            n += 1;
            v >>= 7;
        }
        for i in (0..n).rev() {
            body.push(tmp[i]);
        }
    }
    der(0x06, &body)
}

fn der_int_u32(v: u32) -> Vec<u8> {
    let b = v.to_be_bytes();
    let mut i = 0;
    while i < 3 && b[i] == 0 {
        i += 1;
    }
    let mut body = Vec::new();
    if b[i] & 0x80 != 0 {
        body.push(0);
    }
    body.extend_from_slice(&b[i..]);
    der(0x02, &body)
}

fn der_octet(data: &[u8]) -> Vec<u8> {
    der(0x04, data)
}

fn der_bmp_string(s: &str) -> Vec<u8> {
    let mut body = Vec::with_capacity(s.len() * 2);
    for u in s.encode_utf16() {
        body.extend_from_slice(&u.to_be_bytes());
    }
    der(0x1e, &body)
}

fn der_utf16le_z(s: &str) -> Vec<u8> {
    let mut body = Vec::with_capacity((s.len() + 1) * 2);
    for u in s.encode_utf16() {
        body.extend_from_slice(&u.to_le_bytes());
    }
    body.extend_from_slice(&[0, 0]);
    der_octet(&body)
}

fn der_utctime_now() -> Vec<u8> {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs() as i64;
    // Civil date from Unix timestamp (Howard Hinnant algorithm)
    let z = secs.div_euclid(86400) + 719468;
    let era = z.div_euclid(146097);
    let doe = (z - era * 146097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    let rem = secs.rem_euclid(86400);
    let hh = rem / 3600;
    let mm = (rem % 3600) / 60;
    let ss = rem % 60;
    let stamp = format!("{:02}{:02}{:02}{:02}{:02}{:02}Z", y % 100, m, d, hh, mm, ss);
    der(0x17, stamp.as_bytes())
}

fn concat(parts: &[&[u8]]) -> Vec<u8> {
    let total: usize = parts.iter().map(|p| p.len()).sum();
    let mut out = Vec::with_capacity(total);
    for p in parts {
        out.extend_from_slice(p);
    }
    out
}

pub fn ensure_signing_materials(root: &Path, env_root: Option<&Path>) -> Result<(PathBuf, PathBuf, PathBuf, PathBuf), String> {
    let dir = resolve_env(root, env_root, "diag-signing");
    fs::create_dir_all(&dir).map_err(|e| format!("mkdir {}: {e}", dir.display()))?;
    let pfx = dir.join("dada-test.pfx");
    let cer = dir.join("dada-test.cer");
    let priv_pem = dir.join("dada-test-key.pem");
    let pub_pem = dir.join("dada-test.pem");

    if !pfx.is_file() || !cer.is_file() {
        // Generate local 3072-bit RSA code-signing test cert via OpenSSL 3.x
        let cfg = dir.join("openssl-codesign.cnf");
        fs::write(
            &cfg,
            "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n\
             [dn]\nCN=Dada WoA local diagnostic test\n\
             [ext]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n\
             extendedKeyUsage=codeSigning\nsubjectKeyIdentifier=hash\n",
        )
        .map_err(|e| e.to_string())?;
        run_capture(
            "openssl",
            &[
                "req".into(), "-x509".into(), "-newkey".into(), "rsa:3072".into(),
                "-nodes".into(), "-sha256".into(), "-days".into(), "730".into(),
                "-config".into(), cfg.to_string_lossy().into(),
                "-keyout".into(), priv_pem.to_string_lossy().into(),
                "-out".into(), pub_pem.to_string_lossy().into(),
            ],
            &[],
        )?;
        run_capture(
            "openssl",
            &[
                "x509".into(), "-in".into(), pub_pem.to_string_lossy().into(),
                "-outform".into(), "DER".into(), "-out".into(), cer.to_string_lossy().into(),
            ],
            &[],
        )?;
        run_capture(
            "openssl",
            &[
                "pkcs12".into(), "-export".into(), "-passout".into(), "pass:".into(),
                "-inkey".into(), priv_pem.to_string_lossy().into(),
                "-in".into(), pub_pem.to_string_lossy().into(),
                "-out".into(), pfx.to_string_lossy().into(),
            ],
            &[],
        )?;
    } else if !priv_pem.is_file() || !pub_pem.is_file() {
        // Extract PEM key & cert from existing PFX using OpenSSL (try empty pass, then legacy)
        let r1 = run_capture(
            "openssl",
            &[
                "pkcs12".into(), "-in".into(), pfx.to_string_lossy().into(),
                "-nocerts".into(), "-nodes".into(), "-passin".into(), "pass:".into(),
                "-out".into(), priv_pem.to_string_lossy().into(),
            ],
            &[],
        );
        if r1.is_err() {
            run_capture(
                "openssl",
                &[
                    "pkcs12".into(), "-legacy".into(), "-in".into(), pfx.to_string_lossy().into(),
                    "-nocerts".into(), "-nodes".into(), "-passin".into(), "pass:".into(),
                    "-out".into(), priv_pem.to_string_lossy().into(),
                ],
                &[],
            )?;
        }
        run_capture(
            "openssl",
            &[
                "x509".into(), "-inform".into(), "DER".into(), "-in".into(), cer.to_string_lossy().into(),
                "-out".into(), pub_pem.to_string_lossy().into(),
            ],
            &[],
        )?;
    }

    let ossl = resolve_env(root, env_root, "native-signing/usr/bin/osslsigncode");
    let ossl_bin = if ossl.is_file() { ossl } else { PathBuf::from("osslsigncode") };
    Ok((ossl_bin, cer, pub_pem, priv_pem))
}

pub fn build_and_sign_catalog(
    cat_out: &Path,
    inf_path: &Path,
    pe_paths: &[PathBuf],
    pe_digests: &BTreeMap<String, ([u8; 20], [u8; 32])>,
    extra_flat: &[(String, PathBuf)],
    temp_dir: &Path,
    ossl: &Path,
    pub_pem: &Path,
    priv_pem: &Path,
) -> Result<(), String> {
    let oid_attr_nv = der_oid(&[1, 3, 6, 1, 4, 1, 311, 12, 2, 1]);
    let oid_attr_memberinfo = der_oid(&[1, 3, 6, 1, 4, 1, 311, 12, 2, 3]);
    let oid_attr_spc = der_oid(&[1, 3, 6, 1, 4, 1, 311, 2, 1, 4]);
    let oid_sha1 = der_oid(&[1, 3, 14, 3, 2, 26]);
    let oid_sha256 = der_oid(&[2, 16, 840, 1, 101, 3, 4, 2, 1]);
    let der_null = der(0x05, &[]);

    let flat_data = der(0x30, &concat(&[&der_oid(&[1, 3, 6, 1, 4, 1, 311, 2, 1, 25]), &[0xa2, 0x02, 0x80, 0x00]]));
    let pe_data = der(
        0x30,
        &concat(&[
            &der_oid(&[1, 3, 6, 1, 4, 1, 311, 2, 1, 15]),
            &der(0x30, &[0x03, 0x02, 0x00, 0x00, 0xa0, 0x04, 0xa2, 0x02, 0x80, 0x00]),
        ]),
    );

    let make_attr = |oid: &[u8], val: &[u8]| der(0x30, &concat(&[oid, &der(0x31, val)]));
    let make_nv = |k: &str, v: &str| {
        let seq = der(0x30, &concat(&[&der_bmp_string(k), &der_int_u32(0x10010001), &der_utf16le_z(v)]));
        make_attr(&oid_attr_nv, &seq)
    };
    let make_member = |fname: &str, digest: &[u8], is_pe: bool, is_sha256: bool| -> Vec<u8> {
        let alg_oid = if is_sha256 { &oid_sha256 } else { &oid_sha1 };
        let alg_id = der(0x30, &concat(&[alg_oid, &der_null]));
        let digest_info = der(0x30, &concat(&[&alg_id, &der_octet(digest)]));
        let sip_data = if is_pe { &pe_data } else { &flat_data };
        let indirect = der(0x30, &concat(&[sip_data, &digest_info]));
        let mut attrs = vec![
            make_nv("File", fname),
            make_nv("OSAttr", "2:10.0"),
            make_attr(&oid_attr_memberinfo, &[if is_pe { 0x80 } else { 0x82 }, 0x00]),
            make_attr(&oid_attr_spc, &indirect),
        ];
        attrs.sort();
        let mut set_body = Vec::new();
        for a in attrs {
            set_body.extend_from_slice(&a);
        }
        der(0x30, &concat(&[&der_octet(digest), &der(0x31, &set_body)]))
    };

    let inf_bytes = fs::read(inf_path).map_err(|e| e.to_string())?;
    let inf_name = inf_path.file_name().unwrap().to_string_lossy().into_owned();
    let inf_h1 = sha1_bytes(&inf_bytes);
    let inf_h2 = sha256_bytes(&inf_bytes);

    let mut members: Vec<(Vec<u8>, Vec<u8>)> = Vec::new();
    members.push((inf_h1.to_vec(), make_member(&inf_name, &inf_h1, false, false)));
    members.push((inf_h2.to_vec(), make_member(&inf_name, &inf_h2, false, true)));
    for pe_p in pe_paths {
        let pname = pe_p.file_name().unwrap().to_string_lossy().into_owned();
        let (h1, h2) = pe_digests
            .get(&pname)
            .ok_or_else(|| format!("Missing PE digests for {pname}"))?;
        members.push((h1.to_vec(), make_member(&pname, h1, true, false)));
        members.push((h2.to_vec(), make_member(&pname, h2, true, true)));
    }
    for (rel_name, fpath) in extra_flat {
        let raw = fs::read(fpath).map_err(|e| e.to_string())?;
        let h1 = sha1_bytes(&raw);
        let h2 = sha256_bytes(&raw);
        members.push((h1.to_vec(), make_member(rel_name, &h1, false, false)));
        members.push((h2.to_vec(), make_member(rel_name, &h2, false, true)));
    }
    members.sort_by(|a, b| a.0.cmp(&b.0));

    let mut member_seq_body = Vec::new();
    for (_, enc) in &members {
        member_seq_body.extend_from_slice(enc);
    }

    // Deterministic unique list identifier (16 bytes from timestamp + inf hash)
    let mut list_id = [0u8; 16];
    list_id.copy_from_slice(&inf_h2[..16]);

    let ctl = der(
        0x30,
        &concat(&[
            &der(0x30, &der_oid(&[1, 3, 6, 1, 4, 1, 311, 12, 1, 1])),
            &der_octet(&list_id),
            &der_utctime_now(),
            &der(0x30, &concat(&[&der_oid(&[1, 3, 6, 1, 4, 1, 311, 12, 1, 3]), &der_null])),
            &der(0x30, &member_seq_body),
        ]),
    );
    let encap = der(0x30, &concat(&[&der_oid(&[1, 3, 6, 1, 4, 1, 311, 10, 1]), &der(0xa0, &ctl)]));
    let signed = der(0x30, &concat(&[&der_int_u32(1), &der(0x31, &[]), &encap, &der(0x31, &[])]));
    let pkcs7 = der(0x30, &concat(&[&der_oid(&[1, 2, 840, 113549, 1, 7, 2]), &der(0xa0, &signed)]));

    let unsigned = temp_dir.join(format!("{}.unsigned", cat_out.file_name().unwrap().to_string_lossy()));
    fs::write(&unsigned, pkcs7).map_err(|e| e.to_string())?;
    run_capture(
        &ossl.to_string_lossy(),
        &[
            "sign".into(), "-certs".into(), pub_pem.to_string_lossy().into(),
            "-key".into(), priv_pem.to_string_lossy().into(),
            "-h".into(), "sha256".into(),
            "-in".into(), unsigned.to_string_lossy().into(),
            "-out".into(), cat_out.to_string_lossy().into(),
        ],
        &[],
    )?;
    let _ = fs::remove_file(&unsigned);
    run_capture(
        &ossl.to_string_lossy(),
        &["verify".into(), "-CAfile".into(), pub_pem.to_string_lossy().into(), "-in".into(), cat_out.to_string_lossy().into()],
        &[],
    )?;
    for pe_p in pe_paths {
        run_capture(
            &ossl.to_string_lossy(),
            &[
                "verify".into(), "-CAfile".into(), pub_pem.to_string_lossy().into(),
                "-catalog".into(), cat_out.to_string_lossy().into(),
                "-in".into(), pe_p.to_string_lossy().into(),
            ],
            &[],
        )?;
    }
    Ok(())
}

pub fn sign_driver(
    root: &Path,
    driver_name: &str,
    build_dir: &Path,
    output_dir: &Path,
    env_root: Option<&Path>,
) -> Result<(), String> {
    let spec = SIGN_SPECS
        .iter()
        .find(|s| s.name == driver_name)
        .ok_or_else(|| format!("Unknown driver to sign: {driver_name}"))?;
    let (ossl, cer, pub_pem, priv_pem) = ensure_signing_materials(root, env_root)?;

    if output_dir.exists() {
        fs::remove_dir_all(output_dir).map_err(|e| e.to_string())?;
    }
    fs::create_dir_all(output_dir).map_err(|e| e.to_string())?;
    fs::copy(&cer, output_dir.join("dada-test.cer")).map_err(|e| e.to_string())?;

    let mut pe_digests: BTreeMap<String, ([u8; 20], [u8; 32])> = BTreeMap::new();
    let mut packaged: Vec<PathBuf> = vec![output_dir.join("dada-test.cer")];

    let sign_pe = |src: &Path, dst: &Path, digests: &mut BTreeMap<String, ([u8; 20], [u8; 32])>| -> Result<(), String> {
        run_capture(
            &ossl.to_string_lossy(),
            &[
                "sign".into(), "-certs".into(), pub_pem.to_string_lossy().into(),
                "-key".into(), priv_pem.to_string_lossy().into(),
                "-h".into(), "sha256".into(),
                "-in".into(), src.to_string_lossy().into(),
                "-out".into(), dst.to_string_lossy().into(),
            ],
            &[],
        )?;
        run_capture(
            &ossl.to_string_lossy(),
            &["verify".into(), "-CAfile".into(), pub_pem.to_string_lossy().into(), "-in".into(), dst.to_string_lossy().into()],
            &[],
        )?;
        let raw = fs::read(dst).map_err(|e| e.to_string())?;
        let d = pe_authenticode_digests(&raw)?;
        digests.insert(dst.file_name().unwrap().to_string_lossy().into_owned(), d);
        Ok(())
    };

    for sp in spec.subpackages {
        let pkg_dir = output_dir.join(sp.subdir);
        fs::create_dir_all(&pkg_dir).map_err(|e| e.to_string())?;
        let source_dir = if driver_name == "winvdisks" { build_dir.join(sp.subdir) } else { build_dir.to_path_buf() };
        let inf_out = pkg_dir.join(sp.inf);
        fs::copy(source_dir.join(sp.inf), &inf_out)
            .map_err(|e| format!("copy {}: {e}", sp.inf))?;
        packaged.push(inf_out.clone());

        let mut signed_pes = Vec::new();
        for pe_name in sp.pes {
            let pe_out = pkg_dir.join(pe_name);
            sign_pe(&source_dir.join(pe_name), &pe_out, &mut pe_digests)?;
            signed_pes.push(pe_out.clone());
            packaged.push(pe_out);
        }

        let mut extra_flat = Vec::new();
        if let Some(edir) = sp.extra_dir {
            let src_e = build_dir.join(edir);
            if src_e.is_dir() {
                let dst_e = pkg_dir.join(edir);
                fs::create_dir_all(&dst_e).map_err(|e| e.to_string())?;
                let mut entries: Vec<PathBuf> = fs::read_dir(&src_e)
                    .map_err(|e| e.to_string())?
                    .filter_map(|e| e.ok().map(|x| x.path()))
                    .filter(|p| p.is_file())
                    .collect();
                entries.sort();
                for f in entries {
                    let fname = f.file_name().unwrap().to_string_lossy().into_owned();
                    let dst_f = dst_e.join(&fname);
                    fs::copy(&f, &dst_f).map_err(|e| e.to_string())?;
                    extra_flat.push((format!("{edir}\\{fname}"), dst_f.clone()));
                    packaged.push(dst_f);
                }
            }
        }

        let cat_out = pkg_dir.join(sp.cat);
        build_and_sign_catalog(
            &cat_out,
            &inf_out,
            &signed_pes,
            &pe_digests,
            &extra_flat,
            output_dir,
            &ossl,
            &pub_pem,
            &priv_pem,
        )?;
        packaged.push(cat_out);
    }

    for top in spec.top_pes {
        let dst = output_dir.join(top);
        sign_pe(&build_dir.join(top), &dst, &mut pe_digests)?;
        packaged.push(dst);
    }

    if driver_name == "winvdisks" {
        if build_dir.join("wvdctl.exe").is_file() {
            let dst = output_dir.join("wvdctl.exe");
            sign_pe(&build_dir.join("wvdctl.exe"), &dst, &mut pe_digests)?;
            packaged.push(dst);
        }
        let cert_dir = output_dir.join("certificates");
        fs::create_dir_all(&cert_dir).map_err(|e| e.to_string())?;
        let dst = cert_dir.join("dada-test.cer");
        fs::copy(&cer, &dst).map_err(|e| e.to_string())?;
        packaged.push(dst);
        let mut sums = String::new();
        for p in &packaged {
            sums.push_str(&format!("{}  {}\n", sha256_file(p)?, p.strip_prefix(output_dir).unwrap().to_string_lossy()));
        }
        fs::write(output_dir.join("SHA256SUMS"), sums).map_err(|e| e.to_string())?;
    }

    for cp in spec.copy_to_top {
        let dst = output_dir.join(cp);
        fs::copy(output_dir.join("package").join(cp), &dst).map_err(|e| e.to_string())?;
        packaged.push(dst);
    }

    let mut files_json = String::from("{");
    for (idx, p) in packaged.iter().enumerate() {
        if idx > 0 {
            files_json.push(',');
        }
        let rel = p.strip_prefix(output_dir).unwrap_or(p).to_string_lossy().replace('\\', "/");
        let sha = sha256_file(p)?;
        let sz = fs::metadata(p).map(|m| m.len()).unwrap_or(0);
        files_json.push_str(&format!("{}:{{\"bytes\":{},\"sha256\":{}}}", json_escape(&rel), sz, json_escape(&sha)));
    }
    files_json.push('}');

    let receipt = format!(
        "{{\n  \"driver\": {},\n  \"certificateSha256\": {},\n  \"driverSignatureVerified\": true,\n  \"catalogSignatureVerified\": true,\n  \"catalogMembershipVerified\": true,\n  \"files\": {}\n}}\n",
        json_escape(driver_name),
        json_escape(&sha256_file(&cer)?),
        files_json
    );
    fs::write(output_dir.join("verification.json"), &receipt).map_err(|e| e.to_string())?;
    println!(
        "[OK] Signed {driver_name} -> {} ({} files, Authenticode + CAT verified, cert={})",
        output_dir.display(),
        packaged.len(),
        &hex_encode(&sha256_bytes(&fs::read(&cer).unwrap_or_default()))[..12]
    );
    Ok(())
}
