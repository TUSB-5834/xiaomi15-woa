/* SPDX-License-Identifier: GPL-3.0-or-later
 * Standalone zero-dependency ARM64 Linux / Android helper for Xiaomi 15 WoA
 * self-contained driver packaging (Option B):
 *   1. gen-inf  <pkg_dir> <base_inf> <out_inf>
 *      Scans extracted firmware/calibration files under <pkg_dir>, renames
 *      colliding basenames deterministically via FNV-1a32 (for flat INF
 *      SourceDisksFiles uniqueness), and appends [DestinationDirs],
 *      [SourceDisksFiles], CopyFiles=, and per-directory CopyFiles sections.
 *   2. sign-cat <pkg_dir> <cat_name> <cert.der> <key.der>
 *      Builds a Windows Authenticode Catalog (.cat) containing SHA-1 & SHA-256
 *      PE Authenticode / flat hashes for every non-zero file in <pkg_dir>,
 *      signed into PKCS#7 SignedData using RSA-CRT + SHA-256.
 */
#define _POSIX_C_SOURCE 200809L
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <time.h>

/* ===================== Dynamic Byte Buffer ===================== */
typedef struct {
    uint8_t *data;
    size_t len;
    size_t cap;
} Buf;

static void buf_init(Buf *b) { b->data = NULL; b->len = 0; b->cap = 0; }
static void buf_free(Buf *b) { free(b->data); b->data = NULL; b->len = b->cap = 0; }

static void buf_reserve(Buf *b, size_t extra) {
    if (b->len + extra <= b->cap) return;
    size_t nc = b->cap ? b->cap * 2 : 256;
    while (nc < b->len + extra) nc *= 2;
    uint8_t *nd = (uint8_t *)realloc(b->data, nc);
    if (!nd) { fprintf(stderr, "OOM\n"); exit(1); }
    b->data = nd;
    b->cap = nc;
}

static void buf_put(Buf *b, const void *p, size_t n) {
    buf_reserve(b, n);
    if (n) memcpy(b->data + b->len, p, n);
    b->len += n;
}

static void buf_putc(Buf *b, uint8_t c) { buf_put(b, &c, 1); }

static uint8_t *read_all(const char *path, size_t *out_len) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return NULL; }
    long sz = ftell(f);
    if (sz < 0) { fclose(f); return NULL; }
    rewind(f);
    uint8_t *p = (uint8_t *)malloc((size_t)sz + 1);
    if (!p) { fclose(f); exit(1); }
    if (sz > 0 && fread(p, 1, (size_t)sz, f) != (size_t)sz) {
        free(p); fclose(f); return NULL;
    }
    p[sz] = 0;
    fclose(f);
    *out_len = (size_t)sz;
    return p;
}

/* ===================== SHA-1 ===================== */
typedef struct {
    uint32_t h[5];
    uint64_t bits;
    uint8_t buf[64];
    size_t pos;
} Sha1Ctx;

static uint32_t rol32(uint32_t v, int n) { return (v << n) | (v >> (32 - n)); }

static void sha1_block(Sha1Ctx *c, const uint8_t b[64]) {
    uint32_t w[80];
    for (int i = 0; i < 16; i++)
        w[i] = ((uint32_t)b[i*4] << 24) | ((uint32_t)b[i*4+1] << 16) |
               ((uint32_t)b[i*4+2] << 8) | b[i*4+3];
    for (int i = 16; i < 80; i++)
        w[i] = rol32(w[i-3] ^ w[i-8] ^ w[i-14] ^ w[i-16], 1);
    uint32_t a = c->h[0], bb = c->h[1], cc = c->h[2], d = c->h[3], e = c->h[4];
    for (int i = 0; i < 80; i++) {
        uint32_t f, k;
        if (i < 20)      { f = (bb & cc) | ((~bb) & d); k = 0x5A827999u; }
        else if (i < 40) { f = bb ^ cc ^ d;             k = 0x6ED9EBA1u; }
        else if (i < 60) { f = (bb & cc) | (bb & d) | (cc & d); k = 0x8F1BBCDCu; }
        else             { f = bb ^ cc ^ d;             k = 0xCA62C1D6u; }
        uint32_t t = rol32(a, 5) + f + e + k + w[i];
        e = d; d = cc; cc = rol32(bb, 30); bb = a; a = t;
    }
    c->h[0] += a; c->h[1] += bb; c->h[2] += cc; c->h[3] += d; c->h[4] += e;
}

static void sha1_init(Sha1Ctx *c) {
    c->h[0] = 0x67452301u; c->h[1] = 0xEFCDAB89u; c->h[2] = 0x98BADCFEu;
    c->h[3] = 0x10325476u; c->h[4] = 0xC3D2E1F0u;
    c->bits = 0; c->pos = 0;
}

static void sha1_update(Sha1Ctx *c, const uint8_t *p, size_t n) {
    c->bits += (uint64_t)n * 8;
    while (n > 0) {
        size_t take = 64 - c->pos;
        if (take > n) take = n;
        memcpy(c->buf + c->pos, p, take);
        c->pos += take; p += take; n -= take;
        if (c->pos == 64) { sha1_block(c, c->buf); c->pos = 0; }
    }
}

static void sha1_final(Sha1Ctx *c, uint8_t out[20]) {
    uint64_t bits = c->bits;
    uint8_t pad = 0x80;
    sha1_update(c, &pad, 1);
    pad = 0;
    while (c->pos != 56) sha1_update(c, &pad, 1);
    uint8_t lenb[8];
    for (int i = 0; i < 8; i++) lenb[i] = (uint8_t)(bits >> (56 - i * 8));
    sha1_update(c, lenb, 8);
    for (int i = 0; i < 5; i++) {
        out[i*4+0] = (uint8_t)(c->h[i] >> 24);
        out[i*4+1] = (uint8_t)(c->h[i] >> 16);
        out[i*4+2] = (uint8_t)(c->h[i] >> 8);
        out[i*4+3] = (uint8_t)(c->h[i]);
    }
}

/* ===================== SHA-256 ===================== */
typedef struct {
    uint32_t h[8];
    uint64_t bits;
    uint8_t buf[64];
    size_t pos;
} Sha256Ctx;

static const uint32_t K256[64] = {
    0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
    0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
    0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
    0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
    0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
    0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
    0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
    0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
};

static uint32_t ror32(uint32_t v, int n) { return (v >> n) | (v << (32 - n)); }

