use tokbench_core::{unsupported, Build, Class, Engine, Ids, Info, Model, Padding, Unsupported};

pub struct Adapter {
    tok: tokie::Tokenizer,
}

impl Build for Adapter {
    fn build(model: &Model) -> Result<Box<dyn Engine>, Unsupported> {
        if let Some(tkz) = model.artifact("model.tkz") {
            let tok = tokie::Tokenizer::from_file(&tkz)
                .map_err(|e| Unsupported(format!("tokie cannot read {}: {e}", tkz.display())))?;
            return Ok(Box::new(Adapter { tok }));
        }
        let json = model.tokenizer_json();
        if !json.exists() {
            return Err(Unsupported("no model.tkz and no tokenizer.json".into()));
        }
        let tok = tokie::Tokenizer::from_json(&json)
            .map_err(|e| Unsupported(format!("tokie cannot load this config: {e}")))?;
        Ok(Box::new(Adapter { tok }))
    }
}

impl Engine for Adapter {
    fn info(&self) -> Info {
        Info {
            name: "tokie",
            version: "0.1.4",
            lang: "rust",
            class: Class::Native,
            url: "https://github.com/chonkie-inc/tokie",
            also_computes: "",
            internally_parallel: false,
        }
    }

    fn encode(&mut self, text: &str, out: &mut Ids) {
        self.tok.encode(text, out).expect("tokie encode");
    }

    fn has_native_batch(&self) -> bool {
        true
    }

    fn set_threads(&mut self, _threads: usize) -> bool {
        false
    }

    fn encode_batch(&mut self, texts: &[&str], out: &mut Ids) {
        let mut ends = Vec::with_capacity(texts.len());
        self.tok.batch(texts, out, &mut ends).expect("tokie batch");
    }

    fn set_padding(&mut self, padding: Padding) -> bool {
        matches!(padding, Padding::Off)
    }
}
