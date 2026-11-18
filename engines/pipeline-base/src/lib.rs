const NAME: &str = "pipeline-base";
const NO_CACHE_NAME: &str = "pipeline-base-no-cache";
const VERSION: &str = "tokenizers @ f983c28a";
const URL: &str =
    "https://github.com/huggingface/tokenizers/tree/f983c28ad8afb34f7979585a846e181600c4a132";

#[path = "../../pipeline/src/adapter.rs"]
mod adapter;
pub use adapter::Adapter;