static void sha256_block(Sha256Ctx *c, const uint8_t b[64]) {
    uint32_t w[64];
    for (int i = 0; i < 16; i++)
        w[i] = ((uint32_t)b[i*4] << 24) | ((uint32_t)b[i*4+1] << 16) |
               ((uint32_t)b[i*4+2] << 8) | b[i*4+3];
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = ror32(w[i-15], 7) ^ ror32(w[i-15], 18) ^ (w[i-15] >> 3);
        uint32_t s1 = ror32(w[i-2], 17) ^ ror32(w[i-2], 19) ^ (w[i-2] >> 10);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    uint32_t a=c->h[0], bb=c->h[1], cc=c->h[2], d=c->h[3], e=c->h[4], f=c->h[5], g=c->h[6], hh=c->h[7];
    for (int i = 0; i < 64; i++) {
        uint32_t S1 = ror32(e, 6) ^ ror32(e, 11) ^ ror32(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = hh + S1 + ch + K256[i] + w[i];
        uint32_t S0 = ror32(a, 2) ^ ror32(a, 13) ^ ror32(a, 22);
        uint32_t maj = (a & bb) ^ (a & cc) ^ (bb & cc);
        uint32_t t2 = S0 + maj;
        hh = g; g = f; f = e; e = d + t1; d = cc; cc = bb; bb = a; a = t1 + t2;
    }
    c->h[0]+=a; c->h[1]+=bb; c->h[2]+=cc; c->h[3]+=d;
    c->h[4]+=e; c->h[5]+=f; c->h[6]+=g; c->h[7]+=hh;
}

static void sha256_init(Sha256Ctx *c) {
    c->h[0]=0x6a09e667u; c->h[1]=0xbb67ae85u; c->h[2]=0x3c6ef372u; c->h[3]=0xa54ff53au;
    c->h[4]=0x510e527fu; c->h[5]=0x9b05688cu; c->h[6]=0x1f83d9abu; c->h[7]=0x5be0cd19u;
    c->bits = 0; c->pos = 0;
}

static void sha256_update(Sha256Ctx *c, const uint8_t *p, size_t n) {
    c->bits += (uint64_t)n * 8;
    while (n > 0) {
        size_t take = 64 - c->pos;
        if (take > n) take = n;
        memcpy(c->buf + c->pos, p, take);
        c->pos += take; p += take; n -= take;
        if (c->pos == 64) { sha256_block(c, c->buf); c->pos = 0; }
    }
}

static void sha256_final(Sha256Ctx *c, uint8_t out[32]) {
    uint64_t bits = c->bits;
    uint8_t pad = 0x80;
    sha256_update(c, &pad, 1);
    pad = 0;
    while (c->pos != 56) sha256_update(c, &pad, 1);
    uint8_t lenb[8];
    for (int i = 0; i < 8; i++) lenb[i] = (uint8_t)(bits >> (56 - i * 8));
    sha256_update(c, lenb, 8);
    for (int i = 0; i < 8; i++) {
        out[i*4+0] = (uint8_t)(c->h[i] >> 24);
        out[i*4+1] = (uint8_t)(c->h[i] >> 16);
        out[i*4+2] = (uint8_t)(c->h[i] >> 8);
        out[i*4+3] = (uint8_t)(c->h[i]);
    }
}

static void sha256_oneshot(const uint8_t *p, size_t n, uint8_t out[32]) {
    Sha256Ctx c; sha256_init(&c); sha256_update(&c, p, n); sha256_final(&c, out);
}

static void sha1_oneshot(const uint8_t *p, size_t n, uint8_t out[20]) {
    Sha1Ctx c; sha1_init(&c); sha1_update(&c, p, n); sha1_final(&c, out);
}

/* ===================== PE Authenticode Digest ===================== */
static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | ((uint16_t)p[1] << 8)); }
static uint32_t rd32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

typedef struct { uint32_t off, sz; } PeSec;
static int cmp_pesec(const void *a, const void *b) {
    const PeSec *x = (const PeSec *)a, *y = (const PeSec *)b;
    return (x->off > y->off) - (x->off < y->off);
}

static int pe_authenticode_hashes(const uint8_t *raw, size_t len, uint8_t sha1_out[20], uint8_t sha256_out[32]) {
    if (len < 64 || raw[0] != 'M' || raw[1] != 'Z') return -1;
    uint32_t pe = rd32(raw + 60);
    if ((size_t)pe + 24 > len || memcmp(raw + pe, "PE\0\0", 4) != 0) return -1;
    uint16_t nsec = rd16(raw + pe + 6);
    uint16_t opt_sz = rd16(raw + pe + 20);
    size_t opt = (size_t)pe + 24;
    if (opt + opt_sz > len || opt_sz < 96) return -1;
    uint16_t magic = rd16(raw + opt);
    size_t dd_off;
    if (magic == 0x20b) dd_off = opt + 112;      /* PE32+ */
    else if (magic == 0x10b) dd_off = opt + 96;  /* PE32 */
    else return -1;
    size_t csum_off = opt + 64;
    size_t cert_dd_off = dd_off + 4 * 8;
    if (cert_dd_off + 8 > opt + opt_sz) return -1;
    uint32_t hdr_sz = rd32(raw + opt + 60);
    if (hdr_sz > len) return -1;
    uint32_t cert_off = rd32(raw + cert_dd_off);
    uint32_t cert_sz = rd32(raw + cert_dd_off + 4);

    Sha1Ctx s1; sha1_init(&s1);
    Sha256Ctx s2; sha256_init(&s2);
    #define HASH_SEG(ptr, n) do { if ((n) > 0) { sha1_update(&s1, (ptr), (n)); sha256_update(&s2, (ptr), (n)); } } while (0)

    HASH_SEG(raw, csum_off);
    HASH_SEG(raw + csum_off + 4, cert_dd_off - (csum_off + 4));
    HASH_SEG(raw + cert_dd_off + 8, hdr_sz - (cert_dd_off + 8));

    PeSec *secs = (PeSec *)calloc(nsec ? nsec : 1, sizeof(PeSec));
    size_t sec_tbl = opt + opt_sz;
    if (sec_tbl + (size_t)nsec * 40 > len) { free(secs); return -1; }
    for (uint16_t i = 0; i < nsec; i++) {
        secs[i].sz  = rd32(raw + sec_tbl + i * 40 + 16);
        secs[i].off = rd32(raw + sec_tbl + i * 40 + 20);
    }
    qsort(secs, nsec, sizeof(PeSec), cmp_pesec);
    size_t sum_hashed = hdr_sz;
    for (uint16_t i = 0; i < nsec; i++) {
        if (secs[i].sz == 0) continue;
        if ((size_t)secs[i].off + secs[i].sz > len) { free(secs); return -1; }
        HASH_SEG(raw + secs[i].off, secs[i].sz);
        sum_hashed += secs[i].sz;
    }
    free(secs);

    size_t extra_end = len;
    if (cert_sz > 0 && cert_off > 0 && (size_t)cert_off + cert_sz == len) {
        extra_end = cert_off;
    }
    if (extra_end > sum_hashed) {
        HASH_SEG(raw + sum_hashed, extra_end - sum_hashed);
    }
    #undef HASH_SEG

    sha1_final(&s1, sha1_out);
    sha256_final(&s2, sha256_out);
    return 0;
}

/* ===================== BigInt & RSA-CRT (up to 4096-bit) ===================== */
#define BI_MAX_LIMBS 130 /* 4160 bits */
typedef struct {
    uint32_t d[BI_MAX_LIMBS];
    int n;
} BigInt;

static void bi_zero(BigInt *a) { memset(a->d, 0, sizeof(a->d)); a->n = 0; }
static void bi_trim(BigInt *a) { while (a->n > 0 && a->d[a->n - 1] == 0) a->n--; }

static void bi_from_be(BigInt *a, const uint8_t *be, size_t len) {
    bi_zero(a);
    while (len > 0 && *be == 0) { be++; len--; }
    if (len == 0) return;
    int limbs = (int)((len + 3) / 4);
    if (limbs >= BI_MAX_LIMBS) { fprintf(stderr, "BigInt overflow\n"); exit(1); }
    for (size_t i = 0; i < len; i++) {
        size_t pos = len - 1 - i;
        a->d[pos / 4] |= ((uint32_t)be[i]) << ((pos % 4) * 8);
    }
    a->n = limbs;
    bi_trim(a);
}

static void bi_to_be(const BigInt *a, uint8_t *out, size_t out_len) {
    memset(out, 0, out_len);
    for (int i = 0; i < a->n; i++) {
        for (int j = 0; j < 4; j++) {
            size_t pos = (size_t)i * 4 + (size_t)j;
            if (pos < out_len) out[out_len - 1 - pos] = (uint8_t)(a->d[i] >> (j * 8));
        }
    }
}

static int bi_cmp(const BigInt *a, const BigInt *b) {
    if (a->n != b->n) return (a->n > b->n) ? 1 : -1;
    for (int i = a->n - 1; i >= 0; i--) {
        if (a->d[i] != b->d[i]) return (a->d[i] > b->d[i]) ? 1 : -1;
    }
    return 0;
}

static void bi_add(BigInt *r, const BigInt *a, const BigInt *b) {
    int m = a->n > b->n ? a->n : b->n;
    uint64_t carry = 0;
    for (int i = 0; i < m; i++) {
        uint64_t s = carry + (i < a->n ? a->d[i] : 0) + (i < b->n ? b->d[i] : 0);
        r->d[i] = (uint32_t)s;
        carry = s >> 32;
    }
    if (carry) r->d[m++] = (uint32_t)carry;
    r->n = m;
    bi_trim(r);
}

static void bi_sub(BigInt *r, const BigInt *a, const BigInt *b) {
    /* assumes a >= b */
    int64_t borrow = 0;
    for (int i = 0; i < a->n; i++) {
        int64_t v = (int64_t)a->d[i] - (i < b->n ? (int64_t)b->d[i] : 0) - borrow;
        if (v < 0) { v += ((int64_t)1 << 32); borrow = 1; }
        else borrow = 0;
        r->d[i] = (uint32_t)v;
    }
    r->n = a->n;
    bi_trim(r);
}

