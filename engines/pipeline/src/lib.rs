const NAME: &str = "pipeline";
const NO_CACHE_NAME: &str = "pipeline-no-cache";
const VERSION: &str = "tokenizers @ 18e28e75";
const URL: &str =
    "https://github.com/huggingface/tokenizers/tree/18e28e75469e4da5ae7abb1de672a5060227b0a2";

mod adapter;
pub use adapter::Adapter;
