//! HuggingFace `tokenizers` — the baseline, and the oracle every other
//! engine's ids are checked against.
//!
//! This engine is privileged in one way only: its id stream defines "correct".
//! It gets no advantage in measurement — it goes through the same
//! `tokbench_core::measure` as everything else.
//!
//! Fairness notes specific to this crate (1.x):
//!
//! * `encode` is called with `add_special_tokens = false`. That is the common
//!   denominator across the matrix: tiktoken, rust-gems-bpe and the raw
//!   byte-level engines have no notion of a post-processor template, so
//!   leaving specials on would charge this engine for work the others are not
//!   asked to do and make the id streams incomparable.
//! * The timed call is the ordinary public one, `Tokenizer::encode(..).wait()`,
//!   which builds an `Encoding` (ids, plus type ids / attention mask only when
//!   they are not trivial). 1.0 no longer computes byte offsets or word ids
//!   (see the upstream roadmap), so unlike 0.x there is nothing extra to
//!   disclose.
//! * Default features, as a user gets them, which includes `parallelism`. A
//!   single input is only split across threads at >= 2 * PARALLEL_MIN_BYTES
//!   (16 kB); the driver feeds ~10 kB documents, so every timed call runs
//!   serially on the caller's thread and `internally_parallel` is `false`.
//! * No phase breakdown. 1.0's stage-level types (added-vocabulary segmenter,
//!   encode scratch) are not public, and walking the getters by hand would
//!   skip the special-token split and time a different pipeline. An invented
//!   split is worse than none, so `phases` returns `None`.

use tokbench_core::{Build, Class, Engine, Ids, Info, Model, Unsupported};
use tokenizers::{EncodeOptions, Tokenizer};

pub struct Adapter {
    tok: Tokenizer,
    opts: EncodeOptions,
}

impl Build for Adapter {
    fn build(model: &Model) -> Result<Box<dyn Engine>, Unsupported> {
        let path = model.tokenizer_json();
        if !path.exists() {
            return Err(Unsupported(format!(
                "no tokenizer.json in {}",
                model.dir.display()
            )));
        }
        let tok = tokenizers::from_file(&path)
            .map_err(|e| Unsupported(format!("tokenizers cannot load this config: {e}")))?;
        Ok(Box::new(Adapter {
            tok,
            opts: EncodeOptions::no_specials(),
        }))
    }
}

impl Engine for Adapter {
    fn info(&self) -> Info {
        Info {
            name: "hf-tokenizers",
            version: "1.0.0",
            lang: "rust",
            class: Class::Native,
            url: "https://github.com/huggingface/tokenizers",
            also_computes: "",
            internally_parallel: false,
        }
    }

    fn encode(&mut self, text: &str, out: &mut Ids) {
        // A cell that fails mid-run must not silently look fast. Leaving `out`
        // short changes the id hash, so verification flags it.
        if let Ok(encs) = self.tok.encode(text, &self.opts).wait() {
            if let Some(enc) = encs.first() {
                out.extend_from_slice(enc.ids());
            }
        }
    }
}