static void bi_mul(BigInt *r, const BigInt *a, const BigInt *b) {
    BigInt tmp;
    bi_zero(&tmp);
    for (int i = 0; i < a->n; i++) {
        uint64_t carry = 0;
        for (int j = 0; j < b->n; j++) {
            uint64_t v = (uint64_t)a->d[i] * b->d[j] + tmp.d[i + j] + carry;
            tmp.d[i + j] = (uint32_t)v;
            carry = v >> 32;
        }
        tmp.d[i + b->n] = (uint32_t)carry;
    }
    tmp.n = a->n + b->n;
    bi_trim(&tmp);
    *r = tmp;
}

static int bi_bitlen(const BigInt *a) {
    if (a->n == 0) return 0;
    uint32_t top = a->d[a->n - 1];
    int b = 0;
    while (top) { top >>= 1; b++; }
    return (a->n - 1) * 32 + b;
}

static int bi_getbit(const BigInt *a, int bit) {
    int idx = bit / 32;
    if (idx >= a->n) return 0;
    return (int)((a->d[idx] >> (bit % 32)) & 1u);
}

static void bi_shl1_addbit(BigInt *a, int bit) {
    uint32_t carry = (uint32_t)bit;
    for (int i = 0; i < a->n; i++) {
        uint32_t nc = a->d[i] >> 31;
        a->d[i] = (a->d[i] << 1) | carry;
        carry = nc;
    }
    if (carry) a->d[a->n++] = carry;
    bi_trim(a);
}

static void bi_mod(BigInt *rem, const BigInt *a, const BigInt *m) {
    if (bi_cmp(a, m) < 0) { *rem = *a; return; }
    BigInt r;
    bi_zero(&r);
    int bits = bi_bitlen(a);
    for (int i = bits - 1; i >= 0; i--) {
        bi_shl1_addbit(&r, bi_getbit(a, i));
        if (bi_cmp(&r, m) >= 0) bi_sub(&r, &r, m);
    }
    *rem = r;
}

/* Montgomery multiplication for fast RSA-CRT modexp */
typedef struct {
    BigInt m;
    int k;          /* limbs in m */
    uint32_t n0inv; /* -m[0]^-1 mod 2^32 */
    BigInt r2;      /* R^2 mod m where R = 2^(32*k) */
} MontCtx;

static void mont_init(MontCtx *mc, const BigInt *m) {
    mc->m = *m;
    mc->k = m->n;
    /* Newton-Raphson inverse mod 2^32 */
    uint32_t x = 1;
    for (int i = 0; i < 5; i++) x *= 2u - m->d[0] * x;
    mc->n0inv = (uint32_t)(0u - x);
    /* Compute R^2 mod m via repeated doubling */
    BigInt r;
    bi_zero(&r);
    r.d[0] = 1; r.n = 1;
    int total_bits = mc->k * 32 * 2;
    for (int i = 0; i < total_bits; i++) {
        bi_shl1_addbit(&r, 0);
        if (bi_cmp(&r, m) >= 0) bi_sub(&r, &r, m);
    }
    mc->r2 = r;
}

static void mont_mul(BigInt *out, const BigInt *a, const BigInt *b, const MontCtx *mc) {
    int k = mc->k;
    uint32_t t[BI_MAX_LIMBS + 4];
    memset(t, 0, sizeof(uint32_t) * (size_t)(k + 2));
    for (int i = 0; i < k; i++) {
        uint32_t ai = (i < a->n) ? a->d[i] : 0u;
        uint64_t carry = 0;
        for (int j = 0; j < k; j++) {
            uint32_t bj = (j < b->n) ? b->d[j] : 0u;
            uint64_t v = (uint64_t)t[j] + (uint64_t)ai * bj + carry;
            t[j] = (uint32_t)v;
            carry = v >> 32;
        }
        uint64_t hi = (uint64_t)t[k] + carry;
        t[k] = (uint32_t)hi;
        t[k + 1] = (uint32_t)(hi >> 32);

        uint32_t u = t[0] * mc->n0inv;
        carry = ((uint64_t)t[0] + (uint64_t)u * mc->m.d[0]) >> 32;
        for (int j = 1; j < k; j++) {
            uint64_t v = (uint64_t)t[j] + (uint64_t)u * mc->m.d[j] + carry;
            t[j - 1] = (uint32_t)v;
            carry = v >> 32;
        }
        uint64_t top = (uint64_t)t[k] + carry;
        t[k - 1] = (uint32_t)top;
        t[k] = t[k + 1] + (uint32_t)(top >> 32);
    }
    BigInt res;
    bi_zero(&res);
    memcpy(res.d, t, sizeof(uint32_t) * (size_t)(k + 1));
    res.n = k + 1;
    bi_trim(&res);
    if (bi_cmp(&res, &mc->m) >= 0) bi_sub(&res, &res, &mc->m);
    *out = res;
}

static void bi_modexp(BigInt *out, const BigInt *base, const BigInt *exp, const BigInt *mod) {
    MontCtx mc;
    mont_init(&mc, mod);
    BigInt bmod, bmont, acc, one;
    bi_mod(&bmod, base, mod);
    mont_mul(&bmont, &bmod, &mc.r2, &mc);
    bi_zero(&one); one.d[0] = 1; one.n = 1;
    mont_mul(&acc, &one, &mc.r2, &mc);
    int bits = bi_bitlen(exp);
    for (int i = bits - 1; i >= 0; i--) {
        mont_mul(&acc, &acc, &acc, &mc);
        if (bi_getbit(exp, i)) mont_mul(&acc, &acc, &bmont, &mc);
    }
    mont_mul(out, &acc, &one, &mc);
}

/* ===================== Minimal ASN.1 DER Reader & Writer ===================== */
static int der_read_tlv(const uint8_t *p, size_t len, uint8_t *tag, const uint8_t **val, size_t *vlen, size_t *total) {
    if (len < 2) return -1;
    *tag = p[0];
    size_t l = p[1], hdr = 2;
    if (l & 0x80) {
        size_t nb = l & 0x7f;
        if (nb == 0 || nb > 4 || 2 + nb > len) return -1;
        l = 0;
        for (size_t i = 0; i < nb; i++) l = (l << 8) | p[2 + i];
        hdr = 2 + nb;
    }
    if (hdr + l > len) return -1;
    *val = p + hdr;
    *vlen = l;
    *total = hdr + l;
    return 0;
}

static void der_put_tlv(Buf *b, uint8_t tag, const uint8_t *val, size_t len) {
    buf_putc(b, tag);
    if (len < 128) {
        buf_putc(b, (uint8_t)len);
    } else {
        uint8_t lb[8];
        int nb = 0;
        size_t t = len;
        while (t > 0) { lb[nb++] = (uint8_t)(t & 0xff); t >>= 8; }
        buf_putc(b, (uint8_t)(0x80 | nb));
        for (int i = nb - 1; i >= 0; i--) buf_putc(b, lb[i]);
    }
    buf_put(b, val, len);
}

static Buf der_wrap(uint8_t tag, const uint8_t *val, size_t len) {
    Buf b; buf_init(&b); der_put_tlv(&b, tag, val, len); return b;
}

static void der_put_oid(Buf *b, const uint32_t *arcs, size_t n) {
    Buf v; buf_init(&v);
    buf_putc(&v, (uint8_t)(arcs[0] * 40 + arcs[1]));
    for (size_t i = 2; i < n; i++) {
        uint32_t x = arcs[i];
        uint8_t tmp[5]; int k = 0;
        tmp[k++] = (uint8_t)(x & 0x7f);
        while (x >>= 7) tmp[k++] = (uint8_t)((x & 0x7f) | 0x80);
        for (int j = k - 1; j >= 0; j--) buf_putc(&v, tmp[j]);
    }
    der_put_tlv(b, 0x06, v.data, v.len);
    buf_free(&v);
}

