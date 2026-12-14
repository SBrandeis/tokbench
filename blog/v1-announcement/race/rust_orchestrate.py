"""HF Job entry for the Rust-only history. Builds one tokbench binary per (engine, pin) by editing only the
engine adapter's Cargo pin (plus the adapter's self-reported version string), then runs `tokbench measure encode`
unchanged. MODE=dry (gpt2 x english, 1 round) or full. REUSE_BIN=1 takes binaries from the bucket instead of building."""
import concurrent.futures as cf, glob, hashlib, json, os, random, re, shutil, subprocess, sys, time, urllib.request
from datetime import datetime, timezone

OUT = "/outputs"
HERE = os.path.dirname(os.path.abspath(__file__))
MODE = os.environ.get("MODE", "dry")
REUSE = os.environ.get("REUSE_BIN") == "1"
ROUNDS = int(os.environ.get("ROUNDS", "1" if MODE == "dry" else "5"))
ONLY = os.environ.get("ONLY")  # comma list of labels
JOB = os.environ.get("JOB_ID") or datetime.now(timezone.utc).strftime("local-%Y%m%dT%H%M%S")
RUN = f"{OUT}/rust/runs/{JOB}"
BIN = f"{OUT}/rust/bin"
W = "/work"
T0 = time.time()
CPU = 4

GIGA_FULL = {"18a7230": "gigatok", "bd46d1c": "gigatoken", "34a1599": "gigatoken", "cd5ee64": "gigatoken"}
TARGETS = []  # (label, engine, family, spec)
for rc in (2, 3, 4, 5, 6):
    TARGETS.append((f"pipeline-rc{rc}", "pipeline", "pipeline", {"ver": f"0.1.0-rc.{rc}", "old": rc <= 4, "disp": f"tk-encode 0.1.0-rc.{rc}"}))
for v in ("0.1.1", "0.2.0", "0.3.0", "0.3.2", "0.3.3", "0.3.4", "0.3.5", "0.3.7"):
    TARGETS.append((f"fastokens-{v}", "fastokens", "fastokens", {"ver": v}))
for v in ("0.0.8", "0.0.9", "0.0.10", "0.1.0", "0.1.3", "0.1.4", "0.2.0", "0.2.1"):
    TARGETS.append((f"tokie-{v}", "tokie", "tokie", {"ver": v}))
for v in ("0.9.1", "0.11.0", "0.12.0", "0.12.1"):
    TARGETS.append((f"tiktoken-rs-{v}", "tiktoken", "tiktoken", {"ver": v}))
for rev, pyver in (("18a7230", "0.3.0"), ("bd46d1c", "0.4.2"), ("34a1599", "0.10.0"), ("cd5ee64", "0.11.0")):
    TARGETS.append((f"gigatoken-{pyver}", "gigatoken", "gigatoken", {"ver": pyver, "rev": rev, "pkg": GIGA_FULL[rev]}))
if ONLY:
    TARGETS = [t for t in TARGETS if t[0] in ONLY.split(",")]


def log(*a):
    print(f"[{time.time() - T0:7.0f}s]", *a, flush=True)


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=isinstance(cmd, str), **kw)


def get(url, dest):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with urllib.request.urlopen(url) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def blob_oid(path):
    b = open(path, "rb").read()
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()


def sub1(path, pat, repl, count=1, flags=0):
    s = open(path).read()
    new, n = re.subn(pat, lambda m: repl, s, count=count, flags=flags)
    assert n >= 1, (path, pat)
    open(path, "w").write(new)


