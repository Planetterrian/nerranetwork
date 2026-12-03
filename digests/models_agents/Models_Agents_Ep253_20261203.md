# Models & Agents
> **OpenAI models can now run inside customer data centers through AWS AI Factories with dedicated infrastructure.**

**What You Need to Know:** OpenAI and AWS announced that customers can run OpenAI models in their own data centers via Amazon Bedrock, keeping inference inside the security perimeter while using the same APIs. The joint post-quantum cryptography statement from OpenAI, Anthropic, Google, Microsoft and others urges immediate migration to NIST PQC standards. Builders should watch the new Datasette Charts library for automatic chart suggestions and test cross-family latent message techniques like PreLat for multi-model systems.
---
### Top Story
OpenAI and AWS announced that customers can run OpenAI models inside their own data centers using AWS AI Factories through Amazon Bedrock. The service builds and operates dedicated infrastructure so inference stays within the customer's security perimeter. Teams continue to use the same Amazon Bedrock APIs they already call in AWS Regions. This follows yesterday's expanded Salesforce partnership that brings workflows into ChatGPT and the SpaceX agreement that added OpenAI models to Build. The move gives enterprises direct control over where frontier models execute without changing their existing integration code. Source: [x.com](https://x.com/OpenAI/status/2128193948124619259)
---
### Model Updates
**DualBO improves prompt search with staged strategy generation and dual-view Gaussian Process surrogate: arXiv NLP**
DualBO proposes distinct rewriting strategies before creating candidates, cutting average pairwise F1 from 0.68 to 0.32. A dual-view Gaussian Process combines task correctness vectors with semantic embeddings for more stable selection. On ETHOS, ARC, MMLU-Pro and HotpotQA it outperforms behavior-only and semantic-only Bayesian optimization while using substantially fewer model calls. Code is available at https://github.com/manulife-ai/dualbo. Source: [arxiv.org](https://arxiv.org/abs/2612.02673)

**Imagine Before You Answer adds inference-time planning for multi-turn dialogue: arXiv NLP**
The method couples a preference oracle, LLM user simulator and conversation-level value function to imagine H assistant-user exchanges before selecting a response. It evaluates trajectories with turn-level rewards or terminal scores and avoids comparing a policy against its own samples. Preliminary results on PRISM and ColBench show gains over direct sampling and Best-of-K selection, with effectiveness depending on the planning objective chosen. Source: [arxiv.org](https://arxiv.org/abs/2612.02814)

**DR-Tulu2-4B sets new state of the art among open Deep Research agents: arXiv NLP**
DR-Anything co-designs research tasks and simulated search environments from a document collection and seed questions, expanding a local corpus with likely agent queries. Local retrieval cuts search wait time per rollout 233-fold with no sim-to-real gap across web, finance and science domains. The resulting 4B model outperforms specialized agents nearly 10 times its size and matches general models nearly 100 times its size on 9 of 10 benchmarks. Source: [arxiv.org](https://arxiv.org/abs/2612.02821)

**DLA reduces memory in looped language models while improving task scores: arXiv NLP**
Decomposed Latent Attention stores the full-dimensional mean across loops and compresses remaining variation into low-dimensional contrast codes. DLA cuts resident memory 23.5% relative to LLA and DLA-SW cuts 15.2% relative to HLA on Ouro-1.4B-Thinking and Huginn-3.5B. Across twelve paired comparisons the variants improve task scores by 2.29 points on average on MATH-500, MBPP+ and QASPER. Source: [arxiv.org](https://arxiv.org/abs/2612.02990)
---
### Agent & Tool Developments
**Datasette Charts suggests charts automatically from data shape: Simon Willison**
The new charting library for Datasette analyzes column types and distributions to propose visualizations without manual configuration. A demo video shows the library in action on real datasets. The service is live at https://charts.datasette.io/. Source: [youtube.com](https://www.youtube.com/watch?v=gRBVV3mzfgA)

**LIM-Fuse adds automatic lexical hate speech detection with stronger LLM definitions: arXiv NLP**
A Lexicon Identification Module extracts target terms directly from raw text, replacing manual anchors. Stronger LLM-generated context-aware definitions provide a stable signal, especially with automatically predicted anchors. Stacking fusion reaches 78.83 OoV macro-F1 and term-disjoint evaluation is recommended as the cleaner benchmark. Source: [arxiv.org](https://arxiv.org/abs/2612.02832)

**VALIGN predicts multilingual LLM value responses from corpus stance: arXiv NLP**
The framework estimates question-conditioned corpus stance through full-corpus lexical counting, reservoir sampling and multilingual pooling. Measured stance raises cross-fitted R² from 0.389 to 0.619 beyond question text alone and adds ΔR²=0.079 beyond a consensus prior from three LLMs. A controlled Pythia-410M intervention produced a 2.378 log-odds matched difference-in-differences. Source: [arxiv.org](https://arxiv.org/abs/2612.03227)
---
### Practical & Community
**Joint statement urges immediate post-quantum cryptography migration: [@OpenAI](https://x.com/OpenAI)**
Amazon, Anthropic, Apple, Cloudflare, Google, Microsoft, OpenAI and Oracle jointly support NIST PQC standards and call for accelerated migration across the internet. The companies state they are already working to help organizations and governments implement the change. Source: [x.com](https://x.com/OpenAI/status/2128337212819357795)

**Anthropic study finds intentional AI use correlates with higher wellbeing: [@AnthropicAI](https://x.com/AnthropicAI)**
A paid observational study of roughly 2,000 Claude users followed by a six-month follow-up of 600 participants showed that how people used AI mattered more than how much they used it. Intentional use tracked with higher wellbeing scores while a small dip in perceived capability was steepest among 18- to 24-year-olds. Source: [x.com](https://x.com/AnthropicAI/status/2128191064435802542)

**OpenAI Economic Research tracks demand for frontier reasoning models: OpenAI Blog**
Business usage of frontier reasoning models continues to grow, with variation across roles and capability requirements. The report examines how different teams adopt these models in practice. Source: [openai.com](https://openai.com/index/the-demand-for-frontier-intelligence)
---
### Also Today
**Dissociating word retrieval from semantic control in lesioned language models: arXiv NLP**
Lesioning seven experts and one attention head in Qwen3-30B-A3B-Instruct-2507 reproduced the frequency effect of semantic dementia while leaving comprehension intact; removing four attention heads reproduced the semantic control deficit of semantic aphasia. Source: [arxiv.org](https://arxiv.org/abs/2612.02466)

**Coh-Metrix for German tracks AI-generated text in Bundestag speeches: arXiv NLP**
The German adaptation shows the share of speeches classified as AI-like rising from at most 3.3% through 2024 to 12% in 2025 and 2026, with the decline in linguistic complexity appearing mainly in shorter sentences. Source: [arxiv.org](https://arxiv.org/abs/2612.02824)

**What Gets Lost in the Mix tests refusal direction robustness under multilingual blending: arXiv NLP**
Blending reduces harmful-harmless separation along the English refusal direction while instructing models to respond in the blend roughly doubles harmful compliance on Qwen2.5-7B. Source: [arxiv.org](https://arxiv.org/abs/2612.02865)

**A Brief Write induces sustained reasoning via Jacobian steering: arXiv NLP**
A 9-33 step intervention on Qwen3 models raises accuracy from 60.9% to 80.8% on Qwen3-14B and from 58.5% to 70.1% on Qwen3-8B on OlympiadBench, with 93-96% of outputs still containing self-check markers after 512 tokens. Source: [arxiv.org](https://arxiv.org/abs/2612.02867)
---
### Under the Hood: Cross-Family Latent Message Passing
PreLat builds messages directly from a sender model's single question-conditioned prefill pass instead of decoded text. A Perceiver-style encoder compresses the prefill states into latent slots; a receiver-specific linear reader then maps those slots into the input embeddings of a frozen model from another family. Training distills the receiver's answers under the sender's best written candidate so text guides learning but is never decoded at inference time. In multi-hop QA where only the sender sees the evidence, swapping messages with unrelated examples drops F1 by 35-64 points, confirming the gains depend on actual content rather than generic signals. New sender-receiver pairs that never trained together recover 0.72-0.88 of the text baseline after training only their own interface, showing the approach scales without per-pair retraining. The method runs at 8.2-9.0x lower median single-request latency than 128-token text while preserving the two models' independence. Teams facing model-family lock-in or high text latency should test PreLat when one model holds private evidence and another must act on it; the main gotcha is that the receiver must still be frozen during interface training. Source: [arxiv.org](https://arxiv.org/abs/2612.02983)
---
### Things to Try This Week
- Run a local retrieval test with DR-Anything on your own document collection to see the 233-fold reduction in search wait time before committing to live APIs.
- Add the Datasette Charts library to an existing Datasette instance and compare its automatic suggestions against your current manual charting workflow on a mixed-type dataset.
- Prototype a cross-family setup with PreLat between a Llama sender and Gemma receiver on a multi-hop QA task to measure the latency and accuracy trade-off against text passing.
- Review the joint post-quantum cryptography guidance against your current TLS configuration and prioritize migration planning for any services handling long-lived keys.
- Test DualBO on a small prompt-optimization loop using the released code to see whether the staged strategy generation reduces candidate similarity in your domain.
---
### On the Horizon
- OpenAI and partners continue rolling out post-quantum cryptography support following the joint statement.
- More details expected on how the expanded Salesforce plugin will surface in ChatGPT and dots agents.
- Additional AWS AI Factory regions likely as demand for on-premise OpenAI model hosting grows.
- Further papers on latent interfaces and looped attention expected as teams explore efficiency gains at fixed parameter counts.
