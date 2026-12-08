# Incumbent vendors: automated financial spreading and AI credit memo tools for banks (as of Dec 2026)

Scope note: about 20 tool calls. Most figures come from the vendors' own marketing. Two primary PDFs were read in full: the Moody's QUIQspread brochure (2018) and the Moody's credit memo white paper (Sep 2026). nCino investor releases and the Abrigo Business Wire release returned HTTP 403, so the nCino and Abrigo details come from search snippets and secondary write-ups (PYMNTS, FinTech Global, FF News).

## Q1. Who are the incumbents, and what do they sell?

### Takeaway
Two groups dominate. Moody's (CreditLens / Lending Suite, QUIQspread, Credit Memo) and nCino (Automated Spreading, Banking Advisor, "Digital Partners" agents) are the two most complete spreading-to-memo stacks. Abrigo (formerly Sageworks) dominates US community banks. FIS and S&P Global cover one stage each: FIS sells spreading inside its Commercial Lending Suite, and S&P sells memo drafting through Credit Memo Builder (launched June 2026). Jack Henry and Baker Hill show no AI spreading in their public material, and Finastra did not come up in any search. Spreading acquisitions: nCino reportedly bought FinSuite and folded it into Automated Spreading, and Numerated bought Fincura.

### Cited Findings