def setup_data(tb):
    models = {"gpt2": ("openai-community/gpt2", "607a30d783dfa663caf39e06633721c8d4cfcd7e", "4b988bccc9dc5adacd403c00b4704976196548f8"),
              "llama-3": ("NousResearch/Meta-Llama-3.1-8B", "1f47e50cdbe801ad8a5174156ec3a0655108fb9f", "f916e71031fa08f3c6ef1680a590c15b52d3cdd9")}
    for name, (repo, rev, oid) in models.items():
        d = f"{tb}/data/models/{name}/tokenizer.json"
        get(f"https://huggingface.co/{repo}/resolve/{rev}/tokenizer.json", d)
        assert blob_oid(d) == oid, (name, blob_oid(d), oid)  # byte-identical to the model tokbench's private test repo ships
        if name == "gpt2":  # fastokens<=0.3.2 rejects a model block without "type"; every engine reads this same patched file
            j = json.load(open(d))
            assert "type" not in j["model"]
            j["model"] = {"type": "BPE", **j["model"]}
            json.dump(j, open(d, "w"), ensure_ascii=False, indent=2)
            log("gpt2 tokenizer.json patched with model.type=BPE, sha256", hashlib.sha256(open(d, "rb").read()).hexdigest())
    crev = "bafa2fb4795b3bff1ae0c883c9abcb016fdc5964"
    for c in ("english", "agentic-swe", "chinese"):
        get(f"https://huggingface.co/datasets/huggingface/tokbench-corpora/resolve/{crev}/fixtures/{c}.txt", f"{tb}/data/fixtures/{c}.txt")
    sh(f"cd {tb} && python3 scripts/make_artifacts.py data/models", check=True)  # what `make models` runs


VARIANTS = {"tokie-0.2.0": "tokie_v2_adapter.rs", "tokie-0.2.1": "tokie_v2_adapter.rs", "gigatoken-0.3.0": "gigatoken_0.3.0_adapter.rs"}


def edit(tb, label, engine, spec):
    """Only the engine's Cargo pin, plus the adapter's own version label (and, for VARIANTS, an adapter written
    against that version's own API: same Engine trait surface, no timing code)."""
    e = f"{tb}/engines/{engine}"
    ver = spec["ver"]
    if label in VARIANTS:
        shutil.copy(f"{HERE}/{VARIANTS[label]}", f"{e}/src/lib.rs")
    if engine == "pipeline":
        sub1(f"{e}/Cargo.toml", r'git = "https://github.com/huggingface/tokenizers", rev = "[0-9a-f]{40}", package = "tk-[a-z]+"', f'version = "={ver}"', count=3)
        if spec["old"]:  # tokbench's own rc3/rc4 adapter (PipelineTokenizer API), from its bench/pipeline-rc3 branch
            a = open(f"{HERE}/pipeline_old_adapter.rs").read().replace("pipeline-rc3-no-cache", "pipeline-no-cache").replace('"pipeline-rc3"', '"pipeline"')
            open(f"{e}/src/lib.rs", "w").write(a)
        sub1(f"{e}/src/lib.rs", r'version: "[^"]*"', f'version: "{spec["disp"]}"')
    elif engine == "fastokens":
        sub1(f"{e}/Cargo.toml", r'fastokens = \{ version = "=[^"]+"', f'fastokens = {{ version = "={ver}"')
        sub1(f"{e}/src/lib.rs", r'version: "[^"]*"', f'version: "{ver}"')
    elif engine == "tokie":
        sub1(f"{e}/Cargo.toml", r'tokie = \{ version = "=[^"]+"', f'tokie = {{ version = "={ver}"')
        sub1(f"{e}/src/lib.rs", r'version: "[^"]*"', f'version: "{ver}"')
    elif engine == "tiktoken":
        sub1(f"{e}/Cargo.toml", r'tiktoken-rs = "=[^"]+"', f'tiktoken-rs = "={ver}"')
        sub1(f"{e}/src/lib.rs", r'version: "[^"]*"', f'version: "tiktoken-rs {ver}"')
    elif engine == "gigatoken":
        rev = spec["rev"]
        if rev == "34a1599":  # the pin tokbench ships: use its own prepare script unchanged
            sh(f"cd {tb} && python3 hf-jobs/prepare_gigatoken.py", check=True)
        else:
            dep = f'gigatoken_rs = {{ package = "{spec["pkg"]}", git = "https://github.com/marcelroed/gigatoken", rev = "{rev}" }}'
            sub1(f"{e}/Cargo.toml", r"# gigatoken_rs = \{[^\n]*\}", dep)
        sub1(f"{e}/src/lib.rs", r'version: "[^"]*"', f'version: "{ver} (git {rev})"')


