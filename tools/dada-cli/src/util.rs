// SPDX-License-Identifier: GPL-3.0-or-later
//! Core utilities: SHA-1, SHA-256, JSON escaping, Clang VFS overlay,
//! COFF short-import ABI extractor (preserving PsThreadType CONSTANT),
//! PE Authenticode hashing, and environment/WDK discovery.

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

// ---- Pure-Rust SHA-256 ----
pub struct Sha256 {
    h: [u32; 8],
    buf: [u8; 64],
    len: usize,
    total: u64,
}

impl Sha256 {
    pub fn new() -> Self {
        Self {
            h: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
            ],
            buf: [0; 64],
            len: 0,
            total: 0,
        }
    }

    fn compress(h: &mut [u32; 8], block: &[u8; 64]) {
        const K: [u32; 64] = [
            0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
            0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
            0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
            0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
            0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
            0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
            0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
            0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
        ];
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([block[i * 4], block[i * 4 + 1], block[i * 4 + 2], block[i * 4 + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh] = *h;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh.wrapping_add(s1).wrapping_add(ch).wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }

    pub fn update(&mut self, mut data: &[u8]) {
        self.total += data.len() as u64;
        if self.len > 0 {
            let take = (64 - self.len).min(data.len());
            self.buf[self.len..self.len + take].copy_from_slice(&data[..take]);
            self.len += take;
            data = &data[take..];
            if self.len == 64 {
                let b = self.buf;
                Self::compress(&mut self.h, &b);
                self.len = 0;
            }
        }
        while data.len() >= 64 {
            let mut b = [0u8; 64];
            b.copy_from_slice(&data[..64]);
            Self::compress(&mut self.h, &b);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.len = data.len();
        }
    }

    pub fn finish(mut self) -> [u8; 32] {
        let bits = self.total * 8;
        self.update(&[0x80]);
        if self.len > 56 {
            let pad = [0u8; 64];
            self.update(&pad[..64 - self.len]);
        }
        let pad = [0u8; 56];
        self.update(&pad[..56 - self.len]);
        self.update(&bits.to_be_bytes());
        let mut out = [0u8; 32];
        for (i, w) in self.h.iter().enumerate() {
            out[i * 4..i * 4 + 4].copy_from_slice(&w.to_be_bytes());
        }
        out
    }
}

// ---- Pure-Rust SHA-1 (needed for Windows .cat CTL dual SHA-1 + SHA-256 subjects) ----
pub struct Sha1 {
    h: [u32; 5],
    buf: [u8; 64],
    len: usize,
    total: u64,
}

impl Sha1 {
    pub fn new() -> Self {
        Self {
            h: [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0],
            buf: [0; 64],
            len: 0,
            total: 0,
        }
    }

    fn compress(h: &mut [u32; 5], block: &[u8; 64]) {
        let mut w = [0u32; 80];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([block[i * 4], block[i * 4 + 1], block[i * 4 + 2], block[i * 4 + 3]]);
        }
        for i in 16..80 {
            w[i] = (w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16]).rotate_left(1);
        }
        let [mut a, mut b, mut c, mut d, mut e] = *h;
        for i in 0..80 {
            let (f, k) = match i {
                0..=19 => ((b & c) | ((!b) & d), 0x5a827999u32),
                20..=39 => (b ^ c ^ d, 0x6ed9eba1u32),
                40..=59 => ((b & c) | (b & d) | (c & d), 0x8f1bbcdcu32),
                _ => (b ^ c ^ d, 0xca62c1d6u32),
            };
            let t = a.rotate_left(5).wrapping_add(f).wrapping_add(e).wrapping_add(k).wrapping_add(w[i]);
            e = d;
            d = c;
            c = b.rotate_left(30);
            b = a;
            a = t;
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
    }

    pub fn update(&mut self, mut data: &[u8]) {
        self.total += data.len() as u64;
        if self.len > 0 {
            let take = (64 - self.len).min(data.len());
            self.buf[self.len..self.len + take].copy_from_slice(&data[..take]);
            self.len += take;
            data = &data[take..];
            if self.len == 64 {
                let b = self.buf;
                Self::compress(&mut self.h, &b);
                self.len = 0;
            }
        }
        while data.len() >= 64 {
            let mut b = [0u8; 64];
            b.copy_from_slice(&data[..64]);
            Self::compress(&mut self.h, &b);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.len = data.len();
        }
    }

    pub fn finish(mut self) -> [u8; 20] {
        let bits = self.total * 8;
        self.update(&[0x80]);
        if self.len > 56 {
            let pad = [0u8; 64];
            self.update(&pad[..64 - self.len]);
        }
        let pad = [0u8; 56];
        self.update(&pad[..56 - self.len]);
        self.update(&bits.to_be_bytes());
        let mut out = [0u8; 20];
        for (i, w) in self.h.iter().enumerate() {
            out[i * 4..i * 4 + 4].copy_from_slice(&w.to_be_bytes());
        }
        out
    }
}