**Moody's (Moody's Analytics, now marketed as "Moody's Lending Suite")**
- QUIQspread is an ML-based spreading tool launched in December 2018 — [Business Wire 2018](https://businesswire.com/news/home/20181205005782/en/Moody’s-Analytics-Introduces-Automated-Spreading-Solution-Financial). It won the AFTAs 2020 award for "Best AI Technology Initiative" — [WatersTechnology](https://waterstechnology.com/awards-rankings/7732221/aftas-2020-best-artificial-intelligence-ai-technology-initiative-moodys-analytics).
- CreditLens is Moody's credit lifecycle management platform. A 2020 announcement said more than 250 institutions had picked it within a year of launch. A separate, undated release says "over 100 firms." Standard Bank (South Africa) is a named client — [search summary incl. Retail Banker International](https://www.retailbankerinternational.com/news/moodys-analytics-enhances-creditlens-platform/); [Silicon UK: Standard Bank](https://www.silicon.co.uk/press-release/standard-bank-moves-business-to-the-cloud-with-moodys-analytics). The two counts conflict and both are dated.
- The current branding is "Moody's Lending Suite": Origination, Monitoring, and an AI-powered Credit Memo that "reflect[s] your institution's existing format and policy standards," with a conversational assistant — [Moody's Lending Suite](https://www.moodys.com/web/en/us/campaigns/frictionless-lending.html).
- Moody's Research Assistant is a GenAI tool over Moody's ratings and research, delivered through CreditView. Moody's lists "automated credit memo" as one of its banking use cases — [Moody's GenAI page](https://www.moodys.com/web/en/us/about-us/innovation-technology/gen-ai.html).
- Named customers: Nedbank (QUIQspread), Taishin International Bank (Credit Memo), Bank SinoPac (Lending Suite Origination), KeyBank Real Estate Capital (Lending Suite expansion for CRE, Oct 22, 2026), and Teachers Federal Credit Union — [Moody's QUIQspread/Nedbank case page](https://www.moodys.com/web/en/us/insights/lending/automation-ai-and-the-future-of-lending-case-study-on-the-quiqspread-tool.html); [Bank SinoPac case](https://www.moodys.com/web/en/us/insights/lending/bank-sinopac-case-study.html).

**nCino**
- nCino sells Automated Spreading, an add-on to its Salesforce-based commercial loan origination system (LOS) — [nCino Automated Spreading](https://www.ncino.com/solutions/automated-spreading).
- Banking Advisor is nCino's GenAI assistant. It became generally available in June 2024, and its first skills included drafting deal and credit memo narratives — [nCino press release via Nasdaq](https://www.nasdaq.com/press-release/ncino-deploying-banking-advisor-generative-ai-solution-drive-new-efficiencies-0). nCino cited 18 Banking Advisor capabilities at nSight 2025 — [Barchart](https://www.barchart.com/story/news/32485705/ncino-unveils-transformative-ai-powered-banking-solutions-at-nsight-2025).
- "Digital Partners" are role-based AI agents: Executive, Analyst, Service, Processor/Processing, and Client — [nCino Digital Partners](https://www.ncino.com/news/ncino-introduces-digital-partners-role-based-agents); [PYMNTS](https://www.pymnts.com/?p=4119688). In April 2026 nCino announced an "AI credit analyst agent," the Analyst Digital Partner — [FinTech Global, Apr 16 2026](https://fintech.global/2026/04/16/ncino-unveils-ai-credit-analyst-agent-to-transform-commercial-lending/).
- Acquisition: Wikipedia says nCino's FinSuite technology "has since been integrated into its Automated Spreading solution" — [Wikipedia](https://Www.Wikipedia.org/wiki/NCino). This is not verified against a primary source. Visible Equity (2019) was a portfolio analytics acquisition, not a spreading one.
- Scale: more than 2,700 customers worldwide. FY27 (ending Jan 31, 2027) guidance is $639–643M total revenue and $569–573M subscription revenue. Q2 FY27 revenue was $161.0M (+8%) — [search summary of nCino earnings materials](https://www.ncino.com/news/first-quarter-fiscal-year-2027-financial-results); [AOL/Q4 FY26 transcript](https://www.aol.com/finance/ncino-ncno-q4-2026-earnings-132918582.html).
- Named spreading-related customers on the product page: Platinum Bank (Midwest community bank; went live "in just under six months") and Busey Bank — [nCino Automated Spreading](https://www.ncino.com/solutions/automated-spreading).

**Abrigo (formerly Sageworks; owned by Accel-KKR)**
- Abrigo Lending includes spreading and credit analysis, mainly for US community banks and credit unions — [Abrigo Lending](https://www.abrigo.com/software/lending/).
- Abrigo Lending Assistant (Sep 2025) is GenAI that "extracts data, drafts editable loan narratives, and checks submitted documents" — [Business Wire, Sep 9 2025](https://www.businesswire.com/news/home/20250909721568/en/Abrigo-Expands-AI-Portfolio-to-Accelerate-Banking-Transformation); [Abrigo Lending Assistant](https://www.abrigo.com/ai-hub/products/lending-assistant/).
- Abrigo APX is an agentic AI platform announced in July 2026, built on AWS. It covers pipeline, underwriting, closing, servicing, and portfolio administration, with general availability for lending expected Q3 2026 — [AWS press](https://press.aboutamazon.com/aws/2026/7/abrigo-launches-agentic-ai-platform); [Accel-KKR, Jul 8 2026](https://www.accel-kkr.com/accel-kkr-portfolio-company-abrigo-launches-agentic-ai-platform/). I could not confirm whether general availability has happened.
- Abrigo Small Business Lending (2024) uses "automation technology and explainable AI" — [Business Wire 2024](https://www.businesswire.com/news/home/20240604657793/en).

**FIS**
- The FIS Commercial Lending Suite has an automated spreading module that "uses optical character recognition and machine learning to extract financial data from statements" and maps it to the system's chart of accounts. It also uses computer vision and NLP, runs on microservices, and connects to FIS Credit Assessment — [FIS Commercial Lending Suite](https://www.fisglobal.com/banking-solutions/lending/commercial-lending/fis-commercial-lending-suite).
- "Intelligent Credit Memo" (automated credit memo posting, cash-flow projections) and "Lenders Copilot" (an agentic "ask your data" assistant) are both listed as "coming soon" — same source.
- FIS says more than 200 customers are live on its AI products, with more than 500 opportunities in the pipeline. This covers all AI products, not just spreading — [PYMNTS 2026](https://www.pymnts.com/earnings/2026/fintechs-bet-ai-lending-drive-modernization/).

**S&P Global Market Intelligence**
- Credit Memo Builder™ launched on June 4, 2026. It is an agentic workflow for credit memos, built on RatingsDirect, RiskGauge, and Capital IQ Pro data plus Kensho retrieval and "Cognitive Automation." Features include analyst-in-the-loop review, upload of the bank's own documents, AI-assisted revisions, in-line citations to exact sources, and transparency on how output was generated. No metrics, customers, or pricing were disclosed — [S&P press release](https://press.spglobal.com/2026-06-04-S-P-Global-Launches-Agentic-AI-Powered-Credit-Memo-Builder-TM-to-Streamline-Credit-Analysis).
- CreditCompanion™ (beta, Nov 2025) is an analyst copilot for commercial banks — [S&P case study](https://www.spglobal.com/market-intelligence/en/news-insights/research/2025/11/creditcompanion-beta-in-action-empowering-the-modern-commercial-bank-analyst).
- Capital IQ Pro covers more than 58M private companies, over 14M with financials. It includes GenAI "Document Intelligence," "ChatIQ," and an Excel plug-in — [S&P case study, Feb 2026](https://www.spglobal.com/market-intelligence/en/news-insights/research/2026/02/a-leading-global-commercial-bank-enhances-private-credit-offering-with-capital-iq-pro).
- An unnamed "European-based international bank" uses S&P AI to produce credit memos (case study dated May 29, 2026) — [S&P case study](https://www.spglobal.com/market-intelligence/en/news-insights/case-studies/a-bank-uses-ai-backed-by-trusted-data-to-quickly-and-reliably-produce-credit-memos).

**Others**
- Jack Henry has 22 AI-enabled products, but the use cases found are CRM and Banno (relationship summaries). Nothing on spreading turned up — [PYMNTS](https://www.pymnts.com/earnings/2026/fintechs-bet-ai-lending-drive-modernization/).
- Baker Hill describes itself as a "configurable, single platform SaaS solution" for commercial, small business, and consumer loan origination and risk. I found no AI spreading claims — [American Banker sponsor page](https://small-business-banking.americanbanker.com/sponsor-tier/gold/).
- Numerated acquired Fincura, a Boston spreading startup combining OCR, AI, and a lender UI, to add spreading to its LOS. The date was unclear in results (approx. 2021–22) — [Finextra](https://www.finextra.com/pressarticle/90625/numerated-acquires-fincura); [Crowdfund Insider](https://www.crowdfundinsider.com/?p=183933).
- Adjacent consolidation: United Fintech acquired Trade Ledger (AI commercial lending, Nov 2025) — [PYMNTS](https://www.pymnts.com/acquisitions/2025/united-fintech-acquires-trade-ledger-to-bolster-ais-banking-presence/). Finova acquired Cubit Labs (UK) — [FinTech Futures](https://www.fintechfutures.com/m-a/finova-acquires-cubit-labs). Lentra (India) acquired thedatateam — [Entrepreneur](https://www.entrepreneur.com/en-in/news-and-trends/lentra-acquires-ai-startup-thedatateam/430382).

### Inferences
- Spreading has become a feature inside LOS and credit-lifecycle suites, not a stand-alone product. Every incumbent sells it bundled with origination (nCino, Abrigo, FIS) or with credit content (Moody's, S&P).
- The 2024–2026 race has shifted from extraction to the memo and agentic layer. Each incumbent launched or announced a GenAI memo product in this window: nCino in 2024, Abrigo in 2025, and S&P, Moody's (white paper), and FIS (coming soon) in 2026.
- Moody's and S&P differentiate on proprietary external credit data (ratings, research, private-company financials). That moat is weak for Nepali SMEs, which those databases barely cover.

### Gaps
- Finastra: no spreading or AI credit memo material surfaced. Its Fusion lending products should be checked directly.
- I could not confirm the nCino–FinSuite deal date and terms from a primary source. Wikipedia only, though I believe it was ~2021.
- No primary source on whether Moody's has acquired any AI spreading startup.
- "Evolve" was not researched; I could not identify which vendor it refers to.

## Q2. How do the spreading pipelines work end to end?

### Takeaway
All vendors describe the same pipeline:
1. Ingest PDFs, including scanned ones.
2. Run OCR plus ML extraction.
3. Map each line to the bank's own template or chart of accounts.
4. Run an accounting check comparing calculated totals with the reported totals.
5. Analyst reviews the result in a UI that shows visual error flags and links each cell back to its location in the source PDF.
6. The system learns from the analyst's corrections.
7. Ratios, trends, and multi-period analysis run downstream inside the LOS.

Covenant tracking sits in separate monitoring modules.

### Cited Findings
- **Moody's QUIQspread (2018 brochure):**
  - Extracts data automatically from "non-readable, PDF financial statements."
  - Maps to "your bank's customized templates."
  - Gives an intuitive UI for "validation and quality control."
  - "Gets smarter as it learns from your analyst's adjustments."
  - Feature callouts: "Link back from template to source PDF," "Visual cues highlight potential errors," "Persistent accounting check," and "Compares calculated vs. as-reported totals."
  - Natively integrated with other Moody's tools, plus an API.
  - Source: [Moody's QUIQspread brochure (2018)](https://dkf1ato8y5dsg.cloudfront.net/uploads/52/504/moodys-analytics-quiqspread.pdf).
- QUIQspread is described as trained on financials of more than 22 million private firms — [search summary of Moody's materials](https://www.moodys.com/web/en/us/insights/lending/automation-ai-and-the-future-of-lending-case-study-on-the-quiqspread-tool.html). This is vendor material and the date is unclear.
- **nCino Automated Spreading:**
  - OCR extracts structured and unstructured data.
  - Performs "line-by-line reconciliation" and flags unclear fields.
  - Supported documents: tax returns, audits, company-prepared statements, 10-Ks and 10-Qs.
  - Pulls documents from nCino Document Manager.
  - ML "learns from previous data mappings."
  - Feeds "Spreads" for ratio analysis, flexible templates, and trend analysis inside the commercial LOS.
  - Source: [nCino](https://www.ncino.com/solutions/automated-spreading).
- **FIS:** OCR plus ML extraction, mapped "to the system definition and chart of accounts," then fed into Credit Assessment — [FIS](https://www.fisglobal.com/banking-solutions/lending/commercial-lending/fis-commercial-lending-suite).
- **Monitoring and covenants:** Moody's Lending Suite Monitoring uses "data, models, and AI" to shift covenant and risk-signal monitoring from manual reviews to continuous monitoring — [Moody's case page / banking solutions](https://www.moodys.com/web/en/us/insights/lending/automation-ai-and-the-future-of-lending-case-study-on-the-quiqspread-tool.html).
- **Practitioner complaint:** a G2 reviewer of Sageworks/Abrigo says "the spreading capabilities could use improvement as it has caused for us to lose efficiency." G2's auto-generated cons also flag the credit analysis and collateral modules — [G2 Sageworks Lending reviews](https://www.g2.com/products/sageworks-lending/reviews).

### Inferences
- The table-stakes feature set is:
  - Source-linking from every spread cell back to the PDF.
  - Balance or total checks.
  - Error highlighting.
  - Bank-specific templates.
  - Learning from corrections.
- A Nepali entrant must match all of these, and must also handle NFRS-format statements, scanned Nepali or English audit reports, and Nepali numerals and fiscal years (Shrawan–Asar). Incumbent marketing is silent on all of these.
- Incumbent spreading is tuned to US documents (tax returns, 10-K/Q). That is a localization gap an entrant can exploit.

### Gaps
- No vendor published details of the extraction model architecture, supported languages, or handling of handwritten or low-quality scans.
- No public documentation of the audit-trail data model.

## Q3. How does credit memo / narrative generation work (GenAI, 2023–2026)?

### Takeaway
The pattern is the same everywhere:
1. The bank uploads its memo template and credit policy.
2. The agent applies the template and drafts from internal spreads, origination data, and external data.
3. The analyst refines the draft through chat, with citations and lineage.
4. The draft routes through the bank's existing approval flow with audit trails.

Renewals get drafted in advance; new deals get a tailored first draft.

### Cited Findings
- **Moody's Credit Memo, four-step workflow (white paper, Sep 2026):**
  1. "Create your smart template": upload your existing credit memo and policy, and "the agent instantly learns your structure and rules."
  2. "Generate the first draft": the agent "automatically applies the right template for new deals, renewals, or modifications. Most renewals are largely pre-generated… new or complex deals… pulling internal data, financials, and Moody's insights to produce a tailored memo in minutes."
  3. "Refine through conversation": the built-in assistant answers questions, highlights risks, and compares the draft with policy.
  4. "Collaborate and finalize": comments, audit trails, and approval routing.
  - Source: [Moody's credit memo white paper, 8 Sep 2026](https://www.moodys.com/web/en/us/site-assets/moodys-credit-memo-white-paper-8Sep2026.pdf).
- The same white paper says a credit memo "involves more than 20 components." It cites four trends: connected narratives, policy-aware drafting, governance and lineage (source citations, human approval), and clear credit storytelling — [same](https://www.moodys.com/web/en/us/site-assets/moodys-credit-memo-white-paper-8Sep2026.pdf).
- S&P Credit Memo Builder offers in-line citations to exact sources, upload of additional documents, AI-assisted revisions, flexible prompting, and analyst-in-the-loop review. S&P says it "is not a substitute for independent credit analysis" — [S&P press](https://press.spglobal.com/2026-06-04-S-P-Global-Launches-Agentic-AI-Powered-Credit-Memo-Builder-TM-to-Streamline-Credit-Analysis).
- nCino Banking Advisor drafts deal and credit memo narratives (GA June 2024). nCino states that no financial institution's data is used to train the Banking Advisor language models — [nCino via Nasdaq](https://www.nasdaq.com/press-release/ncino-deploying-banking-advisor-generative-ai-solution-drive-new-efficiencies-0).
- The nCino Analyst Digital Partner (Apr 2026) targets commercial relationship and annual reviews — [FF News](https://ffnews.com/news/ncino-analyst-digital-partner-cuts-commercial-relationship-review-time-by-up-to-70-enabling-financial-institutions-to-build-an-ai-augmented-credit-workforce).
- Abrigo Lending Assistant generates narratives from "your institution's existing data in Abrigo" — [Abrigo](https://www.abrigo.com/ai-hub/products/lending-assistant/).

### Inferences
- The differentiators are now governance features: citations, lineage, policy checks, and human approval. A clean memo draft alone does not differentiate.
- Pre-generated renewal and annual-review memos are the volume wedge. nCino's 60–70% figure is for reviews, and Moody's highlights pre-generated renewals. Nepali banks' annual renewal cycles are a natural first use case.

### Gaps
- None of the vendors disclosed which LLMs they use or where inference runs, except nCino's no-training statement.

## Q4. Published benchmarks (time saved, accuracy, throughput)

### Takeaway
Public numbers are all vendor-reported. No independent benchmarks exist. Key figures:
- Spreading: about 70–75% processing time saved and over 95% extraction accuracy.
- Memos: Taishin cut report time from 20 to about 4 hours (the formal case study says "up to 50%" on certain tasks).
- Reviews: nCino reports a 60–70% cut in review time.

### Cited Findings
- QUIQspread: "more than 70% savings in processing time" — [Moody's QUIQspread brochure, 2018](https://dkf1ato8y5dsg.cloudfront.net/uploads/52/504/moodys-analytics-quiqspread.pdf).
- QUIQspread "average accuracy of over 95%" for completed spreads — [Moody's materials via search](https://ma.moodys.com/rs/961-KCJ-308/images/Presentation%20-%20Getting%20Smarter%20with%20Every%20Spread%20%E2%80%93%20Automate%20your%20Spreading%20Process.pdf). The methodology is not disclosed.
- The Nedbank QUIQspread case gives qualitative benefits only (time saving, consistency, fewer errors) — [Moody's](https://www.moodys.com/web/en/us/insights/lending/automation-ai-and-the-future-of-lending-case-study-on-the-quiqspread-tool.html).
- nCino Automated Spreading "can reduce the time it takes to spread and process financial statements by 75 percent." This is a ~2022 vendor claim — [nCino investor release via search](https://investor.ncino.com/node/8911/pdf).
- **Taishin International Bank (Moody's Credit Memo):**
  - Before: "up to 20 hours per report… almost three working days," with documents spread across "more than a dozen platforms" (12+).
  - Results: "up to 50% time savings in certain aspects of credit analysis," and the corporate portfolio grew 18.3% in 12 months. The growth is not causally attributed.
  - Volume: Taishin generated more than 4,300 credit proposals in one year.
  - Source: [Moody's white paper, Sep 2026](https://www.moodys.com/web/en/us/site-assets/moodys-credit-memo-white-paper-8Sep2026.pdf).
  - Moody's e-book cites 20 hours reduced to 4, sourced to Business Weekly Taiwan (March 2026) — [Moody's e-book](https://www.moodys.com/web/en/us/site-assets/moodys-unlocking-capacity-for-growth-e-book-v3.pdf). Conflict: this is stronger than the formal case study's "up to 50%."
- An unnamed APAC bank cut processing time by half with Moody's Automated Credit Memo (2024 whitepaper) — [Moody's](https://ma.moodys.com/MC-48287-SOC-2024-Automated-Credit-Memo-Whitepaper-Post_LP.html).
- A Moody's AI Studio presentation at an AWS summit cited credit memo generation falling from 40 hours to 2–3 minutes. This is a third-party write-up with no named customer — [ZenML LLMOps database](https://zenml.io/llmops-database/multi-agent-ai-platform-for-financial-workflow-automation).
- nCino Analyst Digital Partner: institutions are "reducing that effort by 60–70%" for commercial relationship reviews (Apr 2026) — [FinTech Global](https://fintech.global/2026/04/16/ncino-unveils-ai-credit-analyst-agent-to-transform-commercial-lending/).
- One US enterprise nCino customer saves 160,000 hours a year using Banking Advisor's "locate and file" feature. PYMNTS estimates this at more than $5.5M a year at median loan officer pay — [PYMNTS](https://www.pymnts.com/?p=4119688).
- Abrigo estimates agentic AI could cut manual lending-ops work by more than 40%. This is a projection, not a measurement — [FF News](https://ffnews.com/thought-leadership/abrigo-launches-agentic-ai-platform-to-supercharge-community-bank-lending).
- Moody's Research Assistant claims "up to 30% time savings" for research. This is vendor-reported — [Moody's GenAI](https://www.moodys.com/web/en/us/about-us/innovation-technology/gen-ai.html).

### Inferences
- A credible entrant claim would be spreading time down 70–75% and memo-drafting time down about 50%, measured with a published methodology. Independent measurement would itself differentiate, since no incumbent publishes one.

### Gaps
- No field-level accuracy, straight-through-processing rate, or minutes-per-spread data from any vendor. No independent analyst benchmarks (Celent, Aite-Novarica, Chartis) were found in this pass.

## Q5. Pricing, business model, sales cycle, target customer size

### Takeaway
Nobody publishes prices. Licences are enterprise subscriptions. nCino has moved to platform pricing plus consumption-based "Intelligence Units" for AI. Implementation takes months.

### Cited Findings
- nCino prices AI through "Intelligence Units" (IUs), aligning cost "with customer usage and value obtained." More than 230 customers had bought IUs, up from 110 in late 2025. Early adopters used up their first bundles and bought more — [PYMNTS](https://www.pymnts.com/?p=4119688).
- nCino has moved 38% of total ACV to a new platform-based pricing model. Banking Advisor usage rose 25x from October to March. FY26 Q4 call — [AOL transcript](https://www.aol.com/finance/ncino-ncno-q4-2026-earnings-132918582.html).
- nCino renewed 20 of its largest US enterprise customers (over $900B in assets) on multiyear deals, with an average ACV uplift of more than 10% — [PYMNTS](https://www.pymnts.com/?p=4119688).
- Abrigo: pricing is "contact vendor" on G2 and Capterra, with no free trial. One G2 reviewer wanted "better pricing" but called it "extremely competitive" — [G2 Abrigo pricing](https://www.g2.com/products/abrigo-loan-origination/pricing); [Capterra](https://www.capterra.com/p/210267/Sageworks-Lending-Solution/). Abrigo Loan Origination is rated 4.6–4.7/5 on G2 (70–80 reviews), with some reviews incentivized — [G2](https://g2.com/products/abrigo-loan-origination/reviews).
- Implementation example: Platinum Bank went live on nCino "in just under six months" — [nCino](https://www.ncino.com/solutions/automated-spreading).
- Target segments: nCino and Moody's sell to community banks through to global banks. Abrigo and Baker Hill focus on US community banks and credit unions. S&P Global's sources here focus on large and international banks.

### Inferences
- Incumbent pricing needs USD enterprise budgets and implementations of six months or more. Per-spread or usage pricing in NPR is a plausible wedge for Nepali "A"-class commercial banks (about 20) and development banks.

### Gaps
- No list prices, per-seat or per-spread rates, or typical ACV for spreading modules. No published sales-cycle lengths.

## Q6. Deployment, data residency, security

### Takeaway
nCino is cloud-only (Salesforce). Abrigo runs on AWS. Moody's offers SaaS and cloud. FIS supports both on-prem and cloud. On-prem or in-country hosting matters in Nepal, and only FIS clearly offers on-prem among the spreading vendors.

### Cited Findings
- FIS Commercial Lending Suite "supports on-premises or cloud deployment" with open APIs — [FIS](https://www.fisglobal.com/banking-solutions/lending/commercial-lending/fis-commercial-lending-suite).
- Abrigo APX is built on AWS (announced through the AWS press room) — [AWS](https://press.aboutamazon.com/aws/2026/7/abrigo-launches-agentic-ai-platform).
- Moody's delivers through SaaS, APIs, and agents. Standard Bank moved CreditLens to the cloud. Rothschild & Co adopted Moody's SaaS (Sep 2024) — [Silicon UK](https://www.silicon.co.uk/press-release/standard-bank-moves-business-to-the-cloud-with-moodys-analytics); [Moody's](https://www.moodys.com/web/en/us/insights/lending/automation-ai-and-the-future-of-lending-case-study-on-the-quiqspread-tool.html).
- nCino states that no financial institution's data trains the Banking Advisor models — [Nasdaq](https://www.nasdaq.com/press-release/ncino-deploying-banking-advisor-generative-ai-solution-drive-new-efficiencies-0).

### Inferences
- Nepal Rastra Bank IT and data-localization expectations favour in-country or on-prem deployment. Cloud-only incumbents (nCino on Salesforce) are structurally disadvantaged there.

### Gaps
- No vendor-specific certification lists (SOC 2, ISO 27001) or regional data-centre lists were retrieved in this pass.

## Q7. Presence in emerging markets, South Asia, and the Middle East

### Takeaway
Incumbent spreading and memo deployments are visible in North America, Europe, South Africa, Taiwan, and Japan. I found no published CreditLens, QUIQspread, nCino spreading, or S&P memo deployments in Nepal, India, Bangladesh, Sri Lanka, or the GCC.

### Cited Findings
- Moody's Asia references: Taishin International Bank and Bank SinoPac (Taiwan). Africa: Nedbank and Standard Bank (South Africa) — [Moody's Taishin](https://www.moodys.com/web/en/us/insights/lending/Taishin-International-Bank-modernizes-credit-assessment-workflow-with-Moodys-Credit-Memo.html); [SinoPac](https://www.moodys.com/web/en/us/insights/lending/bank-sinopac-case-study.html).
- Moody's runs Singapore banking conferences with a "South & Southeast Asia focus," but no South Asian software client was found — [Moody's events](https://events.moodys.com/2023-mip19945-global-banking-series-singapore).
- nCino's international footprint: Japan (2019 JV; Hachijuni Nagano Bank and Hiroshima Bank in FY27, both for consumer lending), plus entities in the UK, Germany, Spain, and France (2022). Management expects international revenue to be accretive to growth from FY27 — [nCino Hachijuni](https://www.ncino.com/news/hachijuni-nagano-selects-ncino-japan); [nCino Spain/France](https://www.ncino.com/news/ncino-opens-new-entities-spain-france).
- A local competitor exists in India: Lentra (lending cloud), which acquired thedatateam — [Entrepreneur India](https://www.entrepreneur.com/en-in/news-and-trends/lentra-acquires-ai-startup-thedatateam/430382).

### Inferences
- South Asia looks underserved by the global incumbents. Likely reasons are price points, NFRS/IFRS local formats, and deployment constraints. The realistic competition in Nepal is in-house Excel templates, local core-banking and LOS vendors, and possibly Indian lending-cloud vendors (Lentra and similar). Global incumbents are unlikely competitors there.

### Gaps
- No evidence was found either way on Moody's or S&P deployments in Nepal, India, or Bangladesh, or on GCC spreading deployments (e.g., CreditLens in UAE or Saudi banks). This needs targeted local-press searches.
- Indian and regional spreading or LOS vendors (e.g., Lentra, Nucleus, Perfios) are not covered here. They are probably more relevant direct competitors for Nepal.
