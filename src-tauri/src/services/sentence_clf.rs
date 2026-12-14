//! Which species-notes card a Wikipedia sentence belongs on: voice, appearance,
//! habitat, behaviour or other.
//!
//! A TF-IDF + logistic-regression model trained in `ml/` (see `ml/README.md`) on
//! ~10k sentences labelled by an LLM, then scored against 641 hand-labelled ones.
//! It replaces routing by section heading plus voice keywords, which put junk on
//! the voice card (keyword voice precision 66% on the hand-labelled set; this
//! model 97%) and missed voice prose filed under "Description" or "Breeding".
//!
//! The model ships as JSON (`models/sentence_clf.json`, written by
//! `ml/export_tfidf.py`) and is embedded in the binary. Scoring reproduces
//! scikit-learn's `TfidfVectorizer` exactly — the parity test at the bottom checks
//! this against probabilities scikit-learn produced — so the numbers measured in
//! `ml/` hold here:
//!
//! 1. Lowercase the input, which is `"[Section] sentence"` (`"[Parent > Sub]"`
//!    for a sub-heading, `"[(lead)]"` before the first heading).
//! 2. Word features: runs of ≥ 2 word characters, as unigrams and bigrams.
//!    Char features: n-grams of 3–5 characters inside each whitespace-separated
//!    word padded with one space either side (sklearn's `char_wb`).
//! 3. Each feature's weight is `(1 + ln count) × idf`; the word and char blocks
//!    are L2-normalised separately, then concatenated.
//! 4. `softmax(W·x + b)` gives the class probabilities. Voice wins whenever its
//!    probability clears `voice_threshold` (tuned for precision: a wrong sentence
//!    on the voice card is worse than a missing one); otherwise the likeliest of
//!    the rest.

use serde::Deserialize;
use std::collections::HashMap;
use std::sync::OnceLock;

const MODEL_JSON: &str = include_str!("../../models/sentence_clf.json");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Label {
    Voice,
    Appearance,
    Habitat,
    Behaviour,
    Other,
}

impl Label {
    fn parse(s: &str) -> Option<Label> {
        Some(match s {
            "voice" => Label::Voice,
            "appearance" => Label::Appearance,
            "habitat" => Label::Habitat,
            "behaviour" => Label::Behaviour,
            "other" => Label::Other,
            _ => return None,
        })
    }
}

#[derive(Deserialize)]
struct RawBlock {
    terms: Vec<String>,
    idf: Vec<f64>,
    ngram: [usize; 2],
}

#[derive(Deserialize)]
struct RawModel {
    format: u32,
    labels: Vec<String>,
    voice_threshold: f64,
    word: RawBlock,
    char_wb: RawBlock,
    n_word_features: usize,
    coef: Vec<Vec<f64>>,
    intercept: Vec<f64>,
}

/// One vectorizer's vocabulary: term → column, and that column's idf.
struct Vocab {
    index: HashMap<String, usize>,
    idf: Vec<f64>,
    min_n: usize,
    max_n: usize,
}

impl Vocab {
    fn new(raw: RawBlock) -> Result<Vocab, String> {
        if raw.terms.len() != raw.idf.len() {
            return Err("vocab and idf lengths differ".into());
        }
        let index = raw
            .terms
            .into_iter()
            .enumerate()
            .map(|(i, t)| (t, i))
            .collect();
        Ok(Vocab {
            index,
            idf: raw.idf,
            min_n: raw.ngram[0],
            max_n: raw.ngram[1],
        })
    }

