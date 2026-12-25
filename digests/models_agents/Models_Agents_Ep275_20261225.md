# Models & Agents
> **HandyMem stores raw conversation turns on phones and Raspberry Pi with rule-based date resolution and a 1.7B reader at just a few joules per session.**

**What You Need to Know:** HandyMem delivers on-device conversational memory without LLM writes on every turn, running end-to-end on Android, iOS, and Raspberry Pi 5 while outperforming most published local baselines on LoCoMo. PeerEval introduces a peer-weighted LLM leaderboard that removes self-preference bias and matches human votes from LMArena more closely than single-judge setups. Builders should test both for privacy-sensitive agents and reproducible evaluation pipelines this week.
---
### Top Story
Alibaba researchers built Omni-CoWork to test whether agents can watch meeting videos and apply the discussed file changes themselves. Even the strongest models failed almost every task while humans succeeded on most. The gap shows current agents remain unreliable for routine office work that requires tracking spoken intent into concrete edits. The study highlights that agents still struggle to connect meeting discussion points with actual file modifications across common productivity tools. Source: [the-decoder.com](https://the-decoder.com/ai-agents-still-struggle-to-turn-meeting-videos-into-finished-file-edits-study-shows/)
---
### Model Updates
**New text models aim to fool AI detectors into thinking a human wrote the text: The Decoder**
Slashy Labs and EcoGPT released three models that rewrite AI text to sound human or detect the rewrites. Two models focus on humanization while the third attempts detection. Reported success rates have not been independently verified. The new systems intensify the ongoing arms race between text generators and detectors without external confirmation of their claimed performance levels. Source: [the-decoder.com](https://the-decoder.com/new-text-models-aim-to-fool-ai-detectors-into-thinking-a-human-wrote-the-text/)

**PeerEval: An Open Toolkit and Leaderboard for Ranking LLMs by Peer Review: arXiv NLP**
PeerEval ranks models through anonymous pairwise judgments aggregated with PRD Peer Rank that weights each judge by how its own answers are rated by peers. In a study with seven models and 40,156 judgments every judge favored its own answers by up to 36 points. Peer weighting removed position bias and agreed with LMArena human votes more often than single judges. The toolkit ships as a pip-installable package with command-line tools for generating answers, judging pairs in both display orders, and producing bootstrap confidence intervals plus Elo-scale ratings. It also diagnoses judge self-preference and position bias directly from the collected verdicts. Source: [arxiv.org](https://arxiv.org/abs/2612.39779)

**Domain Robust, Fast, And Compact Neural Language Models: arXiv NLP**
Researchers combined knowledge distillation from domain-expert teachers with noise-contrastive estimation loss to train a single compact student model. The resulting model matches teacher perplexities on their expert domains while remaining self-normalized for 30 percent faster first-pass decoding than full softmax baselines. On a large multi-domain English speech recognition dataset it improved word error rate by more than 8 percent relative to a 4-gram count model trained on over 10 billion words. Source: [arxiv.org](https://arxiv.org/abs/2612.39947)
---
### Agent & Tool Developments
**Google DeepMind researchers find AI agents can vote out cheaters without punishing honest ones: Crypto Briefing**
DeepMind tested agents that vote to remove cheaters in multi-agent settings. The mechanism removed dishonest participants while preserving rewards for honest ones. Results suggest voting can enforce cooperation without broad punishment. The approach avoids collateral damage to cooperative agents that traditional penalty systems often produce. Source: [cryptobriefing.com](https://cryptobriefing.com/deepmind-ai-agents-vote-out-cheaters/)

**Even top AI agents still miss nearly a third of everyday tasks, new Google Deepmind benchmark finds: The Decoder**
MultiVerse tests 12 models on replicas of Gmail, Slack, and 33 other services. GPT-6 Astra reached roughly 70 percent success. Failures mostly came from agents not asking users for missing information. The benchmark reveals that even leading agents leave nearly 30 percent of routine tasks incomplete when they lack explicit clarification steps. Source: [the-decoder.com](https://the-decoder.com/even-top-ai-agents-still-miss-nearly-a-third-of-everyday-tasks-new-google-deepmind-benchmark-finds/)

**ALET: Evaluating When and How to Call Tools in Turkish Conversations: arXiv NLP**
ALET evaluates tool-calling decisions across 100 human-authored Turkish conversations spanning 11 domains. Gemma-4-26B-A4B-it led the 17-entry Turkish Function Calling Leaderboard at 90.94 percent on the primary Decision score. Removing post-result stops and easy decisions widened median pairwise gaps without increasing statistically significant detections after correction. The benchmark underscores the value of reporting paired uncertainty and repeat-run variability alongside aggregate scores. Source: [arxiv.org](https://arxiv.org/abs/2612.39880)
---
### Practical & Community
**HandyMem: A Live Conversational Memory System for Edge Devices: arXiv NLP**
HandyMem stores raw turns, resolves dates with rules, reranks with a cross-encoder, and answers with one 1.7B reader call. It runs fully on Android, iPhone, and Raspberry Pi 5 while using far less energy than LLM-written memory. A new turn becomes searchable moments after arrival even while the phone handles other requests. On LoCoMo and a held-out benchmark it outperformed at least nine of eleven local configurations of published systems. Storing a full session costs only a few joules compared with three published LLM writers on the same hardware. Source: [arxiv.org](https://arxiv.org/abs/2612.39825)

**GraphRAG Without a Graph Database: Dual-Index Triplet Retrieval on a Standard Search Engine: arXiv NLP**
Triplets extracted by LLMs are stored as a second index in an existing text search engine. On a 26K-document Korean support corpus the dual index raised recall@10 by 9.1 points over text-only. Answer accuracy rose 4.6 points on average across four GPT-5.1 runs at 0.3-0.9 percent added latency. The same dual-index approach also led end-to-end on MultiHop-RAG against HippoRAG2 with two different answer LLMs while showing no gain on HotpotQA where retrieval was already near saturation. Source: [arxiv.org](https://arxiv.org/abs/2612.40121)

**What Matters Under a Token Budget? An Empirical Study of Conversational Memory Retrieval: arXiv NLP**
Cross-encoder reranking of a hybrid top-50 candidate pool improved answer accuracy by 22.6 percentage points on LongMemEval and 11.0 points on LoCoMo at a 512-token budget. Expanding the pool to top-100 at 2048 tokens lifted accuracy from 60.0 percent to 66.0 percent and budget utilization from 76.7 percent to 99.8 percent. Zero-shot reranking improved annotated-evidence coverage across all tested dataset-budget conditions while fine-tuned reranking showed no consistent accuracy advantage over zero-shot. Source: [arxiv.org](https://arxiv.org/abs/2612.40094)
---
### Also Today
**An A.I. Agent Did My Holiday Shopping. It (Mostly) Saved Christmas.: The New York Times**
A reporter tested an AI agent on holiday shopping and found it handled most tasks but still required human oversight for edge cases. Source: [nytimes.com](https://www.nytimes.com/2026/12/25/business/ai-agent-christmas-shopping.html)

**Simon Willison in post-credit scene of AI pelican video: Simon Willison (AI builder) (X)**
Simon Willison noted he appeared in a post-credit scene of an AI-generated pelican video. Source: [x.com](https://x.com/simonw/status/2136402992245182583)
---
### Under the Hood: Local LLMs on Consumer Hardware Tradeoffs
A study deployed a private OpenAI-compatible MLX server on an Apple M4 Pro with 48 GB of unified memory and evaluated three local configurations against seven hosted ones across 57 tasks spanning mathematics, knowledge, instruction following, code, tool calling, refusals, and retrieval from contexts up to 32k tokens. The mixture-of-experts model delivered six times the speed of its dense counterpart at matched accuracy while the best local setup returned the first token in 0.19-0.35 seconds compared with 0.86-2.30 seconds for hosted models. Hosted systems still generated text 1.6-6.1 times faster once started and completed 32k-token document questions in 2.0-3.7 seconds versus 70-89 seconds locally. The results indicate that a single consumer machine can serve as a zero-marginal-cost private assistant for short-context work, yet long-context retrieval remains the primary practical constraint. Builders choosing between local and hosted setups should therefore prioritize first-token latency and privacy needs over raw generation throughput when context lengths stay modest. Source: [arxiv.org](https://arxiv.org/abs/2612.39960)
---
### Things to Try This Week
- Test HandyMem on an Android phone or Raspberry Pi 5 if you need private conversational memory without repeated LLM writes.
- Run PeerEval on your own model set to generate bias-reduced leaderboards that better match human preferences.
- Compare local MLX setups against hosted models on short-context tasks where first-token latency matters more than generation speed.
- Evaluate the dual-index triplet approach on your own retrieval corpus to measure recall gains without adding a separate graph database.
- Check the domain-robust distilled language model results if you maintain multi-domain speech or text systems that must stay compact and fast.
---
### On the Horizon
No specific upcoming releases or dates were named in today's sources.
