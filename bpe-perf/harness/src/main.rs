//! bpe-perf: tokbench's measurement protocol for one engine (tokenizers 1.0 `encode_into`).
//!
//! usage: bpe-perf <tokenizer.json> <corpus.txt>... [--reps N] [--chunk BYTES] [--max-chunks N]
//!                 [--loop SECS]   (profiling: encode the corpus repeatedly for SECS, no stats)
//!
//! Prints one line per corpus: `model corpus MB/s(median) min max tokens fnv-hash`.
//! The corpus is cut into `chunk`-byte documents; reps+1 disjoint slices: slice 0 warms
//! (so the word cache sees text first), each timed rep encodes unseen documents.
use std::time::Instant;
use tokenizers::{EncodeOptions, Token};

fn chunk(text: &str, chunk_bytes: usize, max_chunks: usize) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    while start < text.len() && out.len() < max_chunks {
        let mut end = (start + chunk_bytes).min(text.len());
        while end < text.len() && !text.is_char_boundary(end) {
            end += 1;
        }
        out.push(&text[start..end]);
        start = end;
    }
    out
}

fn fnv(hash: &mut u64, ids: &[Token]) {
    for t in ids {
        for b in t.id().to_le_bytes() {
            *hash ^= b as u64;
            *hash = hash.wrapping_mul(0x100000001b3);
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut pos = Vec::new();
    let (mut reps, mut chunk_bytes, mut max_chunks, mut loop_secs) = (11usize, 10 * 1024, 100_000usize, 0f64);
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--reps" => { reps = args[i + 1].parse().unwrap(); i += 1 }
            "--chunk" => { chunk_bytes = args[i + 1].parse().unwrap(); i += 1 }
            "--max-chunks" => { max_chunks = args[i + 1].parse().unwrap(); i += 1 }
            "--loop" => { loop_secs = args[i + 1].parse().unwrap(); i += 1 }
            a => pos.push(a.to_string()),
        }
        i += 1;
    }
    let model_path = &pos[0];
    let t0 = Instant::now();
    let tok = tokenizers::from_file(model_path).expect("load");
    let load_ms = t0.elapsed().as_secs_f64() * 1e3;
    let model = std::path::Path::new(model_path)
        .parent().and_then(|p| p.file_name()).map(|s| s.to_string_lossy().into_owned())
        .unwrap_or_else(|| model_path.clone());
    let opts = EncodeOptions::no_specials();
    let mut out: Vec<Token> = Vec::with_capacity(1 << 16);
    for corpus in &pos[1..] {
        let text = std::fs::read_to_string(corpus).expect("corpus");
        let chunks = chunk(&text, chunk_bytes, max_chunks);
        let cname = std::path::Path::new(corpus).file_stem().unwrap().to_string_lossy().into_owned();
        if loop_secs > 0.0 {
            let t = Instant::now();
            let mut n = 0usize;
            while t.elapsed().as_secs_f64() < loop_secs {
                for c in &chunks {
                    out.clear();
                    tok.encode_into(c, &opts, &mut out).unwrap();
                    std::hint::black_box(&out);
                    n += c.len();
                }
            }
            println!("{model} {cname} loop {:.1} MB/s", n as f64 / t.elapsed().as_secs_f64() / 1e6);
            continue;
        }
        let per = (chunks.len() / (reps + 1)).max(1);
        let slice = |i: usize| -> &[&str] {
            let s = (i * per) % chunks.len();
            &chunks[s..(s + per).min(chunks.len())]
        };
        for c in slice(0) {
            out.clear();
            tok.encode_into(c, &opts, &mut out).unwrap();
        }
        let mut rates = Vec::new();
        for r in 0..reps {
            let s = slice(r + 1);
            let b: usize = s.iter().map(|c| c.len()).sum();
            let t = Instant::now();
            for c in s {
                out.clear();
                tok.encode_into(c, &opts, &mut out).unwrap();
                std::hint::black_box(&out);
            }
            rates.push(b as f64 / t.elapsed().as_secs_f64() / 1e6);
        }
        rates.sort_by(|a, b| a.partial_cmp(b).unwrap());
        // verification over the whole corpus with a FRESH tokenizer state is not possible through
        // the public API (the word cache lives in a pooled scratch); ids do not depend on it.
        let mut h = 0xcbf29ce484222325u64;
        let mut ntok = 0usize;
        for c in &chunks {
            out.clear();
            tok.encode_into(c, &opts, &mut out).unwrap();
            ntok += out.len();
            fnv(&mut h, &out);
        }
        println!(
            "{model} {cname} {:.2} {:.2} {:.2} tokens={ntok} hash={h:016x} load_ms={load_ms:.0} bytes={}",
            rates[rates.len() / 2], rates[0], rates[rates.len() - 1],
            chunks.iter().map(|c| c.len()).sum::<usize>()
        );
    }
}
