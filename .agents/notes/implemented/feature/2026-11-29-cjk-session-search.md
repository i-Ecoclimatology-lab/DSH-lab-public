# Agent Note: CJK recall in the session full-text index

Status: implemented

English | [中文](2026-11-29-cjk-session-search.zh.md)

## Problem

The session index uses SQLite FTS5 with the `unicode61` tokenizer, which splits on characters that are not alphanumeric. Han, kana, and hangul are alphanumeric, so an unspaced Chinese, Japanese, or Korean run becomes one token: a sentence such as 生态气候学模型在深圳的落地评估 is indexed whole, and no substring of it can ever match. Chinese-language Sessions, which are the majority for this deployment, therefore appeared to have no content search at all: the sidebar showed title matches only, and the failing Host request was invisible because the sidebar kept the metadata matches without a warning.

A second, louder failure sat in front of it: one stored Session whose log this build cannot parse aborted the whole persistence observation, so every content search failed with `SESSION_QUERY_PERSISTENCE_FAILED` before any query reached the index. The previous position treated the tokenizer gap as an accepted limitation. That position held only while the corpus was overwhelmingly English; it does not survive a corpus that is mostly Chinese, and the trigram alternative measured earlier does not cover two-character Chinese queries.

## Decision

Each indexed document also stores its CJK bigrams in a second indexed FTS5 column, and a query carrying CJK is compiled into per-word expressions that match both columns.

- `cjkBigrams()` emits the overlapping bigrams of every CJK run, space separated, and nothing for Latin text, digits, or punctuation, which the primary column already indexes.
- A CJK query word compiles to `("字面" OR ("二元" AND "元组"))`: the literal form covers a stored run that equals the word, and the conjunction covers every stored run that contains it. A two-character word collapses to one bigram.
- Latin-only queries keep the single quoted phrase, so their ranking, snippets, and outer-predicate budget are unchanged.
- Because `unicode61` stores the whole run, `highlight()` marks nothing in the primary column for a CJK hit. The snippet builder therefore takes the caller's query as an optional needle and centres a CJK excerpt on the located run instead of returning the head of the message.
- `SESSION_QUERY_SQLITE_SCHEMA_VERSION` moves to 9; the derived index resets itself, which is correct for a cache and needs no migration.

## Alternatives considered

- **Switch the table to the trigram tokenizer.** Rejected: it changes recall and index size for Latin text, and a two-character Chinese word is below its three-character minimum, which is the most common Chinese query length.
- **Segment CJK text into words at write time with a dictionary.** Rejected: it adds a segmenter dependency and a dictionary version to the index's durable identity, while bigrams need neither and cover unseen words.
- **Append bigrams to the primary text column.** Rejected: `highlight()` and `codepoint_length` read that column, so the excerpt and the stored length would both be wrong for CJK documents.

## Consequences

Chinese and Japanese substrings now match, and their snippets point at the match. The index grows by roughly one bigram per CJK character per document, so the derived database is larger than before; it remains disposable and owner-only. Deciding a CJK hit through the bigram column means `highlight()` reports no span for it, so ranking's first key (highlighted-match count) is zero for all CJK hits and ordering falls through to document length, event time, session id, and seq. The optional needle is a presentation-only argument: omitting it restores the previous snippet behaviour, which is what Latin queries do. A stored log that cannot be parsed is now skipped and reported through `unreadableSessions` instead of failing the observation; that Session stays out of the corpus until its log is repaired, and the rest of the corpus stays searchable.