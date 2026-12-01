/**
 * CJK recall support for the FTS5 index.
 *
 * The `unicode61` tokenizer splits on non-alphanumeric characters, and Han,
 * kana, and hangul are alphanumeric: a whole Chinese sentence therefore becomes
 * one token, so a query for any substring of it matches nothing. Each indexed
 * document also stores its CJK bigrams in a second indexed column, and a CJK
 * query is expanded into the same bigrams, which restores substring recall
 * without switching the tokenizer for Latin text.
 *
 * @module @deepseek-ai/dsh-session-query-sqlite/cjk
 */

/** Code points that `unicode61` keeps inside one token but no space separates. */
const CJK_RANGES: readonly (readonly [number, number])[] = [
  [0x3040, 0x30FF], // Hiragana and Katakana
  [0x3400, 0x4DBF], // CJK Unified Ideographs Extension A
  [0x4E00, 0x9FFF], // CJK Unified Ideographs
  [0xF900, 0xFAFF], // CJK Compatibility Ideographs
  [0xAC00, 0xD7AF], // Hangul syllables
  [0x20000, 0x2FA1F], // CJK Extension B and later, compatibility supplement
]

/** Whether one code point belongs to a script the tokenizer cannot split. */
function isCjkCodePoint(codePoint: number): boolean {
  return CJK_RANGES.some(([start, end]) => codePoint >= start && codePoint <= end)
}

/** Whether the text contains at least one character of those scripts. */
export function hasCjk(text: string): boolean {
  for (const character of text) {
    if (isCjkCodePoint(character.codePointAt(0) ?? 0)) return true
  }
  return false
}

/**
 * Overlapping bigrams of every CJK run, space separated.
 *
 * A run shorter than two characters contributes nothing: one character cannot
 * form a bigram, and the raw query already carries it. Latin words, digits, and
 * punctuation are omitted because the primary column indexes them itself.
 * @param text - document text or one query word.
 * @returns the bigram column value, or an empty string when no run is long enough.
 */
export function cjkBigrams(text: string): string {
  const bigrams: string[] = []
  let run: string[] = []
  const flush = (): void => {
    for (let index = 0; index + 1 < run.length; index++) {
      bigrams.push(`${run[index]}${run[index + 1]}`)
    }
    run = []
  }
  for (const character of text) {
    if (isCjkCodePoint(character.codePointAt(0) ?? 0)) run.push(character)
    else flush()
  }
  flush()
  return bigrams.join(' ')
}

/**
 * FTS5 phrase for one query word, widened to its bigrams when it carries CJK.
 *
 * A single bigram is its own word, so a two-character Chinese word stays one
 * phrase. Longer words require every bigram (`AND`), because a phrase of
 * overlapping bigrams only matches a stored run with the identical length,
 * while conjunction matches any run that contains all of them.
 * @param word - one whitespace-separated query word.
 * @returns quoted FTS5 expression for that word.
 */
export function queryWordExpression(word: string): string {
  const quoted = quote(word)
  if (!hasCjk(word)) return quoted
  const bigrams = cjkBigrams(word).split(' ').filter(part => part.length > 0)
  if (bigrams.length === 0) return quoted
  const conjunction = bigrams.map(quote).join(' AND ')
  const expanded = bigrams.length === 1 ? conjunction : `(${conjunction})`
  return `(${quoted} OR ${expanded})`
}

/** Quote one literal fragment so FTS5 syntax inside it stays inert data. */
function quote(value: string): string {
  return `"${value.replaceAll('"', '""')}"`
}