static void der_put_int_u32(Buf *b, uint32_t x) {
    uint8_t tmp[5]; int k = 0;
    do { tmp[k++] = (uint8_t)(x & 0xff); x >>= 8; } while (x > 0);
    if (tmp[k - 1] & 0x80) tmp[k++] = 0;
    uint8_t rev[5];
    for (int i = 0; i < k; i++) rev[i] = tmp[k - 1 - i];
    der_put_tlv(b, 0x02, rev, (size_t)k);
}

/* Parse PKCS#1 RSAPrivateKey DER (or unwrap PKCS#8 PrivateKeyInfo DER) */
typedef struct {
    BigInt n, p, q, dp, dq, qinv;
    size_t mod_bytes;
} RsaKey;

static int rsa_load_der(const uint8_t *der, size_t len, RsaKey *rk) {
    uint8_t tag; const uint8_t *val; size_t vlen, tot;
    if (der_read_tlv(der, len, &tag, &val, &vlen, &tot) != 0 || tag != 0x30) return -1;
    /* Check if PKCS#8: SEQUENCE { INTEGER 0, AlgorithmIdentifier (SEQUENCE), OCTET STRING (PKCS#1) } */
    const uint8_t *cur = val; size_t rem = vlen;
    uint8_t t1, t2; const uint8_t *v1, *v2; size_t l1, l2, s1, s2;
    if (der_read_tlv(cur, rem, &t1, &v1, &l1, &s1) != 0 || t1 != 0x02) return -1;
    if (der_read_tlv(cur + s1, rem - s1, &t2, &v2, &l2, &s2) != 0) return -1;
    if (t2 == 0x30) {
        /* PKCS#8 wrapper -> skip algId, read OCTET STRING containing PKCS#1 */
        uint8_t t3; const uint8_t *v3; size_t l3, s3;
        if (der_read_tlv(cur + s1 + s2, rem - s1 - s2, &t3, &v3, &l3, &s3) != 0 || t3 != 0x04) return -1;
        return rsa_load_der(v3, l3, rk);
    }
    /* PKCS#1: version, n, e, d, p, q, dp, dq, qinv */
    const uint8_t *vals[9]; size_t lens[9];
    for (int i = 0; i < 9; i++) {
        uint8_t ti; size_t si;
        if (der_read_tlv(cur, rem, &ti, &vals[i], &lens[i], &si) != 0 || ti != 0x02) return -1;
        cur += si; rem -= si;
    }
    bi_from_be(&rk->n, vals[1], lens[1]);
    bi_from_be(&rk->p, vals[4], lens[4]);
    bi_from_be(&rk->q, vals[5], lens[5]);
    bi_from_be(&rk->dp, vals[6], lens[6]);
    bi_from_be(&rk->dq, vals[7], lens[7]);
    bi_from_be(&rk->qinv, vals[8], lens[8]);
    rk->mod_bytes = (size_t)((bi_bitlen(&rk->n) + 7) / 8);
    return 0;
}

static void rsa_sign_sha256(const RsaKey *rk, const uint8_t digest[32], uint8_t *sig_out) {
    /* RSASSA-PKCS1-v1_5 EMSA-PKCS1-v1_5 with SHA-256 DigestInfo */
    static const uint8_t kSha256Prefix[19] = {
        0x30, 0x31, 0x30, 0x0d, 0x06, 0x09,
        0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x01,
        0x05, 0x00, 0x04, 0x20
    };
    size_t k = rk->mod_bytes;
    uint8_t *em = (uint8_t *)malloc(k);
    if (!em) exit(1);
    size_t tlen = sizeof(kSha256Prefix) + 32;
    size_t ps = k - tlen - 3;
    em[0] = 0x00; em[1] = 0x01;
    memset(em + 2, 0xff, ps);
    em[2 + ps] = 0x00;
    memcpy(em + 3 + ps, kSha256Prefix, sizeof(kSha256Prefix));
    memcpy(em + 3 + ps + sizeof(kSha256Prefix), digest, 32);

    BigInt m, m1, m2, h, tmp, s;
    bi_from_be(&m, em, k);
    free(em);
    bi_modexp(&m1, &m, &rk->dp, &rk->p);
    bi_modexp(&m2, &m, &rk->dq, &rk->q);
    /* h = qinv * (m1 - m2 mod p) mod p */
    BigInt m2p; bi_mod(&m2p, &m2, &rk->p);
    BigInt diff;
    if (bi_cmp(&m1, &m2p) >= 0) bi_sub(&diff, &m1, &m2p);
    else { bi_add(&tmp, &m1, &rk->p); bi_sub(&diff, &tmp, &m2p); }
    bi_mul(&tmp, &rk->qinv, &diff);
    bi_mod(&h, &tmp, &rk->p);
    /* s = m2 + h * q */
    bi_mul(&tmp, &h, &rk->q);
    bi_add(&s, &m2, &tmp);
    bi_to_be(&s, sig_out, k);
}

/* Extract raw DER issuer & serialNumber TLVs from an X.509 certificate DER */
static int cert_extract_issuer_serial(const uint8_t *cert, size_t len,
                                      const uint8_t **issuer_tlv, size_t *issuer_len,
                                      const uint8_t **serial_tlv, size_t *serial_len) {
    uint8_t tag; const uint8_t *val; size_t vlen, tot;
    if (der_read_tlv(cert, len, &tag, &val, &vlen, &tot) != 0 || tag != 0x30) return -1;
    /* tbsCertificate */
    if (der_read_tlv(val, vlen, &tag, &val, &vlen, &tot) != 0 || tag != 0x30) return -1;
    const uint8_t *cur = val; size_t rem = vlen;
    /* optional [0] version */
    if (der_read_tlv(cur, rem, &tag, &val, &vlen, &tot) != 0) return -1;
    if (tag == 0xa0) { cur += tot; rem -= tot; }
    /* serialNumber (INTEGER) */
    if (der_read_tlv(cur, rem, &tag, &val, &vlen, &tot) != 0 || tag != 0x02) return -1;
    *serial_tlv = cur; *serial_len = tot;
    cur += tot; rem -= tot;
    /* signature AlgorithmIdentifier */
    if (der_read_tlv(cur, rem, &tag, &val, &vlen, &tot) != 0 || tag != 0x30) return -1;
    cur += tot; rem -= tot;
    /* issuer (Name SEQUENCE) */
    if (der_read_tlv(cur, rem, &tag, &val, &vlen, &tot) != 0 || tag != 0x30) return -1;
    *issuer_tlv = cur; *issuer_len = tot;
    return 0;
}

/* ===================== Recursive File Scanner ===================== */
typedef struct {
    char *rel;      /* POSIX relative path from pkg_dir */
    char *full;     /* Full path */
    char *name;     /* Basename */
    size_t size;
} FileEntry;

typedef struct {
    FileEntry *items;
    size_t len, cap;
} FileList;

static void fl_add(FileList *fl, const char *rel, const char *full, const char *name, size_t sz) {
    if (fl->len == fl->cap) {
        fl->cap = fl->cap ? fl->cap * 2 : 64;
        fl->items = (FileEntry *)realloc(fl->items, fl->cap * sizeof(FileEntry));
        if (!fl->items) exit(1);
    }
    fl->items[fl->len].rel = strdup(rel);
    fl->items[fl->len].full = strdup(full);
    fl->items[fl->len].name = strdup(name);
    fl->items[fl->len].size = sz;
    fl->len++;
}

static void fl_free(FileList *fl) {
    for (size_t i = 0; i < fl->len; i++) {
        free(fl->items[i].rel); free(fl->items[i].full); free(fl->items[i].name);
    }
    free(fl->items);
}

static int cmp_fe_rel(const void *a, const void *b) {
    return strcmp(((const FileEntry *)a)->rel, ((const FileEntry *)b)->rel);
}