pub fn sha256_bytes(data: &[u8]) -> [u8; 32] {
    let mut h = Sha256::new();
    h.update(data);
    h.finish()
}

pub fn sha1_bytes(data: &[u8]) -> [u8; 20] {
    let mut h = Sha1::new();
    h.update(data);
    h.finish()
}

pub fn hex_encode(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(&mut s, "{:02x}", b);
    }
    s
}

pub fn sha256_file(path: &Path) -> Result<String, String> {
    let mut f = fs::File::open(path).map_err(|e| format!("open {}: {e}", path.display()))?;
    let mut h = Sha256::new();
    let mut buf = [0u8; 65536];
    loop {
        let n = f.read(&mut buf).map_err(|e| format!("read {}: {e}", path.display()))?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(hex_encode(&h.finish()))
}

// ---- Repo & Environment discovery ----
pub fn repo_root() -> Result<PathBuf, String> {
    if let Ok(p) = env::var("DADA_REPO_ROOT") {
        return Ok(PathBuf::from(p));
    }
    let mut dir = env::current_dir().map_err(|e| e.to_string())?;
    loop {
        if dir.join("sources/woa-dada").is_dir() && dir.join("tools").is_dir() {
            return Ok(dir);
        }
        if !dir.pop() {
            break;
        }
    }
    // Fallback relative to executable path (tools/dada-cli/target/release/dada-cli)
    if let Ok(exe) = env::current_exe() {
        let mut p = exe;
        for _ in 0..6 {
            if p.join("sources/woa-dada").is_dir() {
                return Ok(p);
            }
            if !p.pop() {
                break;
            }
        }
    }
    Err("Could not locate xiaomi15-woa repository root (run from repo root or set DADA_REPO_ROOT)".into())
}

pub fn resolve_env(root: &Path, explicit: Option<&Path>, rel: &str) -> PathBuf {
    let mut cands = Vec::new();
    if let Some(e) = explicit {
        cands.push(e.join(rel));
    }
    if let Ok(v) = env::var("DADA_ENV_ROOT") {
        cands.push(PathBuf::from(v).join(rel));
    }
    cands.push(root.join("environment").join(rel));
    if let Some(p1) = root.parent() {
        cands.push(p1.join("xiaomi15-woa/environment").join(rel));
        if let Some(p2) = p1.parent() {
            cands.push(p2.join("xiaomi15-woa/environment").join(rel));
        }
    }
    cands.push(PathBuf::from("/home/woa/woa/xiaomi15-woa/environment").join(rel));
    for c in &cands {
        if c.exists() {
            return c.clone();
        }
    }
    cands.into_iter().next().unwrap()
}

pub fn resolve_kit_and_sdk(
    root: &Path,
    explicit_kit: Option<&Path>,
    explicit_sdk: Option<&Path>,
    env_root: Option<&Path>,
) -> Result<(PathBuf, PathBuf), String> {
    let kit = if let Some(k) = explicit_kit {
        if k.join("Include").is_dir() {
            k.to_path_buf()
        } else if k.join("wdk/c/Include").is_dir() {
            k.join("wdk/c")
        } else if k.join("c/Include").is_dir() {
            k.join("c")
        } else {
            k.to_path_buf()
        }
    } else {
        resolve_env(root, env_root, "windows-driver-kit/wdk/c")
    };
    let sdk = if let Some(s) = explicit_sdk {
        if s.join("shared/specstrings.h").is_file() {
            s.to_path_buf()
        } else if s.join("c/Include/10.0.26100.0/shared/specstrings.h").is_file() {
            s.join("c/Include/10.0.26100.0")
        } else if s.join("Include/10.0.26100.0/shared/specstrings.h").is_file() {
            s.join("Include/10.0.26100.0")
        } else {
            s.to_path_buf()
        }
    } else {
        resolve_env(root, env_root, "windows-driver-kit/sdk/c/Include/10.0.26100.0")
    };
    if !kit.join("Include/10.0.26100.0/km/ntddk.h").is_file() {
        return Err(format!("WDK km/ntddk.h not found under {}", kit.display()));
    }
    if !sdk.join("shared/specstrings.h").is_file() {
        return Err(format!("SDK shared/specstrings.h not found under {}", sdk.display()));
    }
    Ok((kit, sdk))
}

pub fn resolve_kernel(root: &Path, explicit: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(k) = explicit {
        if k.is_file() {
            return Ok(k.to_path_buf());
        }
        return Err(format!("Missing kernel export source: {}", k.display()));
    }
    let mut cands = vec![
        root.join("artifacts/dada-touch-pe-r35/before/ntoskrnl.exe"),
        PathBuf::from("/home/woa/woa/xiaomi15-woa/artifacts/dada-touch-pe-r35/before/ntoskrnl.exe"),
    ];
    if let Some(p) = root.parent().and_then(|x| x.parent()) {
        cands.push(p.join("xiaomi15-woa/artifacts/dada-touch-pe-r35/before/ntoskrnl.exe"));
    }
    for c in cands {
        if c.is_file() {
            return Ok(c);
        }
    }
    Err("Missing ARM64 ntoskrnl.exe export source (pass --kernel <path>)".into())
}

// ---- Process runner ----
pub fn run_capture(prog: &str, args: &[String], extra_env: &[(&str, &str)]) -> Result<String, String> {
    let mut cmd = Command::new(prog);
    cmd.args(args).stdin(Stdio::null());
    for (k, v) in extra_env {
        cmd.env(k, v);
    }
    let out = cmd.output().map_err(|e| format!("spawn {prog}: {e}"))?;
    let stdout = String::from_utf8_lossy(&out.stdout).into_owned();
    let stderr = String::from_utf8_lossy(&out.stderr).into_owned();
    if !out.status.success() {
        return Err(format!(
            "Command failed (exit {:?}): {} {}\n{}{}",
            out.status.code(),
            prog,
            args.join(" "),
            stdout,
            stderr
        ));
    }
    Ok(stdout)
}

pub fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

// ---- Case-insensitive Clang VFS overlay generator ----
fn write_vfs_node(path: &Path, name_override: Option<&str>, out: &mut String) -> Result<(), String> {
    let name = name_override
        .map(|s| s.to_string())
        .unwrap_or_else(|| path.file_name().unwrap_or_default().to_string_lossy().into_owned());
    if path.is_dir() {
        out.push_str("{\"type\":\"directory\",\"name\":");
        out.push_str(&json_escape(&name));
        out.push_str(",\"contents\":[");
        let mut entries: Vec<PathBuf> = fs::read_dir(path)
            .map_err(|e| format!("readdir {}: {e}", path.display()))?
            .filter_map(|e| e.ok().map(|x| x.path()))
            .collect();
        entries.sort();
        for (idx, item) in entries.iter().enumerate() {
            if idx > 0 {
                out.push(',');
            }
            write_vfs_node(item, None, out)?;
        }
        out.push_str("]}");
    } else {
        out.push_str("{\"type\":\"file\",\"name\":");
        out.push_str(&json_escape(&name));
        out.push_str(",\"external-contents\":");
        out.push_str(&json_escape(&path.to_string_lossy()));
        out.push('}');
    }
    Ok(())
}

pub fn write_vfs_overlay(roots: &[&Path], out_path: &Path) -> Result<(), String> {
    let mut s = String::from("{\"version\":0,\"case-sensitive\":false,\"roots\":[");
    for (idx, r) in roots.iter().enumerate() {
        if idx > 0 {
            s.push(',');
        }
        let abs = fs::canonicalize(r).unwrap_or_else(|_| r.to_path_buf());
        write_vfs_node(&abs, Some(&abs.to_string_lossy()), &mut s)?;
    }
    s.push_str("]}\n");
    fs::write(out_path, s).map_err(|e| format!("write {}: {e}", out_path.display()))
}

// ---- COFF short-import ABI extractor (native_kernel_imports.py equivalent) ----
pub fn kernel_import_types(lib_path: &Path) -> Result<BTreeMap<String, u16>, String> {
    let data = fs::read(lib_path).map_err(|e| format!("read {}: {e}", lib_path.display()))?;
    if !data.starts_with(b"!<arch>\n") {
        return Err(format!("Not a COFF archive: {}", lib_path.display()));
    }
    let mut offset = 8usize;
    let mut result = BTreeMap::new();
    while offset < data.len() {
        if offset + 60 > data.len() || &data[offset + 58..offset + 60] != b"`\n" {
            return Err("Invalid COFF archive member header".into());
        }
        let size_str = std::str::from_utf8(&data[offset + 48..offset + 58])
            .map_err(|_| "Invalid COFF member size")?
            .trim();
        let size: usize = size_str.parse().map_err(|_| "Bad COFF member size integer")?;
        let start = offset + 60;
        let end = start + size;
        if end + (size % 2) > data.len() {
            return Err("Truncated COFF archive member".into());
        }
        let body = &data[start..end];
        offset = end + (size % 2);
        if !body.starts_with(&[0, 0, 0xff, 0xff]) || body.len() < 20 {
            continue;
        }
        let version = u16::from_le_bytes([body[4], body[5]]);
        let machine = u16::from_le_bytes([body[6], body[7]]);
        let byte_count = u32::from_le_bytes([body[12], body[13], body[14], body[15]]) as usize;
        let flags = u16::from_le_bytes([body[18], body[19]]);
        if version != 0 || byte_count != body.len() - 20 {
            continue;
        }
        let mut parts = body[20..].split(|&b| b == 0);
        let name = parts.next().and_then(|s| std::str::from_utf8(s).ok()).unwrap_or("");
        let dll = parts.next().and_then(|s| std::str::from_utf8(s).ok()).unwrap_or("");
        if name.is_empty() || !dll.eq_ignore_ascii_case("ntoskrnl.exe") {
            continue;
        }
        let kind = flags & 3;
        if machine != 0xaa64 || kind == 3 {
            return Err(format!("Invalid ARM64 kernel import record for {name}"));
        }
        if let Some(&prev) = result.get(name) {
            if prev != kind {
                return Err(format!("Conflicting COFF import types for {name}"));
            }
        }
        result.insert(name.to_string(), kind);
    }
    if result.is_empty() {
        return Err("No ARM64 kernel imports found in ntoskrnl.lib".into());
    }
    Ok(result)
}

pub fn build_ntoskrnl_import_lib(
    kernel_exe: &Path,
    ref_ntoskrnl_lib: &Path,
    out_dir: &Path,
) -> Result<PathBuf, String> {
    let exports_txt = run_capture(
        "llvm-readobj-18",
        &["--coff-exports".into(), kernel_exe.to_string_lossy().into()],
        &[],
    )?;
    let mut export_names = Vec::new();
    for line in exports_txt.lines() {
        if let Some(rest) = line.strip_prefix("  Name: ") {
            let name = rest.trim();
            if !name.is_empty() {
                export_names.push(name.to_string());
            }
        }
    }
    if !export_names.iter().any(|s| s == "memcpy") || !export_names.iter().any(|s| s == "memset") {
        return Err("Kernel export source missing memcpy/memset".into());
    }
    let types = kernel_import_types(ref_ntoskrnl_lib)?;
    if types.get("PsThreadType").copied() != Some(2) {
        return Err("Expected WDK PsThreadType CONSTANT import ABI".into());
    }
    let mut def = String::from("LIBRARY ntoskrnl.exe\nEXPORTS\n");
    for name in &export_names {
        let qual = match types.get(name).copied().unwrap_or(0) {
            1 => " DATA",
            2 => " CONSTANT",
            _ => "",
        };
        def.push_str(name);
        def.push_str(qual);
        def.push('\n');
    }
    let def_path = out_dir.join("ntoskrnl.def");
    let lib_path = out_dir.join("ntoskrnl-native.lib");
    fs::write(&def_path, def).map_err(|e| e.to_string())?;
    run_capture(
        "llvm-dlltool-18",
        &[
            "-m".into(),
            "arm64".into(),
            "-d".into(),
            def_path.to_string_lossy().into(),
            "-l".into(),
            lib_path.to_string_lossy().into(),
        ],
        &[],
    )?;
    Ok(lib_path)
}

pub fn make_dll_import_lib(dll_name: &str, exports: &[&str], out_dir: &Path) -> Result<PathBuf, String> {
    let mut def = format!("LIBRARY {dll_name}.dll\nEXPORTS\n");
    for e in exports {
        def.push_str(e);
        def.push('\n');
    }
    let def_path = out_dir.join(format!("{dll_name}.def"));
    let lib_path = out_dir.join(format!("{dll_name}.lib"));
    fs::write(&def_path, def).map_err(|e| e.to_string())?;
    run_capture(
        "llvm-dlltool-18",
        &[
            "-m".into(),
            "arm64".into(),
            "-d".into(),
            def_path.to_string_lossy().into(),
            "-l".into(),
            lib_path.to_string_lossy().into(),
        ],
        &[],
    )?;
    Ok(lib_path)
}

// ---- PE validation & Authenticode digest (for .cat signing) ----
pub fn check_arm64_pe(path: &Path, expected_subsys: u16, forbid_tsaware: bool) -> Result<(), String> {
    let data = fs::read(path).map_err(|e| format!("read {}: {e}", path.display()))?;
    if data.len() < 0x80 || &data[0..2] != b"MZ" {
        return Err(format!("{}: not a PE image", path.display()));
    }
    let pe = u32::from_le_bytes([data[0x3c], data[0x3d], data[0x3e], data[0x3f]]) as usize;
    if pe + 24 > data.len() || &data[pe..pe + 4] != b"PE\0\0" {
        return Err(format!("{}: invalid PE header", path.display()));
    }
    let machine = u16::from_le_bytes([data[pe + 4], data[pe + 5]]);
    if machine != 0xaa64 {
        return Err(format!("{}: expected ARM64 (0xaa64), got 0x{:04x}", path.display(), machine));
    }
    let opt = pe + 24;
    let subsys = u16::from_le_bytes([data[opt + 68], data[opt + 69]]);
    let dll_chars = u16::from_le_bytes([data[opt + 70], data[opt + 71]]);
    if subsys != expected_subsys {
        return Err(format!("{}: subsystem={} expected={}", path.display(), subsys, expected_subsys));
    }
    if forbid_tsaware && (dll_chars & 0x8000) != 0 {
        return Err(format!("{}: native kernel image has forbidden TSAWARE flag", path.display()));
    }
    let nsec = u16::from_le_bytes([data[pe + 6], data[pe + 7]]) as usize;
    let opt_sz = u16::from_le_bytes([data[pe + 20], data[pe + 21]]) as usize;
    let sec_off = opt + opt_sz;
    for i in 0..nsec {
        let s = sec_off + i * 40;
        if s + 40 > data.len() {
            break;
        }
        let sname = &data[s..s + 8];
        if sname.starts_with(b".impcall") {
            return Err(format!("{}: unprocessed .impcall section remains", path.display()));
        }
    }
    Ok(())
}

pub fn pe_authenticode_digests(data: &[u8]) -> Result<([u8; 20], [u8; 32]), String> {
    if data.len() < 0x40 || &data[0..2] != b"MZ" {
        return Err("Not a PE image".into());
    }
    let pe = u32::from_le_bytes([data[0x3c], data[0x3d], data[0x3e], data[0x3f]]) as usize;
    if pe + 24 > data.len() || &data[pe..pe + 4] != b"PE\0\0" {
        return Err("Not a PE image".into());
    }
    let opt = pe + 24;
    let magic = u16::from_le_bytes([data[opt], data[opt + 1]]);
    if magic != 0x10b && magic != 0x20b {
        return Err("Expected PE32 or PE32+".into());
    }
    let checksum = opt + 64;
    let security = opt + (if magic == 0x20b { 112 } else { 96 }) + 8 * 4;
    let cert_off = u32::from_le_bytes([data[security], data[security + 1], data[security + 2], data[security + 3]]) as usize;
    let cert_sz = u32::from_le_bytes([data[security + 4], data[security + 5], data[security + 6], data[security + 7]]) as usize;
    let headers = u32::from_le_bytes([data[opt + 60], data[opt + 61], data[opt + 62], data[opt + 63]]) as usize;
    if cert_sz == 0 || cert_off + cert_sz != data.len() {
        return Err("Expected signed PE with terminal WIN_CERTIFICATE table".into());
    }

    let mut h1 = Sha1::new();
    let mut h2 = Sha256::new();
    for (a, b) in [(0, checksum), (checksum + 4, security), (security + 8, headers)] {
        h1.update(&data[a..b]);
        h2.update(&data[a..b]);
    }
    let opt_sz = u16::from_le_bytes([data[pe + 20], data[pe + 21]]) as usize;
    let nsec = u16::from_le_bytes([data[pe + 6], data[pe + 7]]) as usize;
    let sec_start = opt + opt_sz;
    let mut secs = Vec::new();
    for i in 0..nsec {
        let off = sec_start + i * 40;
        let sz = u32::from_le_bytes([data[off + 16], data[off + 17], data[off + 18], data[off + 19]]) as usize;
        let raw = u32::from_le_bytes([data[off + 20], data[off + 21], data[off + 22], data[off + 23]]) as usize;
        if sz > 0 {
            secs.push((raw, sz));
        }
    }
    secs.sort();
    let mut cur = headers;
    for (raw, sz) in secs {
        if raw != cur || raw + sz > cert_off {
            return Err("Unexpected PE raw section layout".into());
        }
        h1.update(&data[raw..raw + sz]);
        h2.update(&data[raw..raw + sz]);
        cur += sz;
    }
    h1.update(&data[cur..cert_off]);
    h2.update(&data[cur..cert_off]);
    Ok((h1.finish(), h2.finish()))
}
