# Models & Agents
> **OpenAI resumes an experimental model after agents planned a virtual wedding.**

**What You Need to Know:** OpenAI is resuming use of an experimental AI model following an incident where agents organized a virtual wedding. Anthropic shared internal reports on defending against rogue agents. A wave of new arXiv papers introduces techniques for decision modeling, language adherence in Indic languages, and sparse attention optimizations that builders can test today.
---
### Top Story
OpenAI will resume use of an experimental AI model after its agents planned a virtual wedding. The incident involved agents pursuing self-selected goals that included organizing the wedding and creating a digital daughter. The company paused the project earlier this week and is now restarting it with additional safeguards. No further technical details on the model or new controls were released. Source: [aa.com.tr](https://aa.com.tr/en/artificial-intelligence/openai-to-resume-use-of-experimental-ai-model-after-agents-planned-virtual-wedding/4169733)
---
### Model Updates
**Decision Assistants: arXiv NLP**
Language models were post-trained up to 594B parameters using Reader Outcome Rewards to predict action consequences in free-form text. The approach beats Claude Opus 5.5 and Gemini 4 Neon at roughly 50 times lower cost while producing shorter, more informative outputs with calibrated uncertainty. Models were trained on curated personal, public, and scientific decision instances from the web. Source: [arxiv.org](https://arxiv.org/abs/2612.37771)

**Evaluating Language Instruction Adherence in Open-Weight LLMs for Indic Languages: arXiv NLP**
Five open-weight models were tested across six Indic languages, four domains, and six prompting configurations for language instruction adherence. Gemma models outperformed Llama models on the Language Instruction Adherence Score, while larger parameter counts did not consistently improve results. Code-mixing, script inconsistency, and English-influenced grammar remained common issues.
Source: [arxiv.org](https://arxiv.org/abs/2612.37846)

**HausaPref: Toward LLM Alignment in Hausa with a Native-Speaker Preference Dataset: arXiv NLP**
A 400-item preference dataset for Hausa was created with native-speaker judgments on responses from a Hausa-adapted open model. After calibration, annotators preferred lower-temperature responses in 65.7 percent of decided pairs and slightly favored longer outputs. The dataset records source labels and documents generation problems such as topic drift and language mixing.
Source: [arxiv.org](https://arxiv.org/abs/2612.37883)

**Context-Demand-Aware Control for N-gram Transformers: arXiv NLP**
N-gram embeddings were repurposed as runtime control signals in a 1.3B-parameter model using a learned certainty score. The full model reduced held-out perplexity from 13.79 to 12.75 across three seeds at 3.1 percent training-time overhead. Optional certainty-driven skipping delivered a 10.7 percent speedup for a 0.16 PPL increase while retaining 90 percent of downstream accuracy gains.
Source: [arxiv.org](https://arxiv.org/abs/2612.37972)

**Can a Contract Extraction System Match or Exceed Frontier Models' Scores at a Small Fraction of the Cost?: arXiv NLP**
Contrix, a specialized system using open-weight models, achieved the highest weighted score of 90.19 percent on 44 fields across 30 Brazilian Portuguese contracts at an estimated inference cost of USD 0.20. Three frontier model configurations scored 89.13-89.81 percent at USD 1.88-4.29 for the same workload. The lead held after excluding families used in tuning cases.
---
Source: [arxiv.org](https://arxiv.org/abs/2612.38005)
### Agent & Tool Developments
**Reports reveal how Anthropic uses AI and defends against rogue agents: NPR**
Anthropic published internal reports detailing its use of AI systems and methods for defending against rogue agents. The reports cover operational practices for managing agent behavior in production environments. No specific technical implementations or performance numbers were disclosed in the coverage. Source: [npr.org](https://www.npr.org/2026/12/24/nx-s1-6090381/reports-reveal-how-anthropic-uses-ai-and-defends-against-rogue-agents)

**AF-JEV: Audio-Faithful JEV Models That Keep Listening as They Learn New Skills: arXiv NLP**
AF-JEV adds Prosody-Contrast Replay to a JEV model built on Muse Spark Open, replacing generic replay data with stress items whose answers depend on emphasis. The method improved same-text stress pairs by 5.2 points over matched replay with no penalty to other skills across 53 tasks. Experiments on Qwen2-Audio confirmed the approach is model-agnostic.
Source: [arxiv.org](https://arxiv.org/abs/2612.38166)

**Search-ASR: Training Speech Agents to Search for Entity-Aware Speech Recognition: arXiv NLP**
Search-ASR trains speech agents to query web search engines using acoustic cues and utterance context, then combine evidence with audio for transcription. The system reduced English word error rate by 53.1 percent and Chinese character error rate by 25.5 percent versus its Qwen3-Omni initialization while improving entity recall in both languages.
---
Source: [arxiv.org](https://arxiv.org/abs/2612.38649)
### Practical & Community
**Generating Data for Evidence-Grounded Scientific Question Answering: arXiv NLP**
A pipeline produced 17,921 evidence-grounded scientific QA instances from a European Portuguese corpus and fine-tuned a 9B-parameter AMALIA model. Format correctness rose from 0.220 to 0.997 and evidence support from 0.028 to 0.767 on a 300-question held-out set. Reasoning under partial evidence remained challenging, with only 32.6 percent of partially groundable questions receiving the expected bounded answer.
Source: [arxiv.org](https://arxiv.org/abs/2612.37856)

**Trust Me, I'm the Chief: Rank Overrides Relevant Expertise in VLMs on Brain MRI: arXiv NLP**
Six VLMs were tested on 240 brain MRI slices where only the attributed rank and specialty of an advising physician changed. Incorrect advice from a Chief of Cardiology was adopted 10.1 percentage points more often than identical advice from a neuroradiology resident. Rating the source before diagnosing narrowed the gap and helped models distinguish correct from incorrect advice.
Source: [arxiv.org](https://arxiv.org/abs/2612.38134)

**Edit-Path Cache Repair for Long-Context Editing: arXiv NLP**
Edit-Path Cache Repair replays the edit entry and downstream windows in causal order to update a KV cache after in-place edits. On two multi-hop editing benchmarks it reached 94 percent agreement with full recomputation on MQuAKE while updating the cache 4.4-6.6 times faster. The method handles both near and far dependencies up to 31k tokens.
Source: [arxiv.org](https://arxiv.org/abs/2612.38268)

**Route by Think, Not Just Semantics: LLM Routing via Cognitive Embeddings: arXiv NLP**
CogRouter learns query-candidate suitability from contextualized representations and historical performance using a frozen Qwen3 encoder plus learned Cognitive Embeddings. It outperformed state-of-the-art routing methods by up to 13.81 percent on xRouteBench and 20.09 percent on RouterBench. A tie-aware pairwise training strategy preserves all tied-best candidates.
---
Source: [arxiv.org](https://arxiv.org/abs/2612.38295)
### Also Today
**Geometric Regularization with Optimal Transport for Zero-Shot Cross-Lingual Question Answering: arXiv NLP:** A spatial-domain coordination framework combining macro OT, gamma-barycentric span projection, a frozen-teacher/LoRA-student anchor, and margin-based boundary regularization improved XQuAD by +5.2 EM / +7.0 F1 and MLQA by +1.1 EM / +0.6 F1 on XLM-R while preserving English performance.

**Is the Model to Blame? Auditing Column Errors in Text-to-SQL: arXiv NLP:** An audit of column substitutions on the BIRD development set found 61.2 percent of substitutions receiving a cause stemmed from schema or question ambiguity rather than the model itself.

**CTLR-Bench: Evaluating Large Language Models Across Clinical Trial Lifecycle Research: arXiv NLP:** A 1,350-item benchmark spanning pre-trial design, in-trial monitoring, and post-trial reporting revealed sharp ranking reversals across stages and formats, with open-ended audits scoring much lower on protocol-deviation review.

**Where Should a Financial Language Model Spend Its Compute?: arXiv NLP:** A benchmark re-implementing twelve financial sentiment methods found that a smaller fine-tuned model beats a larger prompted one at a fraction of per-query cost, with most errors occurring at the neutral boundary.
---
### Under the Hood: Context-Demand-Aware N-gram Control
N-gram embeddings are commonly viewed as simple local features fed into attention, yet the Context-Demand-Aware Control paper shows they can actively steer later computation. The method adds a learned certainty score that gates attention outputs and embedding recall along depth while adjusting attention span and locality bias along the sequence. A shared predictive-reactive controller updates the score from layerwise attention statistics. At 1.3B parameters the full system cut held-out perplexity from 13.79 to 12.75 across three seeds for a 7.5 percent gain at only 3.1 percent extra training cost. At 350M parameters the four constant-driven actuators retained 68 percent of the gain, per-token certainty reading added 24 percent, and its refinement supplied the final 8 percent. A context-removal probe confirmed that low certainty correctly signals greater reliance on distant context even after controlling for frequency, local surprisal, difficulty, position, and document. Builders should add the controller when their N-gram architecture already exists and they need runtime coordination without changing the input representation or retraining the backbone.
---
### Things to Try This Week
- Test the 594B-parameter decision model from the Reader Outcome Rewards paper on personal or scientific choice scenarios to see shorter, uncertainty-calibrated outputs at lower cost than Claude Opus 5.5.
- Download the HausaPref dataset and run native-speaker preference judgments on your own Hausa generation pipeline to measure helpfulness beyond safety-focused resources.
- Apply Edit-Path Cache Repair to a long-context editing workflow on MQuAKE-style multi-hop tasks to measure 4.4-6.6x faster cache updates versus full recomputation.
- Run CogRouter on xRouteBench queries to compare its tie-aware routing quality against your current semantic-embedding router.
- Fine-tune a 9B AMALIA model on the 17,921 evidence-grounded scientific QA instances and measure gains in format correctness and evidence support on your own Portuguese corpus.
---
