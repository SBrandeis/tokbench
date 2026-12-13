//! HuggingFace `tokenizers` 1.0, built from a sibling checkout (`../tokenizers`).
//!
//! Uses `Tokenizer::encode_into`, the public allocation-free entry point a server would call.
//! The output buffer lives in the adapter and is reused; the `Token` -> `u32` copy into the
//! harness' `Ids` is the one cost this adapter adds (a caller wanting a flat `u32` stream pays
//! it too).

use tokbench_core::{Build, Class, Engine, Ids, Info, Model, Unsupported};
use tokenizers::{EncodeOptions, Token, Tokenizer};

pub struct Adapter {
    tok: Tokenizer,
    opts: EncodeOptions,
    buf: Vec<Token>,
}

impl Build for Adapter {
    fn build(model: &Model) -> Result<Box<dyn Engine>, Unsupported> {
        let path = model.tokenizer_json();
        if !path.exists() {
            return Err(Unsupported("no tokenizer.json".into()));
        }
        let tok = tokenizers::from_file(&path)
            .map_err(|e| Unsupported(format!("tokenizers 1.0 cannot load this config: {e}")))?;
        Ok(Box::new(Adapter {
            tok,
            opts: EncodeOptions::no_specials(),
            buf: Vec::new(),
        }))
    }
}

impl Engine for Adapter {
    fn info(&self) -> Info {
        Info {
            name: "tokenizers-main",
            version: env!("TOKENIZERS_REV"),
            lang: "rust",
            class: Class::Native,
            url: "https://github.com/huggingface/tokenizers",
            also_computes: "",
            internally_parallel: false,
        }
    }

    fn encode(&mut self, text: &str, out: &mut Ids) {
        self.buf.clear();
        if self.tok.encode_into(text, &self.opts, &mut self.buf).is_ok() {
            out.extend(self.buf.iter().map(|t| t.id()));
        }
    }
}