static void scan_dir_rec(const char *root, const char *rel_prefix, const char *skip_cat, FileList *fl) {
    char dirpath[1024];
    if (rel_prefix[0]) snprintf(dirpath, sizeof(dirpath), "%s/%s", root, rel_prefix);
    else snprintf(dirpath, sizeof(dirpath), "%s", root);
    DIR *d = opendir(dirpath);
    if (!d) return;
    struct dirent *de;
    while ((de = readdir(d)) != NULL) {
        if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) continue;
        char rel[1024], full[1024];
        if (rel_prefix[0]) snprintf(rel, sizeof(rel), "%s/%s", rel_prefix, de->d_name);
        else snprintf(rel, sizeof(rel), "%s", de->d_name);
        snprintf(full, sizeof(full), "%s/%s", root, rel);
        struct stat st;
        if (stat(full, &st) != 0) continue;
        if (S_ISDIR(st.st_mode)) {
            /* Exclude helper/tooling directories (e.g. top-level tools/ or dotfiles) from INF/CAT */
            if (!rel_prefix[0] && (strcasecmp(de->d_name, "tools") == 0 || de->d_name[0] == '.' || de->d_name[0] == '_')) {
                continue;
            }
            scan_dir_rec(root, rel, skip_cat, fl);
        } else if (S_ISREG(st.st_mode)) {
            if (skip_cat && !rel_prefix[0] && strcasecmp(de->d_name, skip_cat) == 0) continue;
            size_t nl = strlen(de->d_name);
            if (nl >= 4 && strcasecmp(de->d_name + nl - 4, ".pnf") == 0) continue;
            if (!rel_prefix[0]) {
                if (nl >= 3 && strcasecmp(de->d_name + nl - 3, ".sh") == 0) continue;
                if (strcasecmp(de->d_name, "manifest.txt") == 0) continue;
            }
            fl_add(fl, rel, full, de->d_name, (size_t)st.st_size);
        }
    }
    closedir(d);
}

/* ===================== Catalog Builder & Signer ===================== */
static int cmp_buf_lex(const void *a, const void *b) {
    const Buf *x = (const Buf *)a, *y = (const Buf *)b;
    size_t m = x->len < y->len ? x->len : y->len;
    int r = memcmp(x->data, y->data, m);
    if (r != 0) return r;
    return (x->len > y->len) - (x->len < y->len);
}

static Buf make_attr(const uint32_t *oid, size_t oid_n, const uint8_t *val, size_t val_len) {
    Buf inner; buf_init(&inner);
    der_put_oid(&inner, oid, oid_n);
    der_put_tlv(&inner, 0x31, val, val_len);
    Buf out = der_wrap(0x30, inner.data, inner.len);
    buf_free(&inner);
    return out;
}

static Buf make_cat_name_value(const char *name, const char *value) {
    static const uint32_t kOid[] = {1,3,6,1,4,1,311,12,2,1};
    Buf bmp, utf16le, inner;
    buf_init(&bmp); buf_init(&utf16le); buf_init(&inner);
    for (const char *p = name; *p; p++) { buf_putc(&bmp, 0); buf_putc(&bmp, (uint8_t)*p); }
    for (const char *p = value; *p; p++) { buf_putc(&utf16le, (uint8_t)*p); buf_putc(&utf16le, 0); }
    buf_putc(&utf16le, 0); buf_putc(&utf16le, 0);
    der_put_tlv(&inner, 0x1e, bmp.data, bmp.len);      /* BMPString */
    der_put_int_u32(&inner, 0x10010001u);
    der_put_tlv(&inner, 0x04, utf16le.data, utf16le.len);
    Buf seq = der_wrap(0x30, inner.data, inner.len);
    Buf out = make_attr(kOid, 10, seq.data, seq.len);
    buf_free(&bmp); buf_free(&utf16le); buf_free(&inner); buf_free(&seq);
    return out;
}

static Buf make_sip_indirect(int is_pe, int is_sha256, const uint8_t *digest, size_t dlen) {
    static const uint32_t kFlatOid[] = {1,3,6,1,4,1,311,2,1,25};
    static const uint32_t kPeOid[]   = {1,3,6,1,4,1,311,2,1,15};
    static const uint32_t kSha1Oid[]   = {1,3,14,3,2,26};
    static const uint32_t kSha256Oid[] = {2,16,840,1,101,3,4,2,1};
    static const uint8_t kFlatTail[] = {0xa2,0x02,0x80,0x00};
    static const uint8_t kPeTail[]   = {0x03,0x02,0x00,0x00,0xa0,0x04,0xa2,0x02,0x80,0x00};

    Buf sip_inner, sip_seq, alg_inner, alg_seq, di_inner, di_seq, out_inner;
    buf_init(&sip_inner); buf_init(&alg_inner); buf_init(&di_inner); buf_init(&out_inner);
    if (is_pe) {
        der_put_oid(&sip_inner, kPeOid, 10);
        der_put_tlv(&sip_inner, 0x30, kPeTail, sizeof(kPeTail));
    } else {
        der_put_oid(&sip_inner, kFlatOid, 10);
        buf_put(&sip_inner, kFlatTail, sizeof(kFlatTail));
    }
    sip_seq = der_wrap(0x30, sip_inner.data, sip_inner.len);

    if (is_sha256) der_put_oid(&alg_inner, kSha256Oid, 9);
    else           der_put_oid(&alg_inner, kSha1Oid, 6);
    der_put_tlv(&alg_inner, 0x05, NULL, 0);
    alg_seq = der_wrap(0x30, alg_inner.data, alg_inner.len);

    buf_put(&di_inner, alg_seq.data, alg_seq.len);
    der_put_tlv(&di_inner, 0x04, digest, dlen);
    di_seq = der_wrap(0x30, di_inner.data, di_inner.len);

    buf_put(&out_inner, sip_seq.data, sip_seq.len);
    buf_put(&out_inner, di_seq.data, di_seq.len);
    Buf out = der_wrap(0x30, out_inner.data, out_inner.len);
    buf_free(&sip_inner); buf_free(&sip_seq); buf_free(&alg_inner);
    buf_free(&alg_seq); buf_free(&di_inner); buf_free(&di_seq); buf_free(&out_inner);
    return out;
}

typedef struct {
    uint8_t digest[32];
    size_t dlen;
    Buf encoded;
} CatMember;

static int cmp_cat_member(const void *a, const void *b) {
    const CatMember *x = (const CatMember *)a, *y = (const CatMember *)b;
    size_t m = x->dlen < y->dlen ? x->dlen : y->dlen;
    int r = memcmp(x->digest, y->digest, m);
    if (r != 0) return r;
    return (x->dlen > y->dlen) - (x->dlen < y->dlen);
}

static Buf make_cat_member_enc(const char *fname, int is_pe, int is_sha256, const uint8_t *digest, size_t dlen) {
    static const uint32_t kMemberInfoOid[] = {1,3,6,1,4,1,311,12,2,3};
    static const uint32_t kIndirectOid[]   = {1,3,6,1,4,1,311,2,1,4};
    uint8_t mi_val[2] = { is_pe ? 0x80 : 0x82, 0x00 };
    Buf sip = make_sip_indirect(is_pe, is_sha256, digest, dlen);
    Buf vals[4];
    vals[0] = make_cat_name_value("File", fname);
    vals[1] = make_cat_name_value("OSAttr", "2:10.0");
    vals[2] = make_attr(kMemberInfoOid, 10, mi_val, 2);
    vals[3] = make_attr(kIndirectOid, 10, sip.data, sip.len);
    qsort(vals, 4, sizeof(Buf), cmp_buf_lex);
    Buf set_inner, mem_inner;
    buf_init(&set_inner); buf_init(&mem_inner);
    for (int i = 0; i < 4; i++) { buf_put(&set_inner, vals[i].data, vals[i].len); buf_free(&vals[i]); }
    buf_free(&sip);
    der_put_tlv(&mem_inner, 0x04, digest, dlen);
    der_put_tlv(&mem_inner, 0x31, set_inner.data, set_inner.len);
    Buf out = der_wrap(0x30, mem_inner.data, mem_inner.len);
    buf_free(&set_inner); buf_free(&mem_inner);
    return out;
}

static int is_pe_name(const char *name) {
    size_t l = strlen(name);
    if (l < 4) return 0;
    const char *e = name + l - 4;
    return strcasecmp(e, ".sys") == 0 || strcasecmp(e, ".dll") == 0 || strcasecmp(e, ".exe") == 0;
}