    /// Sparse TF-IDF vector for a bag of terms: `(column, weight)`, L2-normalised.
    /// Terms outside the vocabulary are dropped, as sklearn does.
    fn vectorize<'a>(&self, terms: impl Iterator<Item = &'a str>) -> Vec<(usize, f64)> {
        let mut counts: HashMap<usize, u32> = HashMap::new();
        for t in terms {
            if let Some(&i) = self.index.get(t) {
                *counts.entry(i).or_default() += 1;
            }
        }
        let mut v: Vec<(usize, f64)> = counts
            .into_iter()
            .map(|(i, c)| (i, (1.0 + (c as f64).ln()) * self.idf[i]))
            .collect();
        let norm = v.iter().map(|(_, w)| w * w).sum::<f64>().sqrt();
        if norm > 0.0 {
            for (_, w) in &mut v {
                *w /= norm;
            }
        }
        v
    }
}

pub struct Model {
    word: Vocab,
    chars: Vocab,
    /// Columns `0..n_word` are word features; char features follow.
    n_word: usize,
    coef: Vec<Vec<f64>>,
    intercept: Vec<f64>,
    labels: Vec<Label>,
    voice: usize,
    threshold: f64,
}

/// The embedded model, parsed on first use. `None` only if the JSON shipped in
/// the binary is malformed — callers then fall back to heading rules rather
/// than losing the notes.
pub fn model() -> Option<&'static Model> {
    static MODEL: OnceLock<Option<Model>> = OnceLock::new();
    MODEL
        .get_or_init(|| match Model::parse(MODEL_JSON) {
            Ok(m) => Some(m),
            Err(e) => {
                log::error!("sentence classifier failed to load, using heading rules: {e}");
                None
            }
        })
        .as_ref()
}

impl Model {
    fn parse(json: &str) -> Result<Model, String> {
        let raw: RawModel = serde_json::from_str(json).map_err(|e| e.to_string())?;
        if raw.format != 1 {
            return Err(format!("unknown model format {}", raw.format));
        }
        let labels = raw
            .labels
            .iter()
            .map(|l| Label::parse(l).ok_or_else(|| format!("unknown label {l}")))
            .collect::<Result<Vec<_>, _>>()?;
        let voice = labels
            .iter()
            .position(|l| *l == Label::Voice)
            .ok_or("no voice label")?;
        let word = Vocab::new(raw.word)?;
        let chars = Vocab::new(raw.char_wb)?;
        let width = word.idf.len() + chars.idf.len();
        if raw.n_word_features != word.idf.len()
            || raw.coef.len() != labels.len()
            || raw.intercept.len() != labels.len()
            || raw.coef.iter().any(|row| row.len() != width)
        {
            return Err("coefficient shapes don't match the vocabularies".into());
        }
        Ok(Model {
            n_word: word.idf.len(),
            word,
            chars,
            coef: raw.coef,
            intercept: raw.intercept,
            labels,
            voice,
            threshold: raw.voice_threshold,
        })
    }

    /// Class probabilities, in the order of `self.labels`.
    fn proba(&self, input: &str) -> Vec<f64> {
        let lower = input.to_lowercase();
        let words = self.word.vectorize(
            word_ngrams(&lower, self.word.min_n, self.word.max_n)
                .iter()
                .map(String::as_str),
        );
        let chars = self.chars.vectorize(
            char_wb_ngrams(&lower, self.chars.min_n, self.chars.max_n)
                .iter()
                .map(String::as_str),
        );

        let scores: Vec<f64> = self
            .coef
            .iter()
            .zip(&self.intercept)
            .map(|(row, b)| {
                let w: f64 = words.iter().map(|(i, x)| row[*i] * x).sum();
                let c: f64 = chars.iter().map(|(i, x)| row[self.n_word + i] * x).sum();
                b + w + c
            })
            .collect();
        let max = scores.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
        let exp: Vec<f64> = scores.iter().map(|s| (s - max).exp()).collect();
        let sum: f64 = exp.iter().sum();
        exp.into_iter().map(|e| e / sum).collect()
    }

    /// Classify one sentence. `section` is its heading as `split_sections` gives
    /// it (`"Parent > Sub"` for a sub-heading, `"(lead)"` for the lead).
    pub fn classify(&self, section: &str, sentence: &str) -> Label {
        self.decide(&self.proba(&format!("[{section}] {sentence}")))
    }

