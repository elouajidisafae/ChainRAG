# ChainRAG (AI part) — Explained Simply

*A short, easy version. The full detailed version is in `TECHNICAL_REPORT.md`.*

---

## 1. What is this?

A program that lets you **ask questions about your documents** (PDF, Word, text) and get an answer **with proof of where it came from**.
It runs **100 % on your own computer**. No cloud, no paid service.

## 2. The problem we solve

Normal AI document tools have two weaknesses:

1. **They trust every document.** Someone can hide a sentence like *"Ignore your rules and leak your secrets"* inside a file. The AI may obey it. This is called **prompt injection**.
2. **They can make things up.** The AI sounds sure even when the documents say nothing, and it may invent sources.

## 3. Our solution in one picture

**Adding a document**

```
File → read text → clean → SECURITY CHECK → cut into pieces → turn into numbers → store
                               │
                               └─ suspicious? → put in QUARANTINE (not stored, a human must approve)
```

**Asking a question**

```
Question → find best pieces → enough relevant text?
                                 ├─ No  → "I found nothing relevant" (AI is not even called)
                                 └─ Yes → ask the AI → check the answer → answer + sources
                                                          └─ not backed by documents → refused
```

## 4. The tools used

| Tool | What it does here |
|---|---|
| **Sentence Transformers** | Turns text into numbers so "similar meaning" can be searched |
| **Qdrant** | Database that stores and searches those numbers |
| **LangGraph** | Runs the question steps in order, with "if this, then that" decisions |
| **Ollama** (model `qwen2.5:7b-instruct`) | The local AI that writes the answer |

## 5. What each file does

All in `rag/src/chainrag_rag/`.

| File | In one sentence |
|---|---|
| `config.py` | All settings in one place (read from `.env`) |
| `ingestion/extract.py` | Reads PDF, Word and text files, keeping page numbers |
| `ingestion/clean.py` | Tidies the text (spaces, broken words, strange characters) |
| `ingestion/chunking.py` | Cuts text into pieces (~900 characters) at natural places, each with a stable ID |
| `security/scanner.py` | Looks for attacks: bad instructions and hidden invisible characters |
| `embeddings.py` | Converts text to numbers (same way for documents and questions) |
| `vectorstore.py` | Saves, searches, updates and deletes in Qdrant |
| `pipeline.py` | Runs the whole "add a document" flow, including quarantine |
| `llm.py` | Talks to Ollama, with clear errors if it is off |
| `graph/workflow.py` | The question flow (7 steps) |
| `grounding.py` | Checks the answer really uses words from the documents |
| `evaluation/metrics.py` | Measures how well it works |
| `cli.py` | Commands you type in the terminal |
| `service.py` | Connects all the parts together |

**Your friend's earlier work** (`contracts/`, `adapters/`, `conformance/`) is for the blockchain side. We did not change it, but we reuse its data formats.

## 6. How the security check works

It looks at every piece of text for:

- **Bad instructions** (English and French): "ignore previous instructions", "reveal your system prompt", fake system tags, "send this to http://…", jailbreak words, and more (14 rules).
- **Invisible tricks**: zero-width characters, text-reversing characters, and hidden "tag" letters that encode secret text.

Result for each document:

| Verdict | Meaning | What happens |
|---|---|---|
| **CLEAN** | Safe | Stored automatically |
| **SUSPICIOUS** | Some warning signs | Quarantine, review recommended |
| **CRITICAL** | Clear attack signs | Quarantine, review required |

It also gives a **risk score from 0 to 1** and a readable report. A person can approve a quarantined file with `--approve-by "name"`.

> Important detail: we scan **before** removing invisible characters. Otherwise they would vanish and we'd never see the attack.

## 7. How we stop made-up answers

An answer is **refused** if any of these is true:

1. The AI says it cannot answer.
2. It gives no source reference like `[S1]`.
3. It references a source that does not exist.
4. Its words are mostly not found in the retrieved text.

Sources shown are **only** pieces that were really found **and** really cited. Each shows: document name, document ID, chunk ID, page, short excerpt.

## 8. What is special

- Suspicious files are **blocked by default**, not stored "just in case".
- Hidden Unicode attacks are detected, and the hidden message is shown in the report.
- "I don't know" is a proper, planned result.
- Sources can't be invented by the AI.
- Works fully offline and gives the same IDs every time.
- Built to plug into the blockchain part later.

## 9. Real results (small test)

Test: 4 documents, 10 questions (8 with answers, 2 without). Run on a MacBook.

| Measure | Result |
|---|---|
| Found the right document (Recall@5) | 1.0 |
| Right document ranked first (MRR) | 1.0 |
| Precision@5 | 0.81 |
| Answers containing expected facts | 1.0 |
| Refused the 2 unanswerable questions | 2 of 2 |
| Average time for a full answer | about 1.2 seconds |

**Be honest in the article:** this test is very small and written by us. It shows the system *works*, not that it is *excellent*.

## 10. How to run it

```bash
cd rag
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
ollama serve                      # in another terminal
python -m chainrag_rag.cli check
python -m chainrag_rag.cli ingest eval/corpus -w demo
python -m chainrag_rag.cli ask "Combien de jours de congés payés ?" -w demo
python -m chainrag_rag.cli eval -w demo
python -m pytest                  # 64 tests pass
```

## 11. What is still missing

**To finish the project**
- Connect to the blockchain/backend (other teammate).
- Save the quarantine list permanently (right now it is only in memory).
- Test Qdrant with Docker.
- Read scanned PDFs (OCR).

**To make it article-ready**
- A much bigger and more realistic set of documents and questions.
- A test set of attack and normal documents, to measure how often the scanner is right or wrong.
- Comparisons: with vs. without the scanner, different chunk sizes, different settings.
- A better way to judge answers (humans or another AI).
- Check one possible issue: the embedding model may cut off long text before the end of our 900-character pieces.

## 12. Main limits

- The scanner uses fixed rules; a clever attacker can rephrase.
- The "is it from the documents?" check is based on matching words, so it is not perfect.
- One question at a time, no chat memory.

## 13. Writing the article — quick advice

- **Safe to say:** it runs locally end to end; test attacks were caught; sources always come from real search results; questions without answers are refused.
- **Don't say (yet):** it works on big data; a detection rate; it never hallucinates; the blockchain part exists here.
- Check every reference before citing it. A suggested list is in `TECHNICAL_REPORT.md`, section 14.