static int cmd_sign_cat(const char *pkg_dir, const char *cat_name, const char *cert_path, const char *key_path) {
    size_t cert_len = 0, key_len = 0;
    uint8_t *cert_der = read_all(cert_path, &cert_len);
    uint8_t *key_der  = read_all(key_path, &key_len);
    if (!cert_der || !key_der) {
        fprintf(stderr, "ERROR: cannot read cert/key DER\n");
        return 1;
    }
    const uint8_t *issuer_tlv = NULL, *serial_tlv = NULL;
    size_t issuer_len = 0, serial_len = 0;
    if (cert_extract_issuer_serial(cert_der, cert_len, &issuer_tlv, &issuer_len, &serial_tlv, &serial_len) != 0) {
        fprintf(stderr, "ERROR: invalid X.509 cert DER\n");
        return 1;
    }
    RsaKey rk;
    if (rsa_load_der(key_der, key_len, &rk) != 0) {
        fprintf(stderr, "ERROR: invalid RSA private key DER\n");
        return 1;
    }

    FileList fl = {0};
    scan_dir_rec(pkg_dir, "", cat_name, &fl);
    qsort(fl.items, fl.len, sizeof(FileEntry), cmp_fe_rel);

    CatMember *mems = (CatMember *)calloc(fl.len * 2 + 1, sizeof(CatMember));
    size_t mem_n = 0;
    size_t non_zero_files = 0;
    for (size_t i = 0; i < fl.len; i++) {
        if (fl.items[i].size == 0) continue;
        non_zero_files++;
        size_t flen = 0;
        uint8_t *raw = read_all(fl.items[i].full, &flen);
        if (!raw) { fprintf(stderr, "ERROR: cannot read %s\n", fl.items[i].full); return 1; }
        int is_pe = is_pe_name(fl.items[i].name);
        uint8_t d1[20], d2[32];
        if (is_pe) {
            if (pe_authenticode_hashes(raw, flen, d1, d2) != 0) {
                fprintf(stderr, "ERROR: invalid PE image %s\n", fl.items[i].full);
                free(raw); return 1;
            }
        } else {
            sha1_oneshot(raw, flen, d1);
            sha256_oneshot(raw, flen, d2);
        }
        free(raw);

        /* Add SHA-1 and SHA-256 entries, skipping duplicate digests */
        for (int pass = 0; pass < 2; pass++) {
            const uint8_t *d = pass ? d2 : d1;
            size_t dl = pass ? 32 : 20;
            int dup = 0;
            for (size_t j = 0; j < mem_n; j++) {
                if (mems[j].dlen == dl && memcmp(mems[j].digest, d, dl) == 0) { dup = 1; break; }
            }
            if (!dup) {
                memcpy(mems[mem_n].digest, d, dl);
                mems[mem_n].dlen = dl;
                mems[mem_n].encoded = make_cat_member_enc(fl.items[i].name, is_pe, pass, d, dl);
                mem_n++;
            }
        }
    }
    qsort(mems, mem_n, sizeof(CatMember), cmp_cat_member);

    /* Build CTL (CertificateTrustList) */
    static const uint32_t kUsageOid[]  = {1,3,6,1,4,1,311,12,1,1};
    static const uint32_t kSubjAlgOid[] = {1,3,6,1,4,1,311,12,1,3};
    static const uint32_t kCtlOid[]    = {1,3,6,1,4,1,311,10,1};
    static const uint32_t kPkcs7SdOid[]= {1,2,840,113549,1,7,2};
    static const uint32_t kSha256Oid[] = {2,16,840,1,101,3,4,2,1};
    static const uint32_t kRsaOid[]    = {1,2,840,113549,1,1,1};
    static const uint32_t kCtAttrOid[] = {1,2,840,113549,1,9,3};
    static const uint32_t kMdAttrOid[] = {1,2,840,113549,1,9,4};
    static const uint32_t kStAttrOid[] = {1,2,840,113549,1,9,5};
    static const uint32_t kSpcStmtOid[]= {1,3,6,1,4,1,311,2,1,11};
    static const uint32_t kIndSignOid[]= {1,3,6,1,4,1,311,2,1,21};

    time_t now = time(NULL);
    struct tm gmt;
    gmtime_r(&now, &gmt);
    char utctime[16];
    snprintf(utctime, sizeof(utctime), "%02d%02d%02d%02d%02d%02dZ",
             gmt.tm_year % 100, gmt.tm_mon + 1, gmt.tm_mday, gmt.tm_hour, gmt.tm_min, gmt.tm_sec);

    /* Deterministic 16-byte listIdentifier from first digest + timestamp */
    uint8_t list_id[16];
    {
        Sha256Ctx lc; sha256_init(&lc);
        sha256_update(&lc, (const uint8_t *)utctime, 13);
        sha256_update(&lc, (const uint8_t *)cat_name, strlen(cat_name));
        if (mem_n > 0) sha256_update(&lc, mems[0].digest, mems[0].dlen);
        uint8_t h[32]; sha256_final(&lc, h);
        memcpy(list_id, h, 16);
    }

    Buf usage_in; buf_init(&usage_in); der_put_oid(&usage_in, kUsageOid, 10);
    Buf subj_alg_in; buf_init(&subj_alg_in); der_put_oid(&subj_alg_in, kSubjAlgOid, 10); der_put_tlv(&subj_alg_in, 0x05, NULL, 0);
    Buf mem_list_in; buf_init(&mem_list_in);
    for (size_t i = 0; i < mem_n; i++) {
        buf_put(&mem_list_in, mems[i].encoded.data, mems[i].encoded.len);
        buf_free(&mems[i].encoded);
    }
    free(mems);

    Buf ctl_in; buf_init(&ctl_in);
    der_put_tlv(&ctl_in, 0x30, usage_in.data, usage_in.len);
    der_put_tlv(&ctl_in, 0x04, list_id, 16);
    der_put_tlv(&ctl_in, 0x17, (const uint8_t *)utctime, 13);
    der_put_tlv(&ctl_in, 0x30, subj_alg_in.data, subj_alg_in.len);
    der_put_tlv(&ctl_in, 0x30, mem_list_in.data, mem_list_in.len);
    Buf ctl_tlv = der_wrap(0x30, ctl_in.data, ctl_in.len);
    buf_free(&usage_in); buf_free(&subj_alg_in); buf_free(&mem_list_in);

    /* PKCS#7 messageDigest hashes the *content* octets of CTL (ctl_in, without outer 0x30 len)! */
    uint8_t ctl_digest[32];
    sha256_oneshot(ctl_in.data, ctl_in.len, ctl_digest);
    buf_free(&ctl_in);

    /* AuthenticatedAttributes (4 attributes, sorted by DER encoding) */
    Buf ct_val; buf_init(&ct_val); der_put_oid(&ct_val, kCtlOid, 9);
    Buf st_val; buf_init(&st_val); der_put_tlv(&st_val, 0x17, (const uint8_t *)utctime, 13);
    Buf spc_seq_in; buf_init(&spc_seq_in); der_put_oid(&spc_seq_in, kIndSignOid, 10);
    Buf spc_val = der_wrap(0x30, spc_seq_in.data, spc_seq_in.len);
    Buf md_val; buf_init(&md_val); der_put_tlv(&md_val, 0x04, ctl_digest, 32);

    Buf attrs[4];
    attrs[0] = make_attr(kCtAttrOid, 7, ct_val.data, ct_val.len);
    attrs[1] = make_attr(kStAttrOid, 7, st_val.data, st_val.len);
    attrs[2] = make_attr(kSpcStmtOid, 10, spc_val.data, spc_val.len);
    attrs[3] = make_attr(kMdAttrOid, 7, md_val.data, md_val.len);
    buf_free(&ct_val); buf_free(&st_val); buf_free(&spc_seq_in); buf_free(&spc_val); buf_free(&md_val);
    qsort(attrs, 4, sizeof(Buf), cmp_buf_lex);

    Buf attrs_in; buf_init(&attrs_in);
    for (int i = 0; i < 4; i++) { buf_put(&attrs_in, attrs[i].data, attrs[i].len); buf_free(&attrs[i]); }
    /* Sign SET OF Attribute (0x31 <len> attrs_in) */
    Buf attrs_set_for_sig = der_wrap(0x31, attrs_in.data, attrs_in.len);
    uint8_t attr_digest[32];
    sha256_oneshot(attrs_set_for_sig.data, attrs_set_for_sig.len, attr_digest);
    buf_free(&attrs_set_for_sig);

    uint8_t *sig = (uint8_t *)malloc(rk.mod_bytes);
    if (!sig) exit(1);
    rsa_sign_sha256(&rk, attr_digest, sig);

    /* Build SignerInfo */
    Buf sha256_alg_in; buf_init(&sha256_alg_in); der_put_oid(&sha256_alg_in, kSha256Oid, 9); der_put_tlv(&sha256_alg_in, 0x05, NULL, 0);
    Buf sha256_alg = der_wrap(0x30, sha256_alg_in.data, sha256_alg_in.len);
    Buf rsa_alg_in; buf_init(&rsa_alg_in); der_put_oid(&rsa_alg_in, kRsaOid, 7); der_put_tlv(&rsa_alg_in, 0x05, NULL, 0);
    Buf rsa_alg = der_wrap(0x30, rsa_alg_in.data, rsa_alg_in.len);
    Buf ias_in; buf_init(&ias_in); buf_put(&ias_in, issuer_tlv, issuer_len); buf_put(&ias_in, serial_tlv, serial_len);

    Buf si_in; buf_init(&si_in);
    der_put_int_u32(&si_in, 1);
    der_put_tlv(&si_in, 0x30, ias_in.data, ias_in.len);
    buf_put(&si_in, sha256_alg.data, sha256_alg.len);
    der_put_tlv(&si_in, 0xa0, attrs_in.data, attrs_in.len); /* [0] IMPLICIT authenticatedAttributes */
    buf_put(&si_in, rsa_alg.data, rsa_alg.len);
    der_put_tlv(&si_in, 0x04, sig, rk.mod_bytes);
    Buf signer_info = der_wrap(0x30, si_in.data, si_in.len);
    free(sig);
    buf_free(&sha256_alg_in); buf_free(&rsa_alg_in); buf_free(&ias_in); buf_free(&attrs_in); buf_free(&si_in);

    /* EncapsulatedContentInfo */
    Buf eci_in; buf_init(&eci_in);
    der_put_oid(&eci_in, kCtlOid, 9);
    der_put_tlv(&eci_in, 0xa0, ctl_tlv.data, ctl_tlv.len);
    Buf eci = der_wrap(0x30, eci_in.data, eci_in.len);
    buf_free(&ctl_tlv); buf_free(&eci_in);

    /* SignedData */
    Buf sd_in; buf_init(&sd_in);
    der_put_int_u32(&sd_in, 1);
    der_put_tlv(&sd_in, 0x31, sha256_alg.data, sha256_alg.len);
    buf_put(&sd_in, eci.data, eci.len);
    der_put_tlv(&sd_in, 0xa0, cert_der, cert_len); /* [0] IMPLICIT certificates */
    der_put_tlv(&sd_in, 0x31, signer_info.data, signer_info.len);
    Buf sd = der_wrap(0x30, sd_in.data, sd_in.len);
    buf_free(&sha256_alg); buf_free(&rsa_alg); buf_free(&eci); buf_free(&signer_info); buf_free(&sd_in);

    /* ContentInfo */
    Buf ci_in; buf_init(&ci_in);
    der_put_oid(&ci_in, kPkcs7SdOid, 7);
    der_put_tlv(&ci_in, 0xa0, sd.data, sd.len);
    Buf cat_der = der_wrap(0x30, ci_in.data, ci_in.len);
    buf_free(&sd); buf_free(&ci_in);

    char out_path[1024];
    snprintf(out_path, sizeof(out_path), "%s/%s", pkg_dir, cat_name);
    FILE *of = fopen(out_path, "wb");
    if (!of || fwrite(cat_der.data, 1, cat_der.len, of) != cat_der.len) {
        fprintf(stderr, "ERROR: write failed: %s\n", out_path);
        if (of) fclose(of);
        return 1;
    }
    fclose(of);
    printf("[CAT] %s: %zu files, %zu entries, %zu bytes\n", out_path, non_zero_files, mem_n, cat_der.len);

    buf_free(&cat_der);
    fl_free(&fl);
    free(cert_der);
    free(key_der);
    return 0;
}

