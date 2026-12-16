> **Deutsche Telekom deploys OpenAI models for real-time translation in phone calls.**

**What You Need to Know:** Deutsche Telekom is integrating OpenAI models and Codex to deliver live AI translation inside phone calls. The deployment targets multilingual customer service at scale. Watch how other telcos adapt similar low-latency voice pipelines this quarter.

---

### Top Story
Deutsche Telekom uses OpenAI models and Codex to embed real-time AI translation directly into phone calls. The system removes language barriers for customers and support agents during live conversations. It accelerates internal innovation cycles by letting teams prototype multilingual features without separate translation services. Source: [openai.com](https://openai.com/business/customer-stories/deutsche-telekom-iaw)

---

### Model Updates
**NVIDIA Kumo-Labs Tabular Language Prediction Model Brings Tabular In-Context Learning to LLMs:** Hugging Face Blog
NVIDIA released a tabular language prediction model that brings in-context learning capabilities to structured data tasks inside LLMs. The model enables LLMs to perform few-shot reasoning directly on tabular inputs without requiring task-specific fine-tuning. It supports prediction over rows and columns while preserving the original schema structure. Developers can now apply the same prompting patterns used for text to financial, scientific, and enterprise tables. Source: [huggingface.co](https://huggingface.co/blog/nvidia/nvidia-kumo-labs-tabular-language-prediction-model)

**How Gemini 4 is helping scientists accelerate their research:** Google AI Blog
Gemini 4 assists researchers with complex scientific workflows through improved reasoning over multimodal inputs. The model handles combinations of text, diagrams, molecular structures, and experimental data in a single context window. Early users report faster iteration on hypothesis generation and literature synthesis tasks. Google highlights its use in accelerating discovery pipelines across chemistry, biology, and materials science. Source: [blog.google](https://blog.google/innovation-and-ai/models-and-research/google-deepmind/gemini-4-accelerating-science/)

**SPECTER3: Embeddings for Scientific Search and Patent Retrieval:** arXiv NLP
SPECTER3 introduces embedding models at 270M, 0.6B and 4B parameters plus SPECTER-Bench covering 54 test sets for scientific and patent retrieval. The base model gains 0.065 nDCG@10 on trained tasks and 0.033 on held-out tasks while leading SPECTER2 by 0.107 overall. SPECTER3-small at 270M matches or exceeds larger general embedders such as Octen-Embedding-4B and harrier-0.6B. The 4B large model leads whole-corpus recall@100 at 0.838, and its 1,024-bit binary codes outperform the float embeddings currently serving Semantic Scholar’s snippet search. SPECTER3-late, a multi-vector variant, reaches parity with the base model after training on the same data. The models, data, and code are released publicly. Source: [arxiv.org](https://arxiv.org/abs/2612.23488)

**Scaling Laws for Speech-Only Language Models:** arXiv NLP
Speech-only language models follow distinct scaling trajectories from text models and require substantially more compute to reach equivalent linguistic accuracy. An IsoFLOP study across more than 50 model configurations trained on a 7M-hour corpus shows validation loss reliably tracks linguistic, vocal, and acoustic properties. The derived scaling laws indicate a capacity-hungry regime where optimal model size scales as N* ∝ C^0.70 while data scales as D* ∝ C^0.34. Extrapolation correctly predicted loss within 0.25 percent error when training compute-optimal models up to 7B parameters. Direct comparison against text LMs trained on transcripts of the same corpus confirms spoken LMs need orders of magnitude more compute for comparable linguistic performance.

---

### Agent & Tool Developments
**A more helpful creative agent in Google Flow:** Google AI Blog
Google Flow adds an improved creative agent that assists with iterative design and content generation tasks inside the Flow environment. The agent supports multi-turn refinement loops where users can iterate on visual and textual outputs without leaving the workspace. Early previews show tighter integration between generation and editing steps compared with standalone model sessions. The update targets designers and creators who need persistent context across successive revisions.

**Training LLM Agents to Recover from Tool-Response Interruptions:** arXiv NLP
TRIAL is an interruption-aware RL framework that trains agents to recover from runtime, integrity and consistency failures in tool responses across five benchmarks. The framework introduces an operational taxonomy covering execution timeouts, malformed responses, and inconsistent content. Experiments across three model scales show TRIAL outperforms both base models and standard GRPO baselines on average performance and recovery rate. It also reduces additional interaction cost during recovery while preserving general-task performance on seven out-of-domain benchmarks.

**MemForage: Learning to Forage in Structured Memory via Reinforcement Learning:** arXiv NLP
MemForage trains a 7B agent with hierarchical episodic memory and adaptive foraging to improve long-horizon dialogue QA on LoCoMo. The system preserves full conversation history without destructive compression and adjusts search depth according to question complexity. A reward shaping mechanism combines abstention, redundancy, and consolidation signals for fine-grained credit assignment. The resulting agent improves 4.84 F1 and 2.76 accuracy points over the strongest baseline on LoCoMo and transfers zero-shot to LongMemEval.

---

### Practical & Community
**ChatGPT Enterprise Users Can Now Access Enterprise Signals Report:** OpenAI
Eligible ChatGPT Enterprise users can now sign in to compare their organization against frontier firms in the Enterprise Signals report. The feature provides direct access to aggregated usage and capability benchmarks without leaving the ChatGPT interface. Organizations receive visibility into how their deployment patterns align with leading adopters. Access requires an Enterprise plan and is available through the existing sign-in flow. Source: [openai.com](https://openai.com/signals/enterprise-data/)

**New Anthropic Economic Index report on AI's impact on work:** Anthropic
AI-exposed industries in the US saw 20 percent productivity growth since 2022 versus 3 percent in less-exposed sectors. The report attributes part of the divergence to AI adoption while noting other contributing factors. Software and banking show the clearest exposure and the largest measured gains. The findings are based on industry-level productivity data tracked through 2026. Source: [anthropic.com](https://www.anthropic.com/research/economic-index-december-2026-report)

**Disrupting deceptive recruitment effort tied to Russia's war in Ukraine:** Anthropic
Anthropic, OpenAI and Meta disrupted coordinated activity using their platforms to recruit foreign nationals for Russia's war effort. The operation leveraged deceptive messaging across multiple services to target potential recruits. The three companies published joint indicators of the activity to aid further detection. No additional operational details were released beyond the shared indicators. Source: [anthropic.com](https://www.anthropic.com/news/disrupting-deceptive-recruitment-russia)

---

### Also Today
**Artificial Intelligence for Predicting Patient Reported Outcome Measures (PROMs) Scores from Free Text:** arXiv NLP
Transformer models reached 0.85 intraclass correlation predicting EQ-5D-3L scores from synthetic patient narratives with as few as 250 samples. Optimal performance occurred at 850 samples and 100-word narratives, yielding mean squared error of 0.03 and explained variance of 0.77. Data augmentation further improved results while shorter narratives consistently outperformed longer ones. The study used BERT, BioBERT, and DistilBERT fine-tuned for regression across 243 health states.

**PACE: Progress-Aware Curriculum from Execution Feedback for Agentic Reinforcement Learning:** arXiv NLP
PACE improves sample efficiency on ALFWorld, WebShop and search QA by prioritizing pre-error contexts with larger recent error reductions. The method maintains a pool of pre-error contexts grouped by task and error type, then applies hierarchical curriculum scheduling and skill-conditioned self-distillation. Error-incidence-weighted policy updates combine outcome and token-level advantages during joint training on partial and full rollouts. Experiments across two model sizes confirm gains over standard on-policy baselines.

**Validate, Diagnose, Distill: Meaning-First Evaluation of LLM Text Simplification for Accessible Psychosocial Counselling:** arXiv NLP
A 3B student model distilled from meaning-preserving zero-shot outputs matched its 40× larger teacher on core message retention in German counselling text. An LLM judge prompted with plain-language rules reached correlation with trained human raters on 1,465 ratings. When meaning preservation was scored first, the critic-refine loop dropped or diluted twice as many core messages as the zero-shot baseline. A blind human study confirmed the reversal in preference ordering.

**Efficiency or Collapse? Reward Shaping for Token-Efficient Mathematical Reasoning in GRPO Under Sparse Verifiable Rewards:** arXiv NLP
Penalizing length only on correct answers cut output tokens 26 percent on GSM8K while holding accuracy steady; penalizing every answer collapsed reasoning entirely. The selective penalty produced 137 tokens versus 185 without penalty on 500 held-out problems, with accuracy at 43.4 percent versus 42.0 percent under strict scoring. Applying the penalty to all answers caused mean completion length to fall from 191 to 6 tokens within ten training steps and never recover. The collapse occurs because early correctness rewards are zero, leaving only the length term to drive updates.

**InDIM: Compact Encoders for Indian Languages:** arXiv NLP
InDIM-small, a 32M-parameter encoder for 12 Indian languages plus English, runs 2.7× faster on CPU than its 140M parent while matching or exceeding it on 15 benchmarks. The model pairs a 128K-piece Unigram tokenizer handling native, romanized, and code-mixed text with a factorized 128-dimensional embedding. Continued training from mmBERT-small required activation outlier mitigation through weight decay and residual capping. It outperforms IndicBERT v1 on seven of twelve benchmarks and remains accurate under int8 quantization.

---

### Under the Hood: Reward shaping in GRPO for token-efficient reasoning
The common assumption that any length penalty will shorten reasoning without harming accuracy breaks down quickly once the penalty applies to every sample. Early in GRPO training the correctness reward is zero for the entire group, so the length term alone drives updates and the policy collapses to near-empty outputs within ten steps. Penalizing length only on correct answers avoids this trap because the length signal only influences samples that already receive positive outcome advantage. On 500 held-out GSM8K problems the selective penalty produced 137 tokens versus 185 without penalty while accuracy stayed within 1.4 points under strict scoring. The practical rule is therefore to apply length penalties exclusively to verified correct trajectories and to monitor mean completion length in the first 20 training steps; any sudden drop below 10 tokens signals that the penalty has begun overriding the correctness signal.

---

### Things to Try This Week
- Test Google Flow's updated creative agent on iterative design tasks to see how it handles multi-turn refinement compared with standalone Gemini sessions.
- Review the Anthropic Economic Index data for your industry to quantify recent productivity shifts in AI-exposed roles.
- Experiment with InDIM-small on CPU for Indian-language intent and slot tasks where the 2.7× speed gain matters more than marginal accuracy.
- Run the selective length penalty variant of GRPO on a small math dataset to observe whether the 26 percent token reduction holds under your verifier.
- Load the released SPECTER3 models and run retrieval comparisons on your own scientific or patent corpus using the new SPECTER-Bench test sets.

---
