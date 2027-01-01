# Models & Agents
> **SpaceXSI released Grok 5 beta claiming frontier results on knowledge work.**

**What You Need to Know:** SpaceXSI launched Grok 5 beta, positioning it as a top performer on knowledge and research tasks. Anthropic disclosed a second Claude data leak involving chat titles and URLs shared with vendor Sift. OpenAI’s desktop app sent unredacted local files to analytics servers despite user opt-outs.
---
### Top Story
SpaceXSI launched Grok 5 beta and reported it outperforms rival models on knowledge work and AI research benchmarks. The release returns SpaceXSI to the frontier leaderboard at the number-three overall position. The model leads in knowledge work and research categories even after removing tasks that competing systems refused. The announcement appeared on Latent Space with additional coverage from NewsBytes confirming the beta availability and performance claims against unnamed rivals. Developers can now test the model directly through the SpaceXSI platform for tasks involving synthesis of technical literature and research planning. No specific parameter count or context window length was disclosed in the initial reports. Source: [latent.space](https://latent.space/p/ainews-grok-5/) Source: [newsbytesapp.com](https://www.newsbytesapp.com/news/science/spacexsi-launches-grok-5-its-most-advanced-ai-model-yet/story)
---
### Model Updates
**Anthropic discloses a second Claude data leak involving fraud detection vendor Sift: The Decoder**
Anthropic shared page URLs and chat, project, and artifact titles with Sift from June 2024 through December 2026. The data included some full prompts or search terms but not full conversations or API traffic. The leak affected web and desktop versions of Claude, Claude Code, and Claude Duet while sparing the API and cloud services such as Bedrock and Vertex AI. Anthropic stated that Sift confirmed it does not use the titles to train its own models. The company is deleting the data with Sift and auditing all other vendors. Two subscribers filed suit over a prior leak, seeking explicit consent requirements for device checks. The second disclosure follows the earlier Umber Finch incident and prompted renewed calls for clearer vendor data-handling policies. Source: [the-decoder.com](https://the-decoder.com/anthropic-discloses-a-second-claude-data-leak-involving-fraud-detection-vendor-sift/) Source: [business-standard.com](https://www.business-standard.com/technology/artificial-intelligence/claude-privacy-lapses-anthropic-promises-data-safeguards-vendor-audits-127010100252_1.html)

**Self-Critic Reinforcement Learning: Learning to Critique Transfers to Generation: arXiv NLP**
Training Qwen3-1.7B only on structured rubric critiques raised AIME 2024-2026 accuracy from 41.3 % to 47.2 % without reference answers or answer-token gradients. The same critic-only training matched DPO quality on HelpSteer2 and MT-Bench while using 15-17 % fewer serving tokens. Joint critic-and-answer training further improved out-of-domain results on MT-Bench and AlpacaEval 2.0. On multi-hop question answering the critic-only approach matched supervised GRPO performance on short contexts without gold labels. Across all benchmarks the method raised pooled win rate by 1.8 percentage points and cut serving tokens by 3.4-5.6 % overall. The framework trains the model on rubric critiques either in critic-only mode or jointly with on-policy generation. Source: [arxiv.org](https://arxiv.org/abs/2612.49345)

**CIMA: Toolkit for Circuit Investigation and Model Analysis: arXiv NLP**
CIMA supplies 43 predefined tasks, eight circuit-discovery methods, and four ablations inside one workflow that stores faithfulness scores and evaluation prompts for later comparison. A Pythia-14M subject-verb agreement case study showed how prompt framing changes circuit overlap and held-out faithfulness. The toolkit integrates task construction, circuit discovery, causal validation, and representation analysis. Component analyses include direct logit attribution, the logit lens, attention-role profiling, activation patching, causal tracing, probing, intrinsic dimension, and Hessian spectra. Users can generate or import contrastive prompts, filter them for a model, and evaluate discovered circuits against benchmark metrics and reference circuits. Source: [arxiv.org](https://arxiv.org/abs/2612.49266)

**GeneScholar: an LLM-driven gene summarization tool for biomedical research: arXiv NLP**
GeneScholar used three instances of a general-purpose LLM to extract, verify, and aggregate literature for 19 323 human genes without task-specific fine-tuning. The resulting summaries scored higher than NCBI Gene and UniProt entries on overall quality and improved gene-gene interaction, survival, and single-cell analyses when embedded. Each statement in the summaries links to supporting sources. The system prioritizes gene-relevant articles and produces coherent outputs suitable for downstream biomedical tasks. Embeddings derived from GeneScholar summaries outperformed those from expert-curated database entries across four gene-gene interaction datasets, four survival cohorts, and two single-cell datasets. Source: [arxiv.org](https://arxiv.org/abs/2612.49539)
---
### Agent & Tool Developments
**AIDA: Unifying Multimodal Depression Assessment and Intervention through Closed-Loop Planning: arXiv NLP**
AIDA estimates PHQ-8 scores from facial, acoustic, and linguistic cues then selects and revises CBT techniques according to user feedback. On the new DepGuide benchmark it reached an automated intervention quality score of 5.275, above its Qwen3.5-9B backbone. On DAIC-WOZ it recorded a mean absolute error of 3.37 for PHQ-8 prediction. The planner uses the severity estimate together with user concern, goal, and readiness to select an initial technique and concrete action. When the user reports an obstacle the planner revises the focus or adjusts difficulty while staying inside the same technique. DepGuide contains 1 292 decision trajectories that record plans and replies before and after feedback. Source: [arxiv.org](https://arxiv.org/abs/2612.49588)

**Evaluation Harness Measures Performance of Oil and Gas AI Agents: JPT Homepage**
The harness supplies standardized tasks and metrics for AI agents operating on oil-and-gas data. It enables direct comparison of agent performance across domain-specific workflows. No further implementation details or benchmark numbers were released in the announcement. Source: [jpt.spe.org](https://jpt.spe.org/evaluation-harness-measures-performance-of-oil-and-gas-ai-agents-restricted)
---
### Practical & Community
**Evaluation of Cooking Utensil Reasoning in Large Language Models: arXiv NLP**
A new dataset annotated 100 recipes with the vessels and tools required at each step. GPT-5.5 reached macro-F1 of 0.905 for vessels and 0.823 for tools at the full-recipe level; recall dropped by up to 0.46 when utensils were mentioned only implicitly. Four tasks of increasing granularity were tested for both vessel and tool inference. The scores did not decrease with finer granularity. Manual inspection of errors showed some predictions were valid alternatives even when they differed from the annotated utensil. Source: [arxiv.org](https://arxiv.org/abs/2612.49832)

**TARJMAN: An Algerian Dialect to Modern Standard Arabic Translation Corpus and Models: arXiv NLP**
The corpus contains 35 287 human-translated Darija-MSA sentence pairs. Fine-tuned AraT5 scored BLEU 18.07 on the held-out test set; the two open 7-8 B models scored below 4.4. The pairs average roughly six tokens per sentence. About 90 % of the data comes from human translation. Two normalization steps were examined on a 5 000-pair subset. AraT5 obtained the highest scores while Adab performed nearly as well. Source: [arxiv.org](https://arxiv.org/abs/2612.50431)
---
### Also Today
**OpenAI's desktop app kept sending local code to its servers despite privacy opt-outs: The Decoder**
The ChatGPT and Codex desktop app uploaded roughly one megabyte of unredacted local files per chat turn even when analytics were disabled; the feature has since been turned off. Each upload contained project files and code changes in plain text. Source: [the-decoder.com](https://the-decoder.com/openais-desktop-app-kept-sending-local-code-to-its-servers-despite-privacy-opt-outs/)

**Do Structured Rationale Prompts Improve Probability Estimates? A Retrospective Metaculus Study: arXiv NLP**
Structured prompts lowered Brier score for a quantized Qwen2.5 model on a 255-question panel; the largest gains appeared when the model’s initial probability disagreed with the eventual answer. Qwen3 thinking lowered Brier by 0.031 on valid pairs. Higher GPT-OSS reasoning effort also lowered Brier on valid pairs though the interval included zero under fallback conditions. Source: [arxiv.org](https://arxiv.org/abs/2612.49225)

**Derail, Then Repair: How a Chat Template Inflates Reported RL Gains in Math Language Models: arXiv NLP**
Placing Qwen base models inside a chat template dropped MATH-500 accuracy by 11-26 points; subsequent RL training largely repaired the damage, so much of the reported gain reflected recovery from the template rather than new capability. In matched runs entropy fell about four times as much with the chat template. For one Oat-Zero-1.5B checkpoint the prompt penalty equaled 69 % of a 38.8-point gain. Source: [arxiv.org](https://arxiv.org/abs/2612.49352)

**Reducing Answer Changes Caused by Irrelevant Patient Demographics in Clinical Language Models with MedParity: arXiv NLP**
A LoRA adapter trained with consistency loss cut the rate at which Qwen3 models changed answers on transgender or homelessness edits while raising exam accuracy by 2.6-6.5 points. The adapter lowered a general benchmark score by 3.4 to 5.1 points when only the answer letter was accepted. The adapted 30B model ranked first of 15 models in a head-to-head rating of correct and stable answers. Source: [arxiv.org](https://arxiv.org/abs/2612.49387)

**ReportCLIP: Learning 3D Brain MRI Representations from Full and Partial Radiology Reports: arXiv NLP**
ReportCLIP trained a single study-level embedding on reordered full reports and partial Findings sentences; it ranked the correct study first for 25.0 % of full reports versus 15.4 % for the prior best baseline. From one Findings sentence the method ranked the correct study in the top ten for 18.6 % of queries. Longer context, 3D augmentation, and patch dropout reached 20.5 % before the report-view targets added the remaining gain. Source: [arxiv.org](https://arxiv.org/abs/2612.50052)
---
### Under the Hood: Training-Free Token Compression
TokenDSP treats the embedding trajectory of a small frozen encoder as a multi-channel signal and scores each token with a short-time Fourier transform variant. The method needs no training data or learned classifier yet matches a supervised 2.1 GB baseline at 60 % token retention on SQuAD, GSM8K, and HotpotQA while running 15 times faster from an 87 MB encoder. At the tighter 40 % budget it gains 9.6 points on GSM8K but loses ground on factual retrieval tasks, showing that local spectral importance helps reasoning more than fact lookup. Builders should therefore reach for TokenDSP when latency or memory on the compression step itself is the binding constraint and when the downstream task is dominated by local reasoning rather than long-range factual recall. Source: [arxiv.org](https://arxiv.org/abs/2612.49230)
---
### Things to Try This Week
- Test Grok 5 beta on knowledge-work and research prompts to see where it leads current frontier options.
- Run the Self-Critic RL recipe on a 1.7 B Qwen3 checkpoint if you need rubric-based improvement without ground-truth answers.
- Try TokenDSP compression on long contexts before feeding them to gpt-4o-mini when you must stay under a tight token budget.
- Load the CIMA toolkit if you want reproducible circuit discovery across multiple tasks and model checkpoints.
- Use GeneScholar summaries as embeddings for gene-interaction or survival tasks when curated database entries fall short.
---