/* ===================== INF Updater (gen-inf) ===================== */
static uint32_t fnv1a32_lower(const char *s) {
    uint32_t h = 2166136261u;
    for (; *s; s++) {
        uint8_t c = (uint8_t)(*s == '\\' ? '/' : tolower((unsigned char)*s));
        h ^= c;
        h *= 16777619u;
    }
    return h;
}

static void trim_cr(char *s) {
    size_t l = strlen(s);
    while (l > 0 && (s[l-1] == '\r' || s[l-1] == '\n')) s[--l] = 0;
}

static int ci_starts_with(const char *s, const char *pfx) {
    while (*pfx) {
        if (tolower((unsigned char)*s) != tolower((unsigned char)*pfx)) return 0;
        s++; pfx++;
    }
    return 1;
}

/* Rename colliding basenames inside <pkg_dir> so SourceDisksFiles basenames are globally unique */
static void dedup_basenames(const char *pkg_dir, const char *skip_inf, const char *skip_cat) {
    FileList fl = {0};
    scan_dir_rec(pkg_dir, "", skip_cat, &fl);
    /* Count lowercase basenames */
    int *dup = (int *)calloc(fl.len ? fl.len : 1, sizeof(int));
    for (size_t i = 0; i < fl.len; i++) {
        if (skip_inf && strcasecmp(fl.items[i].rel, skip_inf) == 0) continue;
        for (size_t j = i + 1; j < fl.len; j++) {
            if (strcasecmp(fl.items[i].name, fl.items[j].name) == 0) {
                dup[i] = 1; dup[j] = 1;
            }
        }
    }
    for (size_t i = 0; i < fl.len; i++) {
        if (!dup[i]) continue;
        /* Only rename colliding files inside subdirectories, never root binaries or ro/pd/*.jsn */
        const char *slash = strrchr(fl.items[i].rel, '/');
        if (!slash) continue;
        if (ci_starts_with(fl.items[i].rel, "ro/pd/")) continue;
        /* Compute FNV-1a32 relative to ro/rfs/ if under ro/rfs/, else full rel */
        const char *hash_key = fl.items[i].rel;
        if (ci_starts_with(hash_key, "ro/rfs/")) hash_key += 7;
        uint32_t h = fnv1a32_lower(hash_key);
        const char *dot = strrchr(fl.items[i].name, '.');
        char newname[512];
        if (dot) {
            size_t stem_len = (size_t)(dot - fl.items[i].name);
            snprintf(newname, sizeof(newname), "%.*s_%08x%s", (int)stem_len, fl.items[i].name, h, dot);
        } else {
            snprintf(newname, sizeof(newname), "%s_%08x", fl.items[i].name, h);
        }
        char newfull[1024];
        size_t dir_len = (size_t)(slash - fl.items[i].rel);
        snprintf(newfull, sizeof(newfull), "%s/%.*s/%s", pkg_dir, (int)dir_len, fl.items[i].rel, newname);
        if (rename(fl.items[i].full, newfull) != 0) {
            fprintf(stderr, "WARN: rename %s -> %s failed: %s\n", fl.items[i].full, newfull, strerror(errno));
        }
    }
    free(dup);
    fl_free(&fl);
}

