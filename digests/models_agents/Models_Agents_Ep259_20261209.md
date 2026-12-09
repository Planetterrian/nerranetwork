# Models & Agents
> **OpenAI models helped Microsoft trace and patch a .NET Framework flaw across Exchange and SharePoint.**

**What You Need to Know:** OpenAI's Codex and Daybreak models located a serious .NET vulnerability that Microsoft has now fixed, showing how AI can compress the full discovery-to-patch cycle for widely deployed software. On the research side, new guardrail and decision-model papers deliver concrete latency and cost numbers that matter for production agents. Builders should watch the Reflex-Guard latency figure and the Jev decision-model cost ratio this week.
---
### Top Story
Microsoft has patched a serious vulnerability in .NET Framework on Windows after OpenAI models traced the flaw through Exchange and SharePoint. The models helped determine how far the same bug reached across different products. OpenAI coordinated the disclosure with Microsoft. The episode illustrates how AI shortens the time between finding a flaw and patching the last affected machine. Source: [x.com](https://x.com/OpenAI/status/2130429982266843333)
---
### Model Updates

**Where Decisions End and Generation Begins: Discriminative Decision Primitives for Medical Agents — arXiv NLP**
Jev, a 7B-scale discriminative decision model, matches or exceeds gpt-5.6-sol on five of 18 MedDecisionBench tracks while costing 228 times less and running more than ten times faster. A confidence rule that routes only low-confidence Jev decisions to the LLM recovers full LLM accuracy at 59% of the LLM-only API cost. The benchmark covers nine recurring medical decision steps across 9,310 items. Source: [arxiv.org](https://arxiv.org/abs/2612.11744)

**fihrIA-ASR: State-of-the-Art Speech Recognition and Semantic Evaluation for Moroccan Darija — arXiv NLP**
The 1.7B fihrIA-ASR model reaches 6.09% mean SER on held-out Darija benchmarks while running 7x faster than larger open-weight systems. Its 0.6B 4-bit variant transcribes at 6x real time on a laptop CPU. A new 89,000-token Darija tokenizer cuts subword fertility by 42% and the work introduces a human-validated Semantic Error Rate that correlates 0.71 with native judgments. Source: [arxiv.org](https://arxiv.org/abs/2612.11785)

**Seeing Is Not Using: Revisiting Visually Grounded Reasoning in Multimodal Reasoning Models — arXiv NLP**
Grounding bounding boxes into reasoning traces changes average benchmark scores by at most 0.2 points across 17 tasks for three different trace sources. The only clear gain appears on counting tasks with synthesized traces. Trace source itself moves scores by up to 2.5 points, indicating models mostly learn the format rather than condition reasoning on the boxes. Source: [arxiv.org](https://arxiv.org/abs/2612.11792)

**Errors Cascade but Answers Survive: Self-Exciting Error Dynamics in Mathematical Chain-of-Thought Reasoning — arXiv NLP**
An AR(1) model shows an error at step t raises the probability of error at step t+1 by 1.4-3.0x across five architectures. A controlled injection experiment on 499 paired chains finds 75-95% still reach the correct final answer, mostly through genuine self-correction. The self-excitation ratio R is proposed as a step-level diagnostic for reasoning quality. Source: [arxiv.org](https://arxiv.org/abs/2612.11852)

**How Compression Breaks Long Chain-of-Thought: Collapse, Dilation and Non-Termination — arXiv NLP**
Severe 3-bit or 50%-sparsity compression raises non-termination in 48 of 49 model-task combinations. Calibrated 4-bit quantization of a larger model stays close to a smaller dense model at equal weight memory while 3-bit does not. A causal loop detector recovers accuracy with 29-64% fewer tokens than forcing an answer on loop-dominated compressors. Source: [arxiv.org](https://arxiv.org/abs/2612.11997)
---
### Agent & Tool Developments
**IMPACT: Measuring Conditional Workflow Responses to Single-Span Model Substitution in Stateful LLM Agents — arXiv NLP**
IMPACT runs a four-condition protocol from a restored pre-invocation state to isolate substitution effects across 88,080 live continuations on AppWorld, LoCoMo, and SWE-bench. Local agreement and final quality often diverge, and resource savings do not consistently align with task outcomes. The resulting atlas supports explicit quality-risk-resource trade-off decisions for offloading. Source: [arxiv.org](https://arxiv.org/abs/2612.11747)

**Agents in the Archive: Does an Agentic Loop Improve LLM Transcription and Extraction of Historical Print? — arXiv NLP**
Mabillon, an open-source agent, zooms on uncertain page regions and checks output before continuing. On 120 printed pages it improves Claude Haiku 5.5 character error rate from 0.137 to 0.077 and GPT-6.1 Sol extraction F1 from 0.903 to 0.948 on the two sources where single-call baselines failed. The other ten model comparisons show no significant gain while costing 1.97-9.35 times more. Source: [arxiv.org](https://arxiv.org/abs/2612.11774)

**GuardMem: A Risk-Aware Gated Long-Term Memory System for IoT Edge Agents — arXiv NLP**
GuardMem appends immutable raw logs and uses a bi-temporal state table to track permanent rules, temporary exceptions, and tentative plans without model calls on every write. It filters cold streams with causal mention frequency and gates commits with first-token log-probability margins. Across 1.5B-3.8B backbones it improves semantic conflict accuracy by 20.7-27.6 points and reduces Jetson AGX foreground TTFT P95 to 637.1 ms inside 1.33 GiB peak memory. Source: [arxiv.org](https://arxiv.org/abs/2612.12439)

**PatientLM: Controllable Patient Simulation for Interactive Medical Evaluation and Training — arXiv NLP**
PatientLM pairs a trained language model with a controller that governs disclosure order according to a structured patient intent. It most completely communicates case-specified information and requests while scoring highest on naturalness and automatic simulator-quality measures. The simulator unifies multiple multi-turn evaluation paradigms and surfaces weaknesses hidden by fixed patient trajectories. Source: [arxiv.org](https://arxiv.org/abs/2612.12583)
---
### Practical & Community
**Datasette 1.0 alpha JSON API advent calendar video — Simon Willison (AI builder)**
Today's video demonstrates creating restricted-access API tokens for inserting and updating data through the new JSON API in the Datasette 1.0 alpha. The 25-video series continues daily through the month. Source: [youtube.com](https://www.youtube.com/watch?v=bCYrY5N1Rzo)

**Cohere Transcribe 2 Nano running live in browser on WebGPU and iPhone — Simon Willison (AI builder)**
The ~265 MB quantized Transcribe 2 Nano model performs live transcription directly in the browser and works in Mobile Safari on iPhone. Source: [x.com](https://x.com/simonw/status/2130396474257309968)

**SPECTER3: Embeddings for scientific search and patent retrieval — Hugging Face Blog**
AllenAI releases SPECTER3 embeddings tuned for scientific literature and patent retrieval tasks. Source: [huggingface.co](https://huggingface.co/blog/allenai/specter3)

**See what worked in 2026 before you plan 2027, with Ask Advisor in Google Analytics. — Google AI Blog**
Google Analytics now offers conversational Gemini insights to diagnose 2026 performance and surface patterns for 2027 planning. Source: [blog.google](https://blog.google/products/marketingplatform/analytics/end-of-year-analytics/)
---
### Also Today
**Decision Models on Bengali: Accuracy, Calibration and Robustness to Romanization — arXiv NLP:** Jev leads all tested systems on five Bengali zero-shot tasks and maintains higher answer consistency under native-speaker romanization than rule-based romanization. Source: [arxiv.org](https://arxiv.org/abs/2612.11745)

**Interpretable Specifications for Sequential Refinement of LLM Output — arXiv NLP:** SGOR uses structured specifications and Sequential Monte Carlo sampling to repair cross-lingual instruction drift, with gains concentrated on low-quality initial outputs and culturally grounded tasks. Source: [arxiv.org](https://arxiv.org/abs/2612.11784)

**Breadth or Depth? Toward Adaptive Search in Reflective Prompt Optimization — arXiv NLP:** Independent root revisions often match lineage-enabled search; preserving feedback across rounds, not inheritance, drives most gains in reflective prompt optimization. Source: [arxiv.org](https://arxiv.org/abs/2612.11786)

**Coreference Signals in Pretrained Language Model Attention — arXiv NLP:** Adding pairwise attention features to hidden-state probes improves OntoNotes scores by 1.5-2.5 CoNLL F1 across 18 models up to 7B parameters. Source: [arxiv.org](https://arxiv.org/abs/2612.11810)

**FlashMEM: Bridging Agent Memory and Efficient LLM Inference — arXiv NLP:** FlashMEM reduces inference costs by 83.2-93.4% across three long-horizon agent benchmarks while cutting TTFT 30.2% versus prior PIC methods through KV reuse. Source: [arxiv.org](https://arxiv.org/abs/2612.11982)
---
### Under the Hood: Reflex-Guard Guardrail Pipeline
Reflex-Guard normalizes Base64 and other obfuscations before embedding so that harmful intent remains detectable even after surface token changes. The pipeline runs a 33M-parameter BGE encoder once, then feeds the fixed vector to a lightweight HistGradientBoosting classifier that outputs the final safety decision. End-to-end latency averages 69.8 ms because the heavy encoder is never re-run inside an LLM call. The design trades the higher recall of generative moderators for a 6.2% false-positive rate that stays acceptable in production. Builders should route only the 6% of traffic flagged by Reflex-Guard to a slower generative checker rather than applying the guardrail uniformly. Source: [arxiv.org](https://arxiv.org/abs/2612.11742)
---
### Things to Try This Week
- Test Reflex-Guard on your prompt logs to measure its 69.8 ms latency and 6.2% false-positive rate against your current moderation stack.
- Run Jev on any of the 18 MedDecisionBench tracks to see whether the 228x cost reduction holds for your decision-routing patterns.
- Try Cohere Transcribe 2 Nano in the browser on 8 kHz phone audio to check real-time performance on your own device.
- Load the SPECTER3 embeddings for a scientific or patent search workload and compare retrieval quality against your current embedding model.
---
### On the Horizon
Anthropic will continue engaging directly with California legislators on the new AI safety bills over the coming weeks. Source: [x.com](https://x.com/DarioAmodei/status/2130409054237298715)