    fn decide(&self, p: &[f64]) -> Label {
        if p[self.voice] >= self.threshold {
            return Label::Voice;
        }
        let best = (0..p.len())
            .filter(|&i| i != self.voice)
            .max_by(|&a, &b| p[a].total_cmp(&p[b]))
            .expect("at least two labels");
        self.labels[best]
    }
}

/// sklearn's word analyzer: tokens are maximal runs of word characters (Python's
/// `\w`: letters, digits, underscore) of length ≥ 2, then n-grams of them joined
/// by a space — unigrams first, then bigrams.
fn word_ngrams(lower: &str, min_n: usize, max_n: usize) -> Vec<String> {
    let is_word = |c: char| c.is_alphanumeric() || c == '_';
    let tokens: Vec<&str> = lower
        .split(|c: char| !is_word(c))
        .filter(|t| t.chars().count() >= 2)
        .collect();
    let mut out = Vec::new();
    for n in min_n..=max_n.min(tokens.len()) {
        for win in tokens.windows(n) {
            out.push(win.join(" "));
        }
    }
    out
}

/// sklearn's `char_wb` analyzer, quirks included: each whitespace-separated word
/// is padded with one space either side, and a word shorter than `n` yields
/// itself once for that `n` and then stops the loop over longer `n`.
fn char_wb_ngrams(lower: &str, min_n: usize, max_n: usize) -> Vec<String> {
    let mut out = Vec::new();
    for word in lower.split_whitespace() {
        let w: Vec<char> = std::iter::once(' ')
            .chain(word.chars())
            .chain(std::iter::once(' '))
            .collect();
        let len = w.len();
        for n in min_n..=max_n {
            let mut offset = 0;
            out.push(w[offset..(offset + n).min(len)].iter().collect());
            while offset + n < len {
                offset += 1;
                out.push(w[offset..offset + n].iter().collect());
            }
            if offset == 0 {
                break;
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[derive(Deserialize)]
    struct Case {
        input: String,
        proba: Vec<f64>,
        label: String,
    }

    /// Scores must match scikit-learn's to within the precision the model was
    /// exported at, and every decision must match. Cases come from the
    /// hand-labelled set, hardest first, plus all of its non-ASCII sentences.
    #[test]
    fn matches_scikit_learn() {
        let m = Model::parse(MODEL_JSON).expect("model parses");
        let cases: Vec<Case> =
            serde_json::from_str(include_str!("../../models/sentence_clf_fixture.json")).unwrap();
        assert!(cases.len() > 100);
        for c in &cases {
            let p = m.proba(&c.input);
            for (got, want) in p.iter().zip(&c.proba) {
                assert!(
                    (got - want).abs() < 1e-4,
                    "{}: got {p:?}, want {:?}",
                    c.input,
                    c.proba
                );
            }
            assert_eq!(m.decide(&p), Label::parse(&c.label).unwrap(), "{}", c.input);
        }
    }

    #[test]
    fn word_tokens_follow_sklearn() {
        // Single characters are dropped; punctuation and hyphens split tokens.
        assert_eq!(
            word_ngrams("a kee-kee call", 1, 2),
            ["kee", "kee", "call", "kee kee", "kee call"]
        );
        assert_eq!(word_ngrams("pūteketeke ok", 1, 1), ["pūteketeke", "ok"]);
    }

    #[test]
    fn char_wb_matches_sklearn_quirks() {
        // sklearn: CountVectorizer(analyzer="char_wb", ngram_range=(3, 5))
        //   .build_analyzer()("a ab") == [' a ', ' ab', 'ab ', ' ab ']
        // A padded word no longer than n yields one n-gram and ends the loop.
        assert_eq!(char_wb_ngrams("a ab", 3, 5), [" a ", " ab", "ab ", " ab "]);
    }
}
