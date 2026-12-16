# LexRAG-MY

**Reducing hallucination in legal AI through hybrid retrieval-augmented generation and citation verification for Malaysian legislation**

Capstone Project 2 · Bachelor of Information Systems (Honours) (Data Analytics) · Sunway University

**Live demo:** https://lexrag-my-vb5a4fpcj6ececaixcjycb.streamlit.app/

LexRAG-MY answers plain-English questions about three Malaysian Acts:

- Employment Act 1955 (Act 265)
- Consumer Protection Act 1999 (Act 599)
- Personal Data Protection Act 2010 (Act 709)

Each sentence of an answer cites one statutory section and carries a quote from it. The answer is shown only if every sentence passes three verification checks. If it does not, the system says it has insufficient information instead of guessing.

> LexRAG-MY provides legal information, not legal advice, and does not consider your personal situation.

## How it works

```mermaid
flowchart LR
    Q[Question] --> B[BM25]
    Q --> D[Dense retrieval]
    B --> F[RRF fusion]
    D --> F
    F --> R[Cross-encoder reranker]
    R --> X[Top 5 sections + cross-references]
    X --> G[Claude Haiku 4.5 answer]
    G --> V{Provenance, quote match, support check}
    V -- pass --> A[Verified answer with sources]
    V -- fail --> RG[One stricter retry]
    RG --> V2{Checks again}
    V2 -- pass --> A
    V2 -- fail --> N[Insufficient information]
```

1. **Indexing (run once).** The three Act PDFs are cleaned and split into 477 section-level chunks. Each chunk is indexed for BM25 and for dense retrieval (`BAAI/bge-small-en-v1.5` in ChromaDB).
2. **Retrieval.** BM25 and dense results are fused with Reciprocal Rank Fusion (k = 60). The top 20 candidates are reranked with `BAAI/bge-reranker-base`, and the top 5 are kept. Sections those 5 refer to are added, one level deep.
3. **Generation.** Claude Haiku 4.5 answers through a forced tool call. Each sentence states one fact, cites one section and quotes it.
4. **Verification.** Every sentence must pass all three checks:
   - **Provenance:** the cited section was in the context.
   - **Quote match:** the quote appears in that section (exact, or at least 90% fuzzy match).
   - **Support check:** an LLM judge confirms that the section supports the sentence, including its conditions.

   A failed answer gets one regeneration with a stricter prompt. If it fails again, the system refuses.

## Key results

Evaluated on 58 questions (50 in scope, 8 out of scope). The test set was reviewed by four reviewers with a legal background. All four retrieval configurations share the same generation and verification steps.

| Metric | bm25_only | dense_only | hybrid_no_rerank | **full (proposed)** |
|---|---|---|---|---|
| Recall@5 | 0.69 | 0.82 | 0.79 | **0.86** |
| Answer coverage (in scope) | 68% | 76% | 80% | **84%** |
| Support check failure rate | 13.1% | 13.8% | 16.7% | **10.3%** |
| RAGAS faithfulness | 0.879 | 0.885 | 0.894 | 0.881 |
| Out-of-scope questions refused | 8 of 8 | 8 of 8 | 8 of 8 | 8 of 8 |
| Average cost per question (USD) | 0.0136 | 0.0142 | 0.0144 | 0.0150 |
| Average time per question (s) | 10.3 | 11.7 | 11.4 | 25.3 |

- **Verifier validation:** on 40 human-labelled sentences, the support check agreed with the human labels on 95% of them. It caught every unsupported sentence (recall 1.00, no false negatives) and gave the same verdict across three runs.
- **Limitations:**
  - Distractor questions remain the hardest to retrieve.
  - The verifier is sometimes stricter than needed: 6 of the 8 refused in-scope questions had every gold section in the context.
  - The reranker runs on CPU, which makes the full pipeline the slowest.

Full results and discussion are in Chapter 4 of the report.

## Repository structure

```
app.py                  Streamlit web app (User mode, plus Developer mode with pipeline settings)
main.py                 Ask one question from the terminal; CONFIG holds the pipeline settings
scripts/                Pipeline library, imported by app.py, main.py and evaluation/
  a3–a5                 PDF cleaning, section chunking, corpus loading
  b1–b5                 BM25, dense, hybrid, full retrieval and the retrieval controller
  c0–c5                 Token cost, prompt, generation, provenance, quote match, verification
evaluation/             Evaluation scripts d1–d6 (Section 3.7 of the report)
dataset/
  acts/                 Original Act PDFs from the Attorney General's Chambers
  extracted_text/       Cleaned text
  chunks_validated/     Section chunks used by the system
  testset/testset.json  58-question test set with gold sections and quotes
  data_provenance.md    Source, version and checksum of each Act
results/                Evaluation outputs (JSON) and evaluation_results.xlsx
```

## Running locally

Requires Python 3.14 and an Anthropic API key.

```bash
python -m venv venv
venv\Scripts\activate            # Windows; on macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` file in the project root:

```
ANTHROPIC_API_KEY=your-key-here
```

Then run either:

```bash
streamlit run app.py             # web app
python main.py                   # one question in the terminal (edit QUERY and METHOD in main.py)
```

The BM25 and Chroma indexes are built automatically in `dataset/indexes/` the first time they are needed.

## Data source

The Acts were downloaded from the Attorney General's Chambers of Malaysia (https://www.agc.gov.my/). The version and checksum of each PDF are recorded in `dataset/data_provenance.md`.