# Trivial build shims for API drift, applied to the adapter source only (never the timing loop). Each is
# (file, regex, replacement). They touch the Rust call that reaches the library's encode, or unused paths
# (batch / decode), so the measured code path is the library's own.
SHIMS = {
    "pipeline-rc6": [("src/lib.rs", r"set_num_threads", "set_max_threads"),
                     ("src/lib.rs", r"encoding\.ids\(\)\.iter\(\)\.map\(\|t\| t\.id\(\)\)", "encoding.ids().iter().copied()"),
                     ("src/lib.rs", r"self\.tok\.decode\(ids, false\)", "self.tok.decode(ids, &Default::default())")],
    "gigatoken-0.4.2": [("src/lib.rs", r"gigatoken_rs::sp_encode_docs_ragged\(sp, texts\)", "unimplemented!()")],
}
for v in ("0.1.1", "0.2.0", "0.3.0"):
    SHIMS[f"fastokens-{v}"] = [("src/lib.rs", r"encode_ordinary", "encode")]
for v in ("0.0.8", "0.0.9", "0.0.10"):
    SHIMS[f"tokie-{v}"] = [("src/lib.rs", r"&self\.tok\.encode_ids\(text, false\)", "&self.tok.encode(text, false).ids")]
for v in ("0.9.1", "0.11.0"):
    SHIMS[f"tiktoken-rs-{v}"] = [("src/lib.rs", r"use rustc_hash::FxHashMap;", "use rustc_hash1::FxHashMap;"),
                                 ("Cargo.toml", r"rustc-hash = \"2\"", 'rustc-hash = "2"\nrustc-hash1 = { package = "rustc-hash", version = "1" }')]
SHIMS["tiktoken-rs-0.9.1"].append(("src/lib.rs", r"self\.bpe\.decode\(ids\)", "self.bpe.decode(ids.to_vec())"))


def build_family(fam, targets):
    tb = f"{W}/tb-{fam}"
    shutil.copytree(f"{W}/tb-pristine", tb)
    res = {}
    for label, engine, _, spec in targets:
        t = time.time()
        pristine = f"{W}/tb-pristine"
        for f in ("engines/pipeline/Cargo.toml", "engines/pipeline/src/lib.rs", f"engines/{engine}/Cargo.toml", f"engines/{engine}/src/lib.rs", "Cargo.lock"):
            shutil.copy(f"{pristine}/{f}", f"{tb}/{f}")
        os.makedirs(f"{RUN}/build-logs", exist_ok=True)
        lg = f"{RUN}/build-logs/{label}.log"
        try:
            edit(tb, label, engine, spec)
            for f, pat, rep in SHIMS.get(label, []):
                sub1(f"{tb}/engines/{engine}/{f}", pat, rep)
            env = {**os.environ, "CARGO_TARGET_DIR": f"{W}/target-{fam}"}
            if engine == "gigatoken":
                env["RUSTFLAGS"] = "--cfg gigatoken_wired"
                cmd = "cargo +nightly -Z profile-rustflags build --release -p tokbench"
            else:
                cmd = "cargo build --release -p tokbench"
            cmd += f' --no-default-features --features "hf-tokenizers,{engine}"'
            with open(lg, "w") as f:
                p = sh(cmd, cwd=tb, env=env, stdout=f, stderr=subprocess.STDOUT)
            ok = p.returncode == 0
        except Exception as ex:
            ok = False
            open(lg, "a").write(f"\nedit failed: {ex}\n")
        if ok:
            os.makedirs(BIN, exist_ok=True)
            shutil.copy(f"{W}/target-{fam}/release/tokbench", f"{BIN}/{label}")
            res[label] = {"ok": True, "secs": round(time.time() - t)}
            log(f"BUILD ok   {label} ({time.time() - t:.0f}s)")
        else:
            tail = "".join(open(lg).readlines()[-12:])
            res[label] = {"ok": False, "secs": round(time.time() - t), "error_tail": tail}
            log(f"BUILD FAIL {label} ({time.time() - t:.0f}s)\n{tail}")
    return res


