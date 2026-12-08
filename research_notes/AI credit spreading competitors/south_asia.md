# South Asia: AI financial statement analysis, spreading and CAM automation (India, Nepal, Bangladesh, Sri Lanka, Pakistan)

Research date: 4 Dec 2026. About 18 searches and fetches. Most performance numbers are **vendor or bank self-reported**. I found no independent audits. Two key primary pages were blocked: IBS Intelligence returned 403 and Ada Derana returned 404.

## 1. India players: what they do, how, benchmarks, customers

### Takeaway
India has the clearest working examples of GenAI CAM: Perfios CAM AI (Aug 2025), AbleCredit (a GenAI CAM startup founded in 2023) and Tata Capital's in-house Azure OpenAI CAM. They all claim large turnaround (TAT) reductions, from "2 days to 20 minutes" up to "85% faster". Their CAMs are built on top of data rails specific to India: GST, ITR, bank-statement analysers and bureau (CIBIL) pulls. Nepal does not have these rails at the same depth.

### Cited Findings
**Perfios (Bengaluru)**
- Perfios launched "CAM AI" in Aug 2025. It is described as using domain-specific LLMs, RAG pipelines and agentic algorithms to extract and reconcile data from financial documents, GST filings and bank statements. Perfios claims it cuts multi-day credit assessments by up to 85%, lets lenders process up to 2x more applications, and has 50+ deploying institutions across India, SEA and MENA — [Business Standard / ANI press release](https://www.business-standard.com/amp/content/press-releases-ani/perfios-launches-cam-ai-powers-85-faster-underwriting-125081400018_1.html); [FF News](https://ffnews.com/newsarticle/insurtech/perfios-launches-cam-ai-powers-85-faster-underwriting); [Fintech Global](https://fintech.global/?p=211220)
- Perfios's earlier, non-GenAI CAM product combines multiple documents, flags risk and strength indicators, and checks the lender's credit policy to compute eligibility. Claims: 80% less CAM prep time and 5% lower fraud losses. It draws on other Perfios utilities (Bank Statement Analyser, bureau reports, income and tax statements, ITR data) — [SoftwareOne marketplace listing for Perfios CAM](https://platform.softwareone.com/product/cam/PCP-0970-2648)
- Perfios also sells a separate Financial Statement Analyser that produces real-time financial statement analysis and valuation reports from audited statements — [Perfios Document Analysers](https://perfios.ai/products/document-analysers/); [SoftwareOne listing](https://platform.softwareone.com/product/financial-statement-analyser/PCP-2999-5629)
- The product is sold as modular APIs and utilities through cloud marketplaces such as SoftwareOne/Microsoft, which points to cloud/SaaS delivery — [SoftwareOne vendor page](https://platform.softwareone.com/vendor/perfios/VND-5229-5864)
- **Acquisition of Karza Technologies (early 2022):** Perfios bought 100% of Karza for about INR 554.5 crore (about $73.5M), plus about INR 42.4 crore of equity subscription; total reported at about $80M, all cash. Karza was founded in 2015 and does onboarding automation, due diligence, monitoring and skip tracing. After the deal the combined company claimed 800+ financial institution clients. Perfios became a unicorn in Mar 2022 after raising from Bessemer and Warburg Pincus — [Inc42](https://inc42.com/buzz/exclusive-perfios-acquires-risk-management-startup-karza-for-80-mn); [The Paypers](https://thepaypers.com/fintech/news/india-perfios-acquires-karza-for-usd-80-mln); [YourStory](https://yourstory.com/2022/03/bengaluru-fintech-startup-funding-perfios-bessemer-warburg-pincus-acquires-karza-technologies)
- Customer counts vary by source and date: 200+ institutions in a 2020 profile, 500+ and 800+ in later ones — [YourStory 2020](https://yourstory.com/2020/12/bengaluru-based-perfios-automating-credit-underwiting-decisions-global-bfsi-companies); [Inc42](https://inc42.com/buzz/exclusive-perfios-acquires-risk-management-startup-karza-for-80-mn)

**Tata Capital (in-house build; the strongest lender-side benchmark)**
- Tata Capital has run AI-generated CAMs for SME and corporate underwriting since Sep 2024, scaled across products through 2025. Claims: TAT fell from "nearly two days to just 20 minutes", and credit productivity rose 30–35%. Output is a structured CAM of 20+ pages covering borrower and group profile, financial analysis, auditor comments, strengths, risks and policy deviations. The system summarises CIBIL reports and flags policy deviations — [Tata.com newsroom, Mar 2026](https://www.tata.com/newsroom/business/tata-capital-credit-advantage)
- Built on Azure OpenAI and Azure Document Intelligence. Users upload financials, reports and website links. Before this, credit managers read documents of 300+ pages by hand. The page gives no accuracy metric and does not describe a human-review step — [Microsoft AI First Movers: Tata Capital](https://www.microsoft.com/en-in/aifirstmovers/tata-capital)

**AbleCredit (Bengaluru)**
- Founded 2023. Uses GenAI to generate CAMs and risk profiles, and also offers an early-warning system and fraud detection. Claims credit reports in under 3.5 minutes, written to the lender's own credit policy. Customers are Indian banks, NBFCs and fintech lenders. Seed round of $1.25M (INR 10.4 Cr) — [Inc42](https://inc42.com/buzz/ablecredit-secures-funding-to-automate-credit-apps-detect-frauds/amp); [CB Insights](https://www.cbinsights.com/company/ablecredit)

**Crediwatch (Bengaluru)**
- An AI data and risk-analytics company that uses alternative data (statutory payment status, litigation, media sentiment, GST invoices, bank statements) together with financial ratios. Clients have included SBI, KVB, RBL Bank, ABFL and Capital Float. Raised a $3.2M Series A. It is positioned for early-warning and monitoring rather than CAM writing — [Inc42](https://inc42.com/buzz/crediwatch-raises-3-2-mn-in-series-a-funding-round-led-by-artis-ventures/); [Analytics India Mag](https://analyticsindiamag.com/crediwatch-startup-india/)

**Newgen Software (Indian LOS vendor that also sells into Nepal; see section 2)**
- Newgen's case studies include Nepali banks. See section 2 — [Newgen NMB case study](https://landing.newgensoft.com/hubfs/_2020%20Website%20files/Case%20studies/NMB%20Bank%20Accelerates%20Account%20Opening%20and%20Loan%20Origination%20with%20Newgen.pdf)

**Governance patterns in India**
- Crisil describes GenAI credit memos with a confidence level marked on each section, followed by human validation — [Crisil, Feb 2025](https://integraliq.crisil.com/content/dam/crisil/our-analysis/crisil-blogs/2025/02/banking-on-genai-for-credit-reports/banking-on-genai-for-credit-reports.pdf)
- HyperVerge (another Indian vendor) markets CAM automation and stresses source citation and disclosure of policy deviations — [HyperVerge blog](https://hyperverge.co/blog/automating-credit-assessment-memos-cam-the-next-big-leap-in-credit-decisioning/)
- RBI issued updated outsourcing and third-party risk directions in Nov 2025, which apply to vendor deployments — [RBI outsourcing risk directions, 27 Nov 2025](https://website.rbi.org.in/documents/d/rbi/ucbs-outsourcing-risk-27-11-2025-1904)

### Inferences
- The products that win in India sit on data rails: account-aggregator and bank-statement analysers, GST, ITR and bureau pulls. Extracting from financial-statement PDFs is only one input. The CAM is the layer that pulls these together.
- Tata Capital built in-house on a hyperscaler (Azure OpenAI with Document Intelligence). Large lenders may build their own instead of buying, while mid and small lenders buy (Perfios, AbleCredit).
- The benchmark claims to quote are: CAM TAT of days down to minutes (2 days to 20 min; under 3.5 min; up to 85%), and productivity +30–35%. None publish field-level extraction accuracy.

### Gaps
- **Not researched in depth, for lack of tool budget:** FinBox, Signzy, Scienaptic, CRIF India, Lentra, Nucleus Software and Fintra. Fintra returned no relevant results. These are mostly onboarding/KYC, bureau, decisioning or LOS players rather than spreading/CAM specialists, but I did not verify this.
- No public pricing for any vendor. Indian vendors typically price per API call or per report, but I found no source for this.
- No source found on Schedule III mapping or OCR accuracy on Indian-format statements.
- Perfios CAM AI: deployment model (on-prem vs cloud) and RBI data-localisation handling were not found because the primary article was blocked (403).

## 2. Nepal: existing vendors, what banks use, AI adoption, NRB stance

### Takeaway
I found **no Nepali vendor publicly selling AI financial statement spreading or automated CAM writing** for corporate or SME credit. The Nepali market has three groups:
- LOS and credit-administration vendors: SB Solutions, Newgen, F1Soft.
- ERP-linked digital SME lending: IMS Software, IMM Software.
- Retail AI credit scoring: finbots.ai via SB Solutions, and Nabil's decision analytics.

NRB issued a draft AI guideline in Dec 2025. It is risk-based, makes the board accountable, requires an AI steering committee, and needs board approval for third-party AI. It explicitly allows third-party AI for internal drafting, summarising and analysis.

### Cited Findings
**Vendors and deployments**
- **SB Solutions (Nepal):** Nepali lending-automation vendor; CEO Sanjog Mishra. Products include a Loan Management System, Insta Loan and Remit Loan — [ShareSansar, Jul 2023](https://www.sharesansar.com/index.php/newsdetail/sb-solutions-partners-with-singapore-headquartered-fintech-finbotsai-to-implement-ai-powered-credit-risk-modeling-platform-in-nepal-2023-07-27)
  - Implemented a Credit Administration Module at Nabil Bank, as part of its "Credit X" lending management system — [ShareSansar, Apr 2023](https://www.sharesansar.com/newsdetail/sb-solutions-implements-credit-administration-module-successfully-in-nabil-bank-2023-04-25)
  - Partnered with Singapore's finbots.ai (2023) to bring its creditX AI credit scorecard platform to Nepal. Vendor claims: approval rates +20%, loss rates −10%, opex −20%. No Nepali bank client was named — [ShareSansar](https://www.sharesansar.com/index.php/newsdetail/sb-solutions-partners-with-singapore-headquartered-fintech-finbotsai-to-implement-ai-powered-credit-risk-modeling-platform-in-nepal-2023-07-27)
  - Also signed with DigiHub to automate a credit platform — [ICT Frame](https://ictframe.com/?p=38574)
- **Newgen Software (India) in Nepal:** NMB Bank uses Newgen for online account opening and retail loan origination. A case study about "Nepal's top bank" describes a digital lending modernisation covering 2,500+ users across 248 branches — [Newgen NMB case study](https://landing.newgensoft.com/hubfs/_2020%20Website%20files/Case%20studies/NMB%20Bank%20Accelerates%20Account%20Opening%20and%20Loan%20Origination%20with%20Newgen.pdf); [Newgen Nepal bank case study](https://landing.newgensoft.com/hubfs/_2020%20Website%20files/Case%20studies/Case-study-Nepal-bank-document-management-digital-tranformation.pdf); [casestudies.com](https://www.casestudies.com/company/newgen-software/case-study/nmb-bank-accelerates-account-opening-and-loan-origination-with-newgen)
- **F1Soft (Nepal):** Sells an end-to-end lending solution with a Decision Analytics System for creditworthiness, plus a Loan Management System. It is oriented to instant or digital retail credit — [F1Soft blog](https://f1soft.com/blogs/digitizing-instant-credit)
- **IMS Software + Laxmi Sunrise Bank (Jun 2026):** A digital SME lending platform where the borrower's ERP data feeds the bank's lending system. Borrowers must use IMS's ERP. It is stated to comply with NRB's Digital Lending Guidelines. The article does not mention AI — [ShareSansar, 12 Jun 2026](https://www.sharesansar.com/newsdetail/laxmi-sunrise-bank-partners-with-ims-software-pvt-ltd-to-launch-digital-sme-loan-facility-2026-06-12)
- **IMM Software + Kumari Bank:** Described as "Nepal's first ERP-integrated digital lending platform", including for corporate enterprises — [Clickmandu](https://english.clickmandu.com/?p=9770); [ICT Frame](https://ictframe.com/?p=119204)
- **Nabil Bank (Jul 2026):** Announced an "AI era" strategy. Its phone loan uses an AI-based decision analytics system for automated approval. It is deploying a new LOS, core banking, BPM and RPA bots. The article mentions no OCR or document AI and names no vendors — [Onlinekhabar, Jul 2026](https://www.onlinekhabar.com/2026/07/1980723/nabil-bank-in-the-ai-era-the-face-of-nepali-banking-is-changing)
  - Nabil's chairman wrote in a column that the aim is to make Nabil "Nepal's first truly AI-ready bank by 2028". This is opinion, not a deployment report — [Kathmandu Post, Aug 2026](https://kathmandupost.com/columns/2026/08/10/how-emerging-economies-can-lead-with-intelligent-banking)
- A small Kathmandu firm, Intelligrow, offers LOS and underwriting built on Apache Fineract/Mifos — [Intelligrow](https://intelligrow.co/location/nepal/kathmandu/)
- A vendor blog (PDP Spectra) describes LLM+OCR loan-file pipelines for Nepali banks: "AI removes the assembly work; the bank makes the credit decision". It warns that OCR on Devanagari needs domain tuning and advises getting the operational wins first, then building toward AI-augmented credit with explicit NRB engagement. **This is vendor commentary, not evidence of deployment** — [PDP Spectra use cases](https://pdpspectra.com/blog/ai-in-nepal-banking-five-production-use-cases); [PDP Spectra compliance guide](https://pdpspectra.com/blog/ai-banking-nepal-compliance-guide)

**NRB regulation**
- **Draft AI Guideline (Dec 2025):** Prepared by NRB's Financial Institutions Regulation Department and released for stakeholder feedback. Main points:
  - Applies to Class A, B, C and D institutions, Nepal Infrastructure Bank, and payment system operators and payment service providers. Covered uses include credit scoring and risk management.
  - Each system must be assessed before deployment and labelled high-risk or non-high-risk.
  - The board stays accountable. Institutions need a cross-disciplinary AI steering committee and at least one senior manager with technology/AI risk expertise.
  - Customers must be told when AI is used and given explanations.
  - Third-party or ready-made AI is permitted for internal purposes such as drafting documents, summarising and analysing information.
  - The article does not mention data localisation — [Kathmandu Post, 12 Dec 2025](https://kathmandupost.com/money/2025/12/12/nepal-rastra-bank-drafts-ai-guideline-for-banks-and-digital-payment-firms)
- The draft requires board approval and notice to the Supervision Department when using third-party AI services — [eKantipur, Dec 2025](https://ekantipur.com/business/2025/12/11/en/proposal-to-form-an-ai-steering-committee-in-financial-institutions-49-31.html); [Annapurna Express](https://theannapurnaexpress.com/story/60594/)
- NRB first signalled AI guidance in Jul 2024 — [eKantipur, Jul 2024](https://ekantipur.com/en/business/2024/07/26/rastra-bank-to-make-ai-guidance-02-52.html)
- An NRB Executive Director has said loan approval, credit assessment, risk analysis and evaluation of customers' financial condition could be automated with AI. This comes via a search-result summary of NRB statements; the original statement was not verified — [Annapurna Express](https://theannapurnaexpress.com/story/60473/)
- **IT Guidelines 2012:** Cover IT governance, security and outsourcing. They allowed data to be stored abroad via cloud, with controls such as data segregation. Banks must clarify the data's jurisdiction at the start of an outsourcing or offshoring arrangement, and must have a DR plan — [NRB IT Guidelines 2012](https://nrb.org.np/bfr/it-guidelines-2012); [Republica](https://myrepublica.nagariknetwork.com/news/nrb-brings-in-it-guidelines-for-banks)
- **Data Center and Cloud Services Directive 2081 (Jan 2025, from the government's Department of Information Technology, not NRB):** Data centres and cloud providers must register. A secondary source says NRB limits payment service providers to storing data in registered data centres; I have not verified this against NRB text — [ICT Frame](https://ictframe.com/?p=69151)
- NRB amended the Integrated Directive on Payment Systems 2080 (Mar 2025) for cyber risk and asked data centres and cloud providers to be listed — [eKantipur, Mar 2025](https://ekantipur.com/business/2025/03/07/en/rastra-bank-has-introduced-a-new-arrangement-for-digital-payment-security-43-31.html)
- NRB published Risk Management Guidelines 2026 (Sep 2026) for Class A, B and C institutions, including a credit risk section. I did not read its AI or IT content — [NRB PDF](https://www.nrb.org.np/contents/uploads/2026/09/Risk-Management-Guidelines-2026.pdf)
- A World Bank $95M operation (Feb 2026) supports sustainable and inclusive finance in Nepal — [World Bank](https://www.worldbank.org/en/news/press-release/2026/02/03/nepal-world-bank-approves-95-million-to-support-sustainable-and-inclusive-finance)

### Inferences
- The white space in Nepal appears real. Existing vendors digitise workflow (LOS, credit administration) or score retail and ERP-linked SME loans. None publicly claim to extract audited balance sheets, P&L, appropriation accounts and annexures into the bank's appraisal sheet, or to draft the credit analysis narrative.
- The NRB draft explicitly allows third-party AI for "drafting documents, generating summaries, analysing information". A drafting and spreading assistant, with the human credit officer deciding, probably falls on the lower-risk side. It would still need board approval, steering-committee oversight and notice to Supervision.
- Because cross-border cloud is permitted under the 2012 guidelines but now sits beside registration rules for data centres, the safest pitch to Nepali banks is probably on-prem or a Nepal-hosted deployment, with an option to keep LLM calls local. This is inference, not a confirmed rule.
- Integration targets: Newgen (NMB and others), SB Solutions Credit X (Nabil credit administration) and F1Soft are the LOS layers a new tool would need to export into or partner with.

### Gaps
- **No evidence found** of these doing financial statement analysis or credit appraisal AI: Mercantile/Pumori, Swift Technology, Young Innovations, CloudFactory, Leapfrog, Fusemachines, Cedar Gate.
- Could not confirm whether any Nepali bank uses Finacle LOS.
- Could not find what most Nepali banks use today for corporate and SME appraisal. Presumably in-house Excel CAM templates plus LOS workflow, but no source was found.
- Could not confirm whether the NRB AI guideline was finalised after Dec 2025.
- Could not find an updated NRB IT Guideline (post-2012) or the "Cyber Resilience Guidelines 2023" text.
- No pricing data for any Nepali vendor.

## 3. Bangladesh, Sri Lanka and Pakistan comparables, and small-market lessons

### Takeaway
In these markets, AI credit underwriting is being launched by **banks themselves** (Sampath and ComBank in Sri Lanka; BankIslami in Pakistan, built in-house), more than by local spreading or CAM vendors. I found no dedicated financial-spreading or CAM-writing vendor in any of the three countries.

### Cited Findings
- **Sri Lanka:** Sampath Bank launched an AI-driven lending ecosystem in Apr 2026 with "paper-light" approvals in seconds — [Daily FT](https://www.ft.lk/financial-services/Sampath-leads-Sri-Lanka-s-lending-transformation-with-AI-enabled-credit-intelligence/42-791304); [Daily Mirror](https://www.dailymirror.lk/business-news/Sampath-Bank-leads-Sri-Lankas-lending-transformation-through-AI-enabled-credit-intelligence/273-339351)
- **Sri Lanka:** Commercial Bank of Ceylon announced "Sri Lanka's first AI-powered SME Credit Underwriting Solution" (Jul 2025). The source page returned 404, so I could not verify the vendor or details — [Ada Derana Biz](https://bizenglish.adaderana.lk/combank-launches-sri-lankas-first-ai-powered-sme-credit-underwriting-solution)
- **Pakistan:** BankIslami launched FOCUS, an AI-powered credit and financing platform, in May 2026. It was built entirely by an internal team, which one report says eliminates external vendor costs — [BankIslami](https://bankislami.com.pk/?p=80240); [Digital Pakistan](https://digitalpakistan.pk/bankislami-launches-ai-powered-financing-automation-platform/)
- **Pakistan:** Faysal Bank and AsiaFIN/D-Voyager signed for AI cheque processing and RPA across more than 200 processes — [FF News](https://ffnews.com/news/asiafin-s-partner-d-voyager-and-faysal-bank-sign-strategic-partnership-to-accele-06011a78)
- **Regional structure (AFI, 2025):**
  - Pakistani commercial and microfinance banks mostly keep proprietary scoring models.
  - Sri Lanka's CRIB runs a public scoring model.
  - Bangladesh's central bank built a uniform internal credit-scoring methodology, but implementation is decentralised — [AFI SARFII report, 2025](https://www.afi-global.org/wp-content/uploads/2025/07/SARFII-Digital-Financial-Transformation.pdf)
- **Bangladesh:** Commentary says banks and NBFIs are integrating LOS with legacy core banking, and fintech tools help automate loan profiling and statement analysis. These are opinion pieces — [Daily Star](https://www.thedailystar.net/opinion/views/news/data-driven-lending-solution-bangladeshi-banks-3897401). An older (2017, **dated**) piece called automated underwriting "fairly new" in Bangladesh — [Financial Express BD](https://www.thefinancialexpress.com.bd/print/credit-underwriting-automation-bangladesh-perspective)

### Inferences (lessons for a small market such as Nepal)
- Large banks in small markets often build in-house: BankIslami in Pakistan, and Tata Capital in India on Azure. A Nepali vendor should expect "we'll build it ourselves" objections from top-tier banks. An alternative is to target mid-tier commercial banks, development banks and finance companies, or to partner with incumbent LOS vendors (Newgen, SB Solutions, F1Soft) as an add-on module.
- Nepali digital-lending news (IMS/Laxmi Sunrise, IMM/Kumari) shows banks announce vendor partnerships publicly and frame them as "Nepal's first" and NRB-compliant. A pilot with one bank plus an NRB-compliance narrative appears to be the local go-to-market pattern.
- The Indian benchmarks a buyer will compare against are:
  - CAM TAT: 2 days down to 20 minutes, or under 3.5 minutes.
  - Underwriting up to 85% faster.
  - Productivity +30–35%.

### Gaps
- No sources found on sales-cycle length, procurement process, pilot structure or local-currency pricing for bank software in Nepal, Bangladesh, Sri Lanka or Pakistan.
- No small-market spreading or CAM vendor survival stories found.
- Pricing models (per-report, per-seat, licence) for South Asian bank AI tools are not publicly documented in the sources I found.