static int cmd_gen_inf(const char *pkg_dir, const char *base_inf_path, const char *out_inf_path, const char *cat_name) {
    /* First strip any 0-byte files under pkg_dir (Windows CAT/INF reject 0-byte entries) */
    FileList fl0 = {0};
    scan_dir_rec(pkg_dir, "", cat_name, &fl0);
    for (size_t i = 0; i < fl0.len; i++) {
        if (fl0.items[i].size == 0) remove(fl0.items[i].full);
    }
    fl_free(&fl0);

    const char *inf_base = strrchr(out_inf_path, '/');
    inf_base = inf_base ? inf_base + 1 : out_inf_path;
    dedup_basenames(pkg_dir, inf_base, cat_name);

    /* Read base INF (UTF-8/ASCII) */
    size_t blen = 0;
    uint8_t *braw = read_all(base_inf_path, &blen);
    if (!braw) { fprintf(stderr, "ERROR: cannot read %s\n", base_inf_path); return 1; }
    /* Strip UTF-8 BOM if present */
    char *btxt = (char *)braw;
    if (blen >= 3 && braw[0] == 0xef && braw[1] == 0xbb && braw[2] == 0xbf) { btxt += 3; blen -= 3; }

    /* Collect existing filenames already in base INF [SourceDisksFiles] */
    char **existing = NULL; size_t ex_n = 0, ex_cap = 0;
    {
        char *copy = strdup(btxt);
        int in_sdf = 0;
        for (char *ln = strtok(copy, "\n"); ln; ln = strtok(NULL, "\n")) {
            trim_cr(ln);
            char *s = ln; while (*s == ' ' || *s == '\t') s++;
            if (*s == '[') { in_sdf = (strcasecmp(s, "[SourceDisksFiles]") == 0); continue; }
            if (in_sdf && *s && *s != ';') {
                char *eq = strchr(s, '=');
                if (eq) {
                    *eq = 0;
                    char *e = eq - 1;
                    while (e >= s && (*e == ' ' || *e == '\t' || *e == '"')) *e-- = 0;
                    while (*s == '"') s++;
                    if (ex_n == ex_cap) {
                        ex_cap = ex_cap ? ex_cap * 2 : 32;
                        existing = (char **)realloc(existing, ex_cap * sizeof(char *));
                    }
                    existing[ex_n++] = strdup(s);
                }
            }
        }
        free(copy);
    }

    /* Scan all files in pkg_dir; find extra files not already in base INF */
    FileList fl = {0};
    scan_dir_rec(pkg_dir, "", cat_name, &fl);
    qsort(fl.items, fl.len, sizeof(FileEntry), cmp_fe_rel);

    typedef struct { char *dir_win; char **files; size_t n, cap; } DirGroup;
    DirGroup *groups = NULL; size_t gn = 0, gcap = 0;

    for (size_t i = 0; i < fl.len; i++) {
        if (strcasecmp(fl.items[i].name, inf_base) == 0) continue;
        int already = 0;
        for (size_t j = 0; j < ex_n; j++) {
            if (strcasecmp(existing[j], fl.items[i].name) == 0) { already = 1; break; }
        }
        if (already) continue;

        char dir_win[512];
        const char *sl = strrchr(fl.items[i].rel, '/');
        if (!sl) {
            dir_win[0] = 0;
        } else {
            size_t dl = (size_t)(sl - fl.items[i].rel);
            if (dl >= sizeof(dir_win)) dl = sizeof(dir_win) - 1;
            memcpy(dir_win, fl.items[i].rel, dl);
            dir_win[dl] = 0;
            for (size_t k = 0; k < dl; k++) if (dir_win[k] == '/') dir_win[k] = '\\';
        }
        size_t gi = gn;
        for (size_t k = 0; k < gn; k++) {
            if (strcasecmp(groups[k].dir_win, dir_win) == 0) { gi = k; break; }
        }
        if (gi == gn) {
            if (gn == gcap) {
                gcap = gcap ? gcap * 2 : 32;
                groups = (DirGroup *)realloc(groups, gcap * sizeof(DirGroup));
            }
            groups[gn].dir_win = strdup(dir_win);
            groups[gn].files = NULL; groups[gn].n = groups[gn].cap = 0;
            gn++;
        }
        DirGroup *g = &groups[gi];
        if (g->n == g->cap) {
            g->cap = g->cap ? g->cap * 2 : 16;
            g->files = (char **)realloc(g->files, g->cap * sizeof(char *));
        }
        g->files[g->n++] = strdup(fl.items[i].name);
    }

    /* Emit merged INF */
    FILE *of = fopen(out_inf_path, "wb");
    if (!of) { fprintf(stderr, "ERROR: cannot write %s\n", out_inf_path); return 1; }

    char cur_sec[128] = "";
    char *copy = strdup(btxt);
    char *p = copy;
    int injected_copyfiles = 0;
    while (p) {
        char *nl = strchr(p, '\n');
        if (nl) *nl = 0;
        trim_cr(p);
        char *s = p; while (*s == ' ' || *s == '\t') s++;

        if (*s == '[') {
            /* Before leaving [DestinationDirs] or [SourceDisksFiles], inject extra entries */
            if (strcasecmp(cur_sec, "[DestinationDirs]") == 0 && gn > 0) {
                for (size_t i = 0; i < gn; i++) {
                    if (groups[i].dir_win[0])
                        fprintf(of, "DadaExtra%03zu=13,%s\r\n", i, groups[i].dir_win);
                    else
                        fprintf(of, "DadaExtra%03zu=13\r\n", i);
                }
            } else if (strcasecmp(cur_sec, "[SourceDisksFiles]") == 0 && gn > 0) {
                for (size_t i = 0; i < gn; i++) {
                    for (size_t j = 0; j < groups[i].n; j++) {
                        if (groups[i].dir_win[0])
                            fprintf(of, "%s=1,%s\r\n", groups[i].files[j], groups[i].dir_win);
                        else
                            fprintf(of, "%s=1\r\n", groups[i].files[j]);
                    }
                }
            }
            snprintf(cur_sec, sizeof(cur_sec), "%s", s);
            fprintf(of, "%s\r\n", p);
        } else if (!injected_copyfiles && gn > 0 && ci_starts_with(s, "CopyFiles")) {
            char *eq = strchr(s, '=');
            if (eq) {
                fprintf(of, "%s", p);
                for (size_t i = 0; i < gn; i++) fprintf(of, ",DadaExtra%03zu", i);
                fprintf(of, "\r\n");
                injected_copyfiles = 1;
            } else {
                fprintf(of, "%s\r\n", p);
            }
        } else {
            fprintf(of, "%s\r\n", p);
        }
        p = nl ? (nl + 1) : NULL;
    }
    /* In case [DestinationDirs] or [SourceDisksFiles] was the very last section */
    if (strcasecmp(cur_sec, "[DestinationDirs]") == 0 && gn > 0) {
        for (size_t i = 0; i < gn; i++) {
            if (groups[i].dir_win[0]) fprintf(of, "DadaExtra%03zu=13,%s\r\n", i, groups[i].dir_win);
            else fprintf(of, "DadaExtra%03zu=13\r\n", i);
        }
    } else if (strcasecmp(cur_sec, "[SourceDisksFiles]") == 0 && gn > 0) {
        for (size_t i = 0; i < gn; i++) {
            for (size_t j = 0; j < groups[i].n; j++) {
                if (groups[i].dir_win[0]) fprintf(of, "%s=1,%s\r\n", groups[i].files[j], groups[i].dir_win);
                else fprintf(of, "%s=1\r\n", groups[i].files[j]);
            }
        }
    }
    /* Append extra CopyFiles sections */
    for (size_t i = 0; i < gn; i++) {
        fprintf(of, "\r\n[DadaExtra%03zu]\r\n", i);
        for (size_t j = 0; j < groups[i].n; j++) fprintf(of, "%s\r\n", groups[i].files[j]);
    }
    fclose(of);

    size_t extra_total = 0;
    for (size_t i = 0; i < gn; i++) {
        extra_total += groups[i].n;
        for (size_t j = 0; j < groups[i].n; j++) free(groups[i].files[j]);
        free(groups[i].files); free(groups[i].dir_win);
    }
    free(groups);
    for (size_t i = 0; i < ex_n; i++) free(existing[i]);
    free(existing);
    free(copy);
    free(braw);
    fl_free(&fl);
    printf("[INF] %s: merged %zu extra files across %zu dirs\n", out_inf_path, extra_total, gn);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "Usage:\n"
                        "  %s gen-inf  <pkg_dir> <base_inf> <out_inf> <cat_name>\n"
                        "  %s sign-cat <pkg_dir> <cat_name> <cert.der> <key.der>\n", argv[0], argv[0]);
        return 2;
    }
    if (strcmp(argv[1], "gen-inf") == 0 && argc == 6) {
        return cmd_gen_inf(argv[2], argv[3], argv[4], argv[5]);
    }
    if (strcmp(argv[1], "sign-cat") == 0 && argc == 6) {
        return cmd_sign_cat(argv[2], argv[3], argv[4], argv[5]);
    }
    fprintf(stderr, "Invalid arguments\n");
    return 2;
}