def main():
    os.makedirs(f"{RUN}/raw", exist_ok=True)
    os.makedirs(f"{RUN}/logs", exist_ok=True)
    log("job", JOB, "mode", MODE, "rounds", ROUNDS, "targets", len(TARGETS))
    log("phase apt")
    sh("apt-get update -qq && apt-get install -y -qq --no-install-recommends python3 python3-dev clang cmake libssl-dev pkg-config util-linux >/dev/null", check=True)
    os.makedirs(W, exist_ok=True)
    sh(f"mkdir -p {W}/tb-pristine && tar xzf {OUT}/rust/src/tokbench-76d9f254.tar.gz -C {W}/tb-pristine", check=True)
    tb0 = f"{W}/tb-pristine"
    log("phase data")
    setup_data(tb0)
    sh(f"cd {tb0} && python3 hf-jobs/collect_environment.py {RUN}/environment-before.json", check=True)
    sh(f"cd {tb0} && find data/models data/fixtures -type f -print0 | sort -z | xargs -0 sha256sum > {RUN}/input-sha256.txt", check=True)
    status = {}
    if REUSE:
        for label, *_ in TARGETS:
            status[label] = {"ok": os.path.exists(f"{BIN}/{label}")}
    else:
        log("phase build")
        if any(t[1] == "gigatoken" for t in TARGETS):
            sh("rustup toolchain install nightly --profile minimal >/dev/null 2>&1", check=True)
            sh("rustc +nightly --version", check=False)
        fams = {}
        for t in TARGETS:
            fams.setdefault(t[2], []).append(t)
        with cf.ThreadPoolExecutor(len(fams)) as ex:
            for r in ex.map(lambda kv: build_family(*kv), fams.items()):
                status.update(r)
        json.dump(status, open(f"{RUN}/build-status.json", "w"), indent=1)
    built = [t for t in TARGETS if status[t[0]]["ok"]]
    log(f"phase bench: {len(built)}/{len(TARGETS)} binaries built, rounds {ROUNDS}")
    os.makedirs(f"{W}/bin", exist_ok=True)
    for label, *_ in built:
        shutil.copy(f"{BIN}/{label}", f"{W}/bin/{label}")
        os.chmod(f"{W}/bin/{label}", 0o755)
    models = ["gpt2"] if MODE == "dry" else ["gpt2", "llama-3"]
    corpora = ["english"] if MODE == "dry" else ["english", "agentic-swe", "chinese"]
    rng = random.Random(1)
    total, done, t1 = ROUNDS * len(built), 0, time.time()
    for rnd in range(1, ROUNDS + 1):
        order = built[:]
        rng.shuffle(order)
        for label, engine, *_ in order:
            args = ["measure", "encode", "--reps", "5", "--compare-to", "hf-tokenizers", "--engine", engine,
                    "--scaling-mode", "auto", "--out", f"{RUN}/raw/{label}.r{rnd}.json"]
            for m in models: args += ["--model", m]
            for c in corpora: args += ["--corpus", c]
            log(f"bench round {rnd}/{ROUNDS} {label} ({done}/{total})")
            with open(f"{RUN}/logs/{label}.r{rnd}.log", "w") as f:
                p = sh(["taskset", "-c", str(CPU), f"{W}/bin/{label}", *args], cwd=tb0, stdout=f, stderr=subprocess.STDOUT,
                       env={**os.environ, "RAYON_NUM_THREADS": "1"})
            if p.returncode:
                log(f"FAILED {label} r{rnd} rc={p.returncode}: " + "".join(open(f"{RUN}/logs/{label}.r{rnd}.log").readlines()[-4:]))
            done += 1
            el = time.time() - t1
            log(f"progress {done}/{total} rate {done / el * 60:.1f}/min eta {(total - done) * el / done / 60:.1f} min")
    sh(f"cd {tb0} && python3 hf-jobs/collect_environment.py {RUN}/environment-after.json")
    json.dump({"job": JOB, "mode": MODE, "targets": [t[0] for t in TARGETS], "built": [t[0] for t in built], "cpu": CPU,
               "tokbench": "76d9f254678d52fb7bd8765b7a3af9eb4b91699e"}, open(f"{RUN}/meta.json", "w"), indent=1)
    log("done")


main()
