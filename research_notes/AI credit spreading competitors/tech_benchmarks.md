# Technical State of the Art: Financial Statement Extraction and Grounded Credit Narratives (2024–2026)

Notes compiled 2026-12-04. Many sources are from 2026 and are preprints, aggregator pages, or GitHub projects, which move fast and are often self-reported. Dates are given where known. Treat any number without a named, reproducible runner as indicative.

## 1. Extraction approaches: OCR vs vision-language models (VLMs), benchmarks, and Nepali/Devanagari support

### Takeaway
On general document-parsing benchmarks, specialist open VLM parsers (PaddleOCR-VL, MinerU2.5, dots.ocr and similar) and frontier VLMs (Gemini 3 Flash, Qwen3-VL) now lead. Table TEDS scores are around 87–97 depending on benchmark version. Nepali is the opposite case: on the one Nepali-specific comparison found, Tesseract's `nep` model still beats general VLMs on printed text, and some VLMs fail badly (CER above 50%). Nepali must be tested on your own documents, not assumed from English leaderboards.

### Cited Findings
**General document-parsing benchmarks**
- OmniDocBench (CVPR 2025) is the main public end-to-end document-parsing benchmark, covering text, tables (scored with TEDS), formulas and reading order. — [OmniDocBench GitHub](https://github.com/opendatalab/OmniDocBench)
- On OmniDocBench v1.6 table TEDS, aggregator and survey figures (Oct 2026) put PaddleOCR-VL-1.6 at 94.76 and MinerU2.5-Pro at 93.42–93.62 (the sources disagree). Newer entries such as Youtu-Parsing-Omni (97.13), TeleOCR (96.82) and OXR-1.0 (96.61) score higher on TEDS. — [OCR in the Foundation Model Era survey, arXiv 2611.04874](https://arxiv.org/pdf/2611.04874); [invoicedataextraction.com OCR benchmarks blog](https://invoicedataextraction.com/blog/ocr-benchmarks)
- On OmniDocBench v1.5 table TEDS (Nanonets leaderboard): Nanonets OCR-3 88.9, Gemini-3-Flash 87.7, Qwen3-VL-235B 86.8, Qwen3-VL-Plus 86.6. Benchmarklist reports DeepSeek-OCR-2 at 85.60. — [Nanonets OmniDocBench leaderboard](https://benchmarking.nanonets.com/benchmarks/omnidocbench); [benchmarklist](https://benchmarklist.com/benchmarks/omnidocbench_1_5/)
- Scores depend on protocol. One local reproduction got MinerU2.5 table TEDS of 93.11 page-level but 89.46 pooled. — [omnidocbench-amd-windows reproduction log](https://github.com/AIwork4me/omnidocbench-amd-windows/blob/main/docs/benchmarks/leaderboard-evidence-2026-08-01.md)
- CodeSOTA's April 2026 snapshot lists PaddleOCR-VL at 93.52 table TEDS. — [CodeSOTA OmniDocBench](https://www.codesota.com/ocr/benchmark/omnidocbench)

**olmOCR-Bench (Ai2's unit-test-style benchmark)**
- PaddleOCR-VL (0.9B parameters) self-reports 80.0 ± 1.0 overall. In the same table, Marker 1.8.2 scores 70.1. — [PaddleOCR-VL paper, arXiv 2510.14528](https://arxiv.org/html/2510.14528v1)
- Ai2's runs: Marker 1.10.1 scores 76.1 ± 1.1, and the Mistral OCR API (March 2025) scores 72.0 ± 1.1. — [allenai/olmocr bench](https://github.com/allenai/olmocr/tree/main/olmocr/bench)
- Mistral self-reports 85.20 for Mistral OCR 4. On an independent 40-document subset (223 tests), Mistral OCR 4 scored 74.9%, Marker 55.2% and Docling 37.7%. The subset is not comparable to the full benchmark. — [ukanwat/ocr4-structure-benchmark](https://github.com/ukanwat/ocr4-structure-benchmark)

**Benchmarks specific to financial statements**
- I found no widely adopted public benchmark for extracting financial statements from scanned or PDF annual reports. The closest resources:
  - FinTagging (arXiv 2505.20650, v1 May 2025, v5 May 2026) has 3,245 table sequences and two subtasks: FinNI (numeric extraction) and FinCL (concept linking to US-GAAP). In zero-shot tests, LLMs "generalize well at extraction but struggle significantly with fine-grained concept linking". — [FinTagging arXiv](https://arxiv.org/abs/2505.20650)
  - "Automating Financial Statement Audits with LLMs" (arXiv 2506.17282) includes 101 balance sheets, 140 income statements and 130 cash-flow statements, and tests error detection. — [arXiv 2506.17282](https://arxiv.org/pdf/2506.17282)
  - FinVerBench (2026) tests balance-sheet-identity verification on SEC XBRL data. It covers digital filings only, not scans. — [FinVerBench](https://arxiv.org/html/2605.29586v1)
  - FinBalance (2026) is a multi-document reconciliation benchmark. The best exact final-balance-sheet score is 46%. — [FinBalance arXiv 2606.15949](https://arxiv.org/pdf/2606.15949)
- A small practitioner study (GitHub, FY2025 Brazilian filings, 4 companies × 3 runs, digital PDFs) extracted balance sheets with Claude Opus/Sonnet/Haiku 5.5:
  - All models found 98.9–100% of accounts, got 99.2% of values exact and 100% within rounding.
  - Income-statement key lines were 35/36 exact.
  - Cost per balance sheet was US$0.003 (Haiku) to US$0.05 (Opus). The whole study cost about US$2.60.
  - The sample is very small, but it shows that digital-PDF extraction of primary statements is close to solved. — [gigicass/financial-statements-extractor](https://github.com/gigicass/financial-statements-extractor)
- A hobby project extracts scanned Moroccan balance sheets with Qwen2.5-VL plus OpenCV and checks assets = liabilities + equity for both periods. — [Moroccan-Financial-Statements-Extraction-VLM](https://github.com/hamzaelattar/Moroccan-Financial-Statements-Extraction-VLM)

**Nepali / Devanagari**
- The sanoOCR model card (measured 24 Nov 2026) compares OCR engines on 437 real printed Nepali document blocks from Sarvam data. CER (lower is better):

  | Engine | CER on printed Nepali |
  |---|---|
  | Tesseract 4.1.1 (nep/hin/eng) | 4.32% |
  | sanoOCR | 4.71% |
  | PP-OCRv5 Devanagari | 11.7% |
  | Qwen3-VL-4B-Instruct | 16.05% |
  | PaddleOCR-VL-1.6 | 55.4% |
  | GLM-OCR | 104.3% |

  On English print, the same VLMs were best: Qwen3-VL-4B 1.24%, PaddleOCR-VL-1.6 1.49%, Tesseract 4.48%. GPT, Gemini, Claude, Google Vision, Azure and Chandra were not tested. Numeral handling is not discussed. — [ampixa/sanoOCR model card](https://huggingface.co/ampixa/sanoOCR)
- From the same card, on phone photos and handwriting: Tesseract scored 80.6–86.2% CER on handwritten words and phone photos, against 13.6–29.6% for sanoOCR. The photo reference set was unreviewed machine drafts, so it is not claim-grade. — [ampixa/sanoOCR](https://huggingface.co/ampixa/sanoOCR)
- Tesseract on Nepali degrades sharply with image quality: 90.69–94.84% accuracy on high-quality images, 54–71% on medium and 38–51% on low (Hengaju & Bal, cited in a survey). — [Survey of OCR for Devanagari, ResearchGate](https://www.researchgate.net/publication/396482263_A_Comprehensive_Survey_of_OCR_for_Devanagari_Script_Based_Languages)
- The NE-OCR paper reports that VLMs such as DeepSeek OCR 2 and Chandra "tend to hallucinate document structure on unseen scripts" rather than make ordinary recognition errors. — [NE-OCR, ResearchGate](https://www.researchgate.net/publication/402902655_NE-OCR_Unified_Optical_Character_Recognition_for_10_Languages_of_Northeast_India)
- Commercial OCR support for Nepali:
  - Azure AI Vision Read OCR lists Nepali (`ne`) and handles mixed-language lines without a language parameter. — [Azure AI Vision language support](https://learn.microsoft.com/en-us/azure/ai-services/computer-vision/language-support)
  - Google Cloud Vision lists Nepali (`ne`, Devanagari). DOCUMENT_TEXT_DETECTION auto-detects the full language set. — [Google Cloud Vision languages](https://docs.cloud.google.com/vision/docs/languages)

### Inferences
- For a Nepal product, a hybrid pipeline is the evidence-supported default:
  - Use a strong layout/table VLM (or a frontier API) for structure and Latin-script numbers.
  - Use Tesseract `nep`, Azure Read or Google Vision as a Devanagari text channel.
  - Cross-check the two channels.
- Most Nepali bank and corporate audited statements are in English with Arabic numerals. Devanagari mainly matters for headings, tax/regulatory documents, and Nepali-numeral figures (०–९). A deterministic Nepali-to-Arabic digit mapping after OCR is trivial, but the recognition accuracy for Nepali digits themselves is unmeasured.
- Small VLMs failing on Devanagari (PaddleOCR-VL-1.6 at 55% CER) shows that "multilingual" claims in model cards are not enough.

### Gaps
- No published head-to-head of GPT-5-class, Claude or Gemini models against Tesseract `nep` on Nepali financial documents was found.
- No source measured Nepali numeral (०–९) recognition accuracy specifically.
- Amazon Textract's Nepali support and Google Document AI processor-level Nepali support could not be confirmed. Azure Document Intelligence's Nepali coverage per prebuilt model is unclear.
- No public benchmark of scanned or photographed financial statements (as opposed to digital PDFs) with field-level ground truth was found. Most annual-report results are on digital PDFs.

## 2. Mapping line items to a standard template or chart of accounts

### Takeaway
Asking an LLM to pick from a full taxonomy in one shot fails. The evidence supports a pipeline in which embedding retrieval narrows the candidates, then an LLM or classifier makes the final choice. That choice must allow an explicit "unmapped/needs review" outcome and should use the hierarchy. Analyst corrections become a growing few-shot / fine-tuning set.

### Cited Findings
- When the whole US-GAAP taxonomy is offered at once, state-of-the-art LLMs reach near-zero accuracy. Thousands of labels do not fit in context, and models hallucinate concepts. — [FinTagging arXiv 2505.20650](https://arxiv.org/pdf/2505.20650)
- FinTagging argues for hierarchy-aware, multi-step tagging rather than flat one-shot classification. — [FinTagging](https://arxiv.org/abs/2505.20650)
- TopoLedgerBERT fine-tunes Siamese BERT sentence embeddings, using the chart-of-accounts hierarchy, to map company-specific ledger accounts to a standard chart of accounts. It reports better accuracy and MRR than baseline models. — [TopoLedgerBERT arXiv 2407.05175](https://arxiv.org/html/2407.05175v1)
- Nearest-neighbour embedding assignment always returns some category even when none fits. A 2026 paper adds an LLM-judge filter to reject spurious matches. — [Taxonomy-Aligned Risk Extraction, arXiv 2601.15247](https://arxiv.org/pdf/2601.15247)
- Standard XBRL taxonomies capture only a subset of the line items real statements contain. — [FinVerBench](https://arxiv.org/pdf/2605.29586)
- A secondary article reports GPT-4-Turbo at 79% accuracy on XBRL tagging in the study it describes. It is not peer-reviewed. — [Medium: Digital Financial Reporting and AI](https://medium.com/xbrl-made-simple/digital-financial-reporting-and-ai-74c5b2f8d56e)
- In the Brazilian extractor study, the only income-statement "miss" was a classification difference (cost of sales), not a misread value. Mapping, not reading, is where residual errors live. — [gigicass/financial-statements-extractor](https://github.com/gigicass/financial-statements-extractor)

### Inferences
- For Nepali banks, the target template is a bank-defined spreading template (often based on NFRS/IFRS line items and Nepal Rastra Bank formats), not US-GAAP XBRL. The IFRS taxonomy can serve as a reference vocabulary.
- Recommended pipeline:
  1. Normalise labels: lowercase, strip notes and numbering, translate any Devanagari.
  2. Embed the label and retrieve the top-k template candidates.
  3. Have an LLM choose from those candidates, with the statement section, parent subtotal and value as context, and "none" allowed.
  4. Accept the result only if the subtotals it implies still reconcile.
  5. Store each analyst override as a (company, label) to template-line rule, reused on that company's next period.
- Company-level memory of prior mappings is likely the highest-ROI "learning from corrections" mechanism, since each borrower's statement format repeats year to year. This is an inference, not measured.

### Gaps
- No public head-to-head of embeddings vs LLM classification vs hybrid on chart-of-accounts mapping accuracy was found.
- No published numbers on accuracy gains from learning analyst corrections in spreading products.

## 3. Validation: accounting checks, cross-statement checks and confidence scoring

### Takeaway
Deterministic accounting checks are the strongest error detectors available, and they can drive an automatic retry loop. The checks are: assets = liabilities + equity, subtotal sums, scale/units, sign conventions, prior-year comparatives, and cross-statement ties. A VLM's self-reported confidence is nearly useless. Calibrated confidence that fuses validation signals makes straight-through processing (STP) feasible.

### Cited Findings
- **Native VLM confidence is unreliable.** VLM verbalized confidence scores AUROC 0.54–0.74 for predicting field correctness. A decomposed score (perception + layout + validation/arithmetic residuals) reaches 0.90–0.99. Under conformal risk control with target error below 10%:
  - native confidence auto-approves only 0.1–7.0% of fields
  - the decomposed score auto-approves 49–72%, while keeping error at or below target
  - Tested on invoices and ad-buy forms with Qwen3.6-27B and Gemini-3.1-Flash-Lite. — [Calibrated Confidence for STP of Financial Documents, arXiv 2609.20110 (Sep 2026)](https://arxiv.org/abs/2609.20110)
- **Checks plus retry fix most failures.** The Brazilian extractor checks, without ground truth: assets = liabilities + equity, subtotals equal their lines, scale matches the PDF header, and key-line signs. On failure, the model gets one retry with the failed checks listed. This fixed 9/9 failing runs, and comparison with regulator (CVM) data confirmed the fixes were genuine, not forced totals.
  - Known blind spots: a wrong source document passes all checks, and offsetting errors within a subtotal also pass. — [gigicass/financial-statements-extractor](https://github.com/gigicass/financial-statements-extractor)
- Infinity-Parser2 locates the three primary statements, extracts them with an LLM, and validates subtotal consistency and the balance-sheet identity. — [Infinity-Parser2 Technical Report, arXiv 2607.07836](https://arxiv.org/pdf/2607.07836)
- Commercial vendors (e.g. LlamaParse) describe validation loops that catch misread digits and shifted columns. This is marketing with no benchmarks. — [LlamaIndex financial data extraction](https://www.llamaindex.ai/services/financial-data-extraction-tool)
- FinGround finds existing hallucination detectors miss 43% of computational errors, which need arithmetic re-verification against tables. — [FinGround, arXiv 2604.23588](https://arxiv.org/abs/2604.23588)

### Inferences
- Recommended check hierarchy, each check flagging specific cells:
  1. Column/period integrity: current and prior year are not swapped, and the units are correct (thousands, lakhs, crores, NPR).
  2. Footing: every subtotal equals the sum of its children.
  3. Balance-sheet identity, for each period.
  4. Cross-statement ties: net profit (P&L) = profit line in the cash-flow statement and in changes in equity; closing cash (cash-flow statement) = cash on the balance sheet; retained-earnings roll-forward.
  5. Prior-year comparatives in this year's report = last year's spread (catches restatements and errors).
  6. Notes/annexure totals = the corresponding face-statement line.
- Use two independent extraction channels (e.g. VLM plus OCR text layer, or two models). Cells where the channels agree and the checks pass are auto-accepted. Disagreements go to human review. This is the practical version of the decomposed confidence above.
- Offsetting errors and wrong-period or wrong-entity documents need separate controls: entity name/date/auditor matching and a requirement for page-level citation.

### Gaps
- No published detection-rate statistics for accounting checks on scanned statements were found. The Brazilian repo's planted-error detection rates are only in a figure.
- No public data on how often Nepali audited statements fail to foot, e.g. because of rounding.

## 4. Metrics: how to measure spreading accuracy, and what counts as production-grade

### Takeaway
There is no independent industry standard. Vendor claims cluster at "95%+ accuracy", "4–5× faster" and ">95% STP", with undisclosed methods. Build your own metrics: cell-level exact-match accuracy (value + mapping), % of cells corrected by analysts, document-level STP (zero edits), and analyst minutes per spread. Target per-cell accuracy of 99%+ on digital PDFs, which small studies show is achievable.

### Cited Findings
- Vendor claims, none with disclosed methodology:
  - Uptiq: "95%+ extraction accuracy" and 36% less spreading time. — [Uptiq](https://www.uptiq.ai/document-ai/automated-financial-statement-spreading)
  - Botminds: 5× faster, every figure cited to its source page, and analyst approval of each spread. — [Botminds](https://botminds.ai/solutions/spreading-process-automation)
  - Accend: more than 4× faster review, with human expert review retained. — [Accend](https://www.withaccend.com/financial-spreading)
  - Docsumo: one customer reached >95% STP on financial documents generally, not spreads specifically. — [Docsumo](https://www.docsumo.com/solutions/use-cases/financial-spreading)
- Adjacent STP benchmarks, not spreading:
  - ≥85% STP is cited as a target for standard vendor invoices. — [cleoai.tech](https://cleoai.tech/knowledge/what_are_the_essential_finance_operations_automation_metrics_for_2026.php)
  - 87–92% STP is reported for mature payment-matching deployments. — [stealthagents](https://stealthagents.com/research/ai-payment-reconciliation-automation-statistics-2026)
- Measured, small sample, digital PDFs: 99.2% exact and 100% within-rounding values on balance sheets for all Claude 5.5 tiers. — [gigicass/financial-statements-extractor](https://github.com/gigicass/financial-statements-extractor)
- Field-level STP under a bounded error target: 49–72% of fields auto-approved, using calibrated confidence. — [arXiv 2609.20110](https://arxiv.org/abs/2609.20110)

### Inferences
- **Metric set for benchmarking** (gold = analyst-verified spreads):
  - Cell value accuracy: exact, and within rounding.
  - Mapping accuracy: correct template line.
  - Combined cell accuracy (value + mapping).
  - Recall of line items, i.e. missed lines.
  - % of spreads passing all checks.
  - % of cells edited by analysts.
  - Document-level STP (zero edits).
  - Error rate among auto-accepted cells. This is the critical risk metric and should be under 0.5% or so.
  - Median analyst minutes per spread vs a manual baseline.
  - Report every metric separately for digital PDFs, clean scans and phone photos.
- Suggested bars, inferred from the evidence above and not an industry standard:

  | Source type | Combined cell accuracy | Document-level zero-touch | Analyst time saving |
  |---|---|---|---|
  | Digital PDFs | ≥99% | ≥50–70% | 4–5× faster (matches vendor claims) |
  | Scans/photos | lower, but validation must flag nearly all errors | | |

- The error rate in auto-accepted cells matters more than raw accuracy, because one wrong number in a credit memo is a risk event.

### Gaps
- No independent, published STP or time-per-spread figures for Moody's, nCino, S&P or other spreading incumbents were found.
- No public dataset of gold spreads exists for evaluation, so the team must build one. Suggestion: 100–300 Nepali statements across digital, scanned and photographed copies.

## 5. LLM credit analysis narratives: grounding, hallucination, evaluation and financial QA benchmarks

### Takeaway
Narrative numbers should never be generated freely. They should be computed deterministically from the verified spread, with ratios done in code, and inserted or cited. The LLM writes the interpretation. Claim-level verification (split into atomic claims, recompute numbers, cite cells) cuts hallucination substantially. Expert-calibrated LLM judges agree with finance experts at κ ≈ 0.64–0.87, which supports LLM-as-judge for scale, provided it is periodically checked against expert review.

### Cited Findings
- FinanceBench (Nov 2023) has 10,231 questions on public-company filings, with 150 cases sampled for review. GPT-4-Turbo with a retrieval system gave wrong answers or refused 81% of questions. — [FinanceBench arXiv 2311.11944](https://arxiv.org/abs/2311.11944)
  - Closed-book, GPT-4-Turbo answered only 9% correctly. With long context, Claude-2 reached 76% and GPT-4-Turbo 79%. — [FinanceBench PDF](https://arxiv.org/pdf/2311.11944)
  - I found no authoritative 2025–26 FinanceBench leaderboard. One 2026 paper's FinanceBench table is labelled "Simulated / Illustrative", so don't use it. — [arXiv 2607.15414](https://arxiv.org/pdf/2607.15414)
- On a 2026 financial text comprehension benchmark (not FinanceBench), Claude Opus 4.6 scored highest at 88.4%. — [arXiv 2608.08634](https://arxiv.org/html/2608.08634)
- FinGround (Apr 2026) uses a verify-then-ground pipeline: split the answer into atomic claims, classify them by financial type, verify them (including formula reconstruction), then rewrite unsupported claims with paragraph and table-cell citations.
  - It cuts hallucination by 68% over the strongest baseline and 78% relative to GPT-4o.
  - An 8B distilled detector keeps 91.4% F1 at about $0.003 per query.
  - It names fabricated metrics, invented citations and miscalculated derived quantities as hallucination types.
  - GPT-4o labels agreed with a 3-expert consensus at κ = 0.87 (94.1% verdict match) on 200 examples. — [FinGround arXiv 2604.23588](https://arxiv.org/abs/2604.23588)
- Agreement between LLM judges and experts in other studies:
  - FinResearchBench II: a 3-LLM judge panel vs 3 analysts with about 10 years' experience reached 90.42% majority-label agreement (κ ≈ 0.81). LLM–human agreement exceeded human–human agreement. — [arXiv 2607.12252](https://arxiv.org/pdf/2607.12252)
  - CNFinBench: κ of 0.64–0.84 across 21 judge tasks. — [arXiv 2512.09506](https://arxiv.org/pdf/2512.09506)
  - FinReasoning: κ of 0.76–0.79, but the paper's versions report different numbers. — [arXiv 2603.19254](https://arxiv.org/html/2603.19254)
- FinLFQA evaluates attributed long-form financial answers on accuracy, numerical correctness and evidence entailment. — [arXiv 2510.06426](https://arxiv.org/pdf/2510.06426)
- The position paper "Benchmarks Are Not Validation" (2026) argues that LLM judges need multiple judges, rubrics, agreement checks and auditability. It warns that judges share blind spots and that "hallucinated citations are rewarded". — [arXiv 2607.28840](https://arxiv.org/html/2607.28840)
- FinMaster and FinBalance show LLMs are still weak at full-pipeline accounting and reconciliation. The best exact final-balance-sheet score in FinBalance is 46%. — [FinMaster](https://arxiv.org/html/2505.13533); [FinBalance](https://arxiv.org/pdf/2606.15949)

### Inferences
- Architecture:
  1. Verified spread → deterministic ratio engine (DSCR, leverage, current ratio, interest cover, NRB-relevant metrics).
  2. Feed the LLM a structured fact sheet with cell IDs.
  3. The LLM writes the narrative with a placeholder or citation for every number.
  4. A post-check parses every number in the output and requires an exact match to a fact-sheet value. Otherwise, reject and regenerate.
- This removes most numeric hallucination by construction. The remaining risk is wrong interpretation (e.g. the trend direction or the cause of a change), which needs rubric evaluation.
- Evaluation plan:
  - Have 2–3 senior credit officers score about 50–100 memos on a rubric: factual accuracy, completeness of risks, correct trend direction, appropriate recommendation, clarity.
  - Measure inter-rater κ among the officers.
  - Calibrate an LLM judge on the same rubric. Proceed only if the judge–expert κ is at or above the human–human κ, then re-audit about 10% of outputs periodically.
- Old FinQA/TAT-QA-style numbers (2021–2023) mostly measure arithmetic over tables, which the deterministic engine sidesteps. They are weak evidence about narrative quality.

### Gaps
- No current (2025–26) verified leaderboard numbers for FinQA, TAT-QA or FinanceBench on frontier models were retrieved in this session.
- No public study specifically of LLM-generated *credit memos* (as opposed to equity research reports or QA) evaluated by bank credit officers was found.

## 6. Deployment for banks with strict data rules: self-hosting, hardware and cost per document

### Takeaway
Self-hosting is viable. An 8B-class open VLM (Qwen3-VL-8B) on one H100 or similar handles a few images per second with batching. Compute cost for a ~20-page statement is roughly in the cents. API extraction of a statement with a small frontier model costs about $0.003–$0.05 per statement. The binding constraints are data residency, GPU procurement in Nepal, and the accuracy gap of small open models on Devanagari, not per-page cost.

### Cited Findings
- Qwen3-VL-8B on one H100 SXM5: about 3.8 images/s at 1024px, at $2.40/hr cloud price (Apr 2026 tests), or about $0.33 per 1K requests. This is image throughput, not dense OCR pages. — [Spheron GPU cloud guide](https://www.spheron.network/blog/deploy-vision-language-models-gpu-cloud/)
- An ACL 2026 demo paper estimates about $165 per 10K pages for a vLLM-served model on one H100 at about 3,500 tok/s, and $234 per 10K pages for Qwen3-VL-8B (based on a search-result snippet; the PDF could not be parsed to verify). — [ACL 2026 demo](https://aclanthology.org/2026.acl-demo.62.pdf)
- Measured per-page speed and throughput:
  - John Snow Labs measured about 3.66 s/page for Qwen3-VL-8B on-prem with a single stream, and argues the accuracy gap between on-prem and API OCR "is gone" for plain text. — [John Snow Labs](https://www.johnsnowlabs.com/plain-text-ocr-benchmark-the-gap-between-on-prem-and-api-is-gone/)
  - Hugging Face reports 5.71 pages/s on an H100 with vLLM for a fine-tuned OCR model. — [HF blog: OCR open models](https://huggingface.co/blog/ocr-open-models)
  - Chandra OCR 2 reaches 1.44 pages/s at 96 concurrent requests. — [gramosoft blog](https://blog.gramosoft.tech/best-open-source-ocr-models/)
- Small open parsers such as PaddleOCR-VL (0.9B) reach top-tier OmniDocBench scores, so they run on modest GPUs. — [PaddleOCR-VL arXiv 2510.14528](https://arxiv.org/html/2510.14528v1)
- API cost for the extraction step only, on digital PDFs: US$0.0033 (Haiku 5.5) to US$0.0525 (Opus 5.5) per balance sheet, and US$0.0013–0.03 per income statement. — [gigicass/financial-statements-extractor](https://github.com/gigicass/financial-statements-extractor)
- The 8B distilled hallucination detector in FinGround runs at about $0.003 per query. — [FinGround](https://arxiv.org/abs/2604.23588)
- Self-hosting is the alternative to paying per page via hosted APIs (e.g. LightOnOCR-3 on Kubernetes). — [Qovery blog](https://www.qovery.com/blog/self-host-lightonocr-3-kubernetes-gpu)

### Inferences
- Document volume for a Nepali bank is small: thousands of borrower statements a year, each about 10–60 pages. Even one mid-range GPU server (e.g. 1–2× L40S/A100/H100, or RTX 6000-class cards) is enough. The pipeline would be an 8B–32B VLM, a sub-1B layout parser, Tesseract/OCR, and a 7B–32B text LLM for mapping and narrative.
- Amortised hardware cost dominates. A roughly $30–60k server spread over a few thousand spreads a year is about $5–20 per spread, much more than API costs of cents. Self-hosting is justified by compliance, not price. These figures are an order-of-magnitude estimate, not sourced.
- Options in order of strictness: (a) cloud API with zero-retention / regional terms; (b) bank-VPC private cloud deployment; (c) fully on-prem open weights. Offer (c) as the default for Nepali banks, given Nepal Rastra Bank data rules (see other researchers' notes on regulation), with an optional API path for borrowers who consent.

### Gaps
- No verified pages-per-second figure for Qwen3-VL-8B/32B on dense financial-table pages. The figures above are image throughput or single-stream latency.
- Hardware import costs and availability in Nepal, and Nepal Rastra Bank rules on cloud and cross-border data, were not researched here (out of scope).
- The ACL 2026 demo paper's cost table could not be read (binary PDF), so its numbers rest only on a search snippet.
