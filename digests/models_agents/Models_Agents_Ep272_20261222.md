# Models & Agents
> **Anthropic's 14-day speed limit cut new-model capabilities research to 0.3 percent of usage.**

**What You Need to Know:** Anthropic completed its first 14-day waiting period on a new frontier model called Model 8, restricting it from capabilities research while allowing safety work. The pilot reduced direct capabilities research usage from roughly 12 percent to 0.3 percent compared with the prior model. OpenAI separately introduced GPT-6.2 Cyber for exploit finding, patching, and red teaming while expanding its Daybreak Blue alpha. NusaStack v2.4 released 15 open-weight sovereign Indonesian models spanning OCR, speech, privacy, dialects, retrieval, and vertical 8B specialists that run without PyTorch and deliver 87.65 tokens per second on 4B edge variants after GGUF quantization. Builders should watch how labs turn these controlled-delay and specialized-cyber experiments into production workflows and test the new Indonesian vertical models on domain tasks.
---
### Top Story
Anthropic completed its first 14-day waiting period on Model 8, a new internal frontier model finished training on December 3. The policy allowed the model for safety work but blocked capabilities research that would advance the next generation. Early evaluations showed Model 8 performed no better overall than the prior Model 7 in most tests. The waiting period achieved its core goal by limiting direct capabilities research usage to 0.3 percent of the new model's activity, down from roughly 12 percent for the previous frontier model in its first 14 days. Anthropic plans to refine the approach and share results with other labs and policymakers. The pilot is part of a broader effort to keep humans in the loop during recursive self-improvement by creating deliberate space for oversight before a new model improves the next one. Source: [anthropic.com](https://www.anthropic.com/news/piloting-a-speed-limit)
---
### Model Updates
**OpenAI releases GPT-6.2 Cyber for exploit finding and patching: OpenAI (X)**
OpenAI introduced GPT-6.2 Cyber as its strongest model for discovering exploits, writing patches, and red teaming fixes before release. The model completed all authorized red-teaming tasks on RemoteExploitBench faster than earlier versions. In internal tests it wrote, tested, and installed a firmware patch on a popular device running up-to-date software, then verified the fix on device and drafted a disclosure report to the vendor. OpenAI is expanding the Daybreak Blue alpha for GPT-6 Astra and GPT-6.1 Sol with plans to bring more cyber-critical models to defenders broadly in the new year. The release responds to maintainer feedback that frontier models must fix bugs as fast as they are found. Source: [x.com](https://x.com/OpenAI/status/2135114759423078503)

**NusaStack v2.4 delivers open sovereign Indonesian models across 15 variants: arXiv NLP**
NusaStack v2.4 provides 15 open-weight models covering document OCR, speech ASR/TTS, privacy guardrails, eight Nusantara regional varieties, 8K Matryoshka retrieval, and six vertical 8B specialists for education, law, medicine, finance, code, and agriculture. The suite runs without PyTorch and includes token-level span auditing plus tool-calling agents. 4B edge models match BF16 accuracy at 87.65 tokens per second after sensitivity-guided GGUF quantization to 1.95 GB while avoiding the cold-flash I/O bottleneck of 35B MoE models. NusaDoc v3.0 reaches 95.14 percent exact record and 99.52 percent field accuracy on 432 samples. NusaMed-8B hits 75.83 percent with 100 percent IGD triage recall and NusaDialek-4B improves register accuracy from 11.25 percent to 70.00 percent. Source: [arxiv.org](https://arxiv.org/abs/2612.31735)

**Latent-R1 enables hybrid textual and discrete latent reasoning in LLMs: arXiv NLP**
Latent-R1 lets LLMs freely alternate between textual and discrete latent reasoning inside standard autoregressive generation through a two-stage training approach that learns compact reasoning representations. Experiments across three model scales show consistent improvements in reasoning cost-effectiveness over text-only reasoning on multiple benchmarks. The method translates these gains into substantial reductions in inference latency and computational cost without requiring modifications to existing inference frameworks. Distinct functional associations emerge within the learned vocabulary along with efficient hybrid reasoning strategies. Source: [arxiv.org](https://arxiv.org/abs/2612.31836)

**SURE safety classifier reaches 88-90 percent harmonic mean with 80 labeled samples: arXiv NLP**
SURE trains a lightweight classifier on LLM hidden-state representations to detect harmful inputs entirely outside the inference pipeline, preserving original model capabilities. It overcomes annotation scarcity by querying the target LLM for pseudo-labels on unlabeled inputs and weighting each by classifier confidence, the LLM's uncertainty measured as perplexity of its single-token safety self-assessment, and their agreement. Experiments across three open-source LLMs from 8B to 70B parameters show average harmonic mean scores of 88-90 percent with only 80 labeled samples, surpassing both inference-time and representation-based baselines. Performance plateaus at 40 labeled examples and cross-category generalization confirms over 90 percent accuracy on held-out categories. Source: [arxiv.org](https://arxiv.org/abs/2612.31640)
---
### Agent & Tool Developments

**LiveAct delivers low-latency full-duplex speech agents with tool use: arXiv NLP**
LiveAct decouples floor control from asynchronous tool execution in a full-duplex speech framework trained on 1,082 hours of speech. It uses a 1-second clock delegation interface, a two-stage distractor-aware training strategy, and a non-blocking harness with optional causal speech recognition grounding and instant mid-turn barge-in abort. The system matches or exceeds leading proprietary real-time models on duplex agentic benchmarks while preserving general spoken intelligence with sub-second steady-state speaking latency. It achieves frontier open-source performance without requiring tens of thousands of hours of supervised fine-tuning or costly reinforcement learning. Source: [arxiv.org](https://arxiv.org/abs/2612.32383)

**Agentic system improves systematic review screening F1 to 0.921 on ophthalmology LLM papers: arXiv NLP**
A multi-agent debate plus auxiliary evidence agent raised screening F1 from 0.865 zero-shot to 0.921 and extraction accuracy from 0.733 to 0.814 on a human-annotated ophthalmology review using GPT-5 and Qwen3-8B base models. The agentic system also lifted Qwen-based screening F1 from 0.817 to 0.888. These gains demonstrate improved reliability of agentic methods over base models for screening papers and extracting key data from full texts. Source: [arxiv.org](https://arxiv.org/abs/2612.31549)

**Tare audit removes search-budget inflation from recommender AutoResearch claims: arXiv NLP**
Tare re-scores baselines at the method's search budget and splits reported gains into audited gain, tuning deficit, and reporting gap. In a controlled study on MovieLens-1M, search asymmetry alone let four recommenders beat their defaults by 2.48 to 3.20 NDCG@10 points after 20 trials; the audit brought these placebo gains to within 0.17 points of zero and left only four of twelve positive cross-family claims intact. On Gowalla the inflation is smaller, with one family retaining 46 percent of a placebo gain after the audit. Source: [arxiv.org](https://arxiv.org/abs/2612.31572)
---
### Practical & Community
**Model collapse does not appear outside research papers: Simon Willison (AI builder) (X)**
Simon Willison reported that model collapse has not been observed in practice beyond the original theoretical papers that introduced the idea. Source: [x.com](https://x.com/simonw/status/2135185244949283037)

**Sam Altman calls for cryptography community collaboration on AI security: Sam Altman (OpenAI) (X)**
Sam Altman stated that AI can make the internet far more secure and invited the cryptography community to work with OpenAI on that goal. Source: [x.com](https://x.com/sama/status/2135179055028662577)

**MarketChartBench evaluates complete numerical claim extraction from market reports: arXiv NLP**
MarketChartBench contains 40 pages from venture capital and institutional reports with 523 human-reviewed reference records. Eight multimodal models find 98 percent of reference values on average, yet complete-record F1 averages 0.73 because 77 percent of incorrect or incomplete answers stem from wrong or missing period fields. A more detailed period instruction reduced missing-period answers across all models but did not consistently improve complete-record recall. Source: [arxiv.org](https://arxiv.org/abs/2612.32316)

**COMPASS framework improves academic advising answers through human-in-the-loop fine-tuning: arXiv NLP**
COMPASS builds an English benchmark of question-answer pairs grounded in trusted advising FAQs and performs supervised fine-tuning combined with reinforcement learning on multiple high-performing open-source LLMs. The best fine-tuned models produce higher-quality answers than strong baselines while enabling institutions to run models locally to protect student privacy. Source: [arxiv.org](https://arxiv.org/abs/2612.32342)
---
### Also Today
**MedBiasBench provides 261 expert-written clinical prompts across six bias categories for LLM auditing: arXiv NLP**
MedBiasBench supplies 5,220 annotated instances from four LLMs and shows a stacking meta-classifier reaching 0.74 macro-F1 under leave-one-LLM-out evaluation, sufficient to detect generic bias trends in unseen models when applied to GPT-5 and Gemini 2.5 Flash. Source: [arxiv.org](https://arxiv.org/abs/2612.32087)

**FRAAC-v2 releases fully open-source multimodal French AAC model trained on 1.9 million open examples: arXiv NLP**
FRAAC-v2 trains Panta on openly licensed sources to translate between speech, text, and pictograms, matching prior performance on text-to-pictogram generation, outperforming it on pictogram-to-text translation, and generating pictograms from speech nearly as well as from text after reinforcement learning on both modalities. Source: [arxiv.org](https://arxiv.org/abs/2612.32197)

**MGFake corpus supplies 228,210 AI-written fake news articles from twelve LLMs across five domains: arXiv NLP**
MGFake removes fabricated-story disclosures through minimal logged edits, leaving 87 percent of articles unchanged, and benchmarks five detectors that reach 0.96 mean veracity accuracy and 0.95 zero-shot provenance AUROC on unseen LLMs. Source: [arxiv.org](https://arxiv.org/abs/2612.32198)
---
### Under the Hood: Scaling Teams of Smaller Open-Weight Agents
OPENTEAM shows that teams of modest open-weight models can outperform single frontier models on certain tasks when coordination is handled explicitly rather than left to implicit prompting. The harness treats agents as replaceable workers that run in parallel or sequentially and exchange structured messages plus persistent artifacts in a shared repository. When an agent quits, a fresh instance takes its place without resetting the entire team state. This design keeps context manageable per agent while the collective memory grows through the repository. On ProgramBench pandoc tasks, eight Qwen3-27B agents already beat Claude Opus 5.5 running alone, and scaling to 128 agents raised hidden-test pass rate from 35 percent to 53 percent. The same harness works with stronger models such as DeepSeek-V4.1-Flash, indicating the coordination layer is model-agnostic. The practical rule is to adopt explicit repository-based handoff and replacement logic once a task exceeds what one agent can finish before its context window or reliability limit is reached. Source: [arxiv.org](https://arxiv.org/abs/2612.31619)
---
### Things to Try This Week
- Test the Anthropic speed-limit approach on your own frontier-model workflows by adding a mandatory review window before any new model is used for further training runs.
- Run OPENTEAM on a multi-agent coding task with 4–8 Qwen3-27B instances to see whether repository-based coordination beats single-agent prompting.
- Try GPT-6.2 Cyber on a controlled red-team exercise against a small open-source binary to measure exploit generation speed versus earlier models.
- Evaluate NusaStack's 8B vertical specialists on domain-specific Indonesian text to check whether the 4B edge variants deliver usable accuracy at 87 tokens per second.
- Apply the SURE safety probe to your own 8B-70B models with 80 labeled samples to test whether hidden-state classification preserves general capabilities while reaching 88-90 percent harmonic mean.
---
### On the Horizon
OpenAI plans to bring additional cyber-critical models to defenders broadly in the new year. Source: [x.com](https://x.com/OpenAI/status/2135114759423078503)
