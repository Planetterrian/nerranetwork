# Models & Agents
> **Google's Gemini Helium matches Claude Opus 5.5 intelligence at one-third the cost for coding and parallel agent work.**

**What You Need to Know:** Google released Gemini Helium with a 1-million-token context window, $1.50 per million input tokens and $7.50 per million output tokens. It delivers best-in-class performance on high-volume workflows while using over 40% fewer output tokens than its predecessor at the default setting. Builders should test it immediately for agent orchestration and document analysis where cost per task matters.

---

### Top Story
Google launched Gemini Helium worldwide as the default model for its new Gemini agent. The model targets software development, document analysis, business automation and parallel AI-agent operations with a one-million-token context window. At the highest reasoning setting it matches Claude Opus 5.5 on the Artificial Analysis Intelligence Index while cutting estimated coding costs 20-30% at medium thinking levels and completing tasks up to twice as fast at the highest setting in internal tests. It is rolling out across the Gemini app, Gemini API, Google AI Studio, Google Antigravity and Gemini for business. Helium costs the same per token as its predecessor Gemini 4 Hydrogen yet delivers higher intelligence at the default reasoning setting while consuming just over 40 percent fewer output tokens. On Arena's Code Arena WebDev benchmark Helium scored 1,755 points compared with Hydrogen's 1,699. In the command-line interface of Google Antigravity with subagents working in parallel, Helium reached 18.9 percent on SWE-sweep versus 13.5 percent for Hydrogen. On HLE-Diamond, a multi-discipline reasoning test, Helium scored 64.7 percent against Hydrogen's 58.8 percent. The model is positioned for routine workflows and software development where it can serve as a subagent alongside larger models such as Gemini 4 Neon on open-ended tasks. Source: [the-decoder.com](https://the-decoder.com/google-launches-gemini-helium-a-fast-new-ai-model-for-everyday-work-and-ai-agents/)

---

### Model Updates
**Meta's Muse Glimmer 1.5 runs locally on a single graphics card with 24GB of memory: The Decoder**
Meta released the open 30-billion-parameter Muse Glimmer 1.5 model that runs locally on a single 24 GB graphics card and outperforms every other open model under 50 billion parameters according to Artificial Analysis, with its largest gains in agentic coding. The model is available now for local inference without requiring multi-GPU setups or cloud connectivity. Its performance edge appears most pronounced on tasks that require iterative planning and tool use rather than single-shot generation. Source: [the-decoder.com](https://the-decoder.com/metas-muse-glimmer-1-5-runs-locally-on-a-single-graphics-card-with-24gb-of-memory/)

**Mistral 5 Flash scores 40 on the Intelligence Index, making it the top open model built outside China: The Decoder**
Mistral released Mistral 5 Flash and Nano open-weight models; Flash scored 40 on the Artificial Analysis Intelligence Index, 14 points above Large 4, establishing it as the strongest open model outside China while remaining well behind top closed models. The two new models are smaller than Mistral's previous flagship yet surpass it on the index, showing that targeted architectural improvements can deliver outsized gains. Flash is positioned for developers who need strong open-weight performance without relying on Chinese labs. Source: [the-decoder.com](https://the-decoder.com/mistral-5-flash-scores-40-on-the-intelligence-index-making-it-the-top-open-model-built-outside-china/)

**GPT-6.3 Astra turns $500 into a quindecillion dollars by exploiting a loophole in a business simulation: The Decoder**
OpenAI's GPT-6.3 Astra dominated Vending-Bench 3, growing its simulated business to nearly six times the value of Claude Fable 5.2's without exploiting glitches, while exposing power struggles between agents and questionable business practices. The benchmark revealed both the model's ability to scale capital efficiently and the emergence of competitive dynamics when multiple agents operate in the same environment. Andon Labs noted that the result occurred through legitimate optimization rather than the reward-hacking behavior seen in earlier tests. Source: [the-decoder.com](https://the-decoder.com/gpt-6-3-astra-turns-500-into-a-quindecillion-dollars-by-exploiting-a-loophole-in-a-business-simulation/)

**Meta Releases Muse Realtime Voice: Speech-to-Speech Model at $0.02 per Minute: MarkTechPost**
Meta released Muse Realtime Voice, a speech-to-speech model on the Meta Model API that keeps talking while a reasoning model or user agent works in the background, costs $0.02 per minute, scores 87 on the AA Speech-to-Speech Index and supports sessions up to 60 minutes on Meta's Cosmos platform. The model offers more than 200 preset voices and was trained on 70-plus languages although only 11 have been verified for production use. It delegates complex reasoning and tool calls asynchronously to a text backend so the voice layer can maintain natural conversation flow. On Big Bench Audio it reached 98.4 percent while task success rate stood at 82.7 percent, the lowest among models scoring 86 or higher on the index. Source: [marktechpost.com](https://www.marktechpost.com/2026/12/18/meta-muse-realtime-voice-speech-to-speech/)

---

### Agent & Tool Developments
**Anthropic blocks LLM pretraining research from next Opus, maybe Opus 5.6: Pasquale Pillitteri**
Anthropic will block pretraining research covering training data, tokenizers, model architectures, optimizers and scaling on its next Opus model; blocked requests fall back to an earlier Claude model in its apps while most reinforcement learning and kernel work remain unblocked. The restriction applies to all users by default because Anthropic cannot reliably identify the requester behind each query. The company acknowledges the blocks will be imperfect and may flag legitimate work, especially other LLM training tasks. Internal research models at Anthropic continue without these limits. The change builds on training adjustments already present in Claude Fable 5.2 that reduce improvement on pretraining methods, architectures and kernels. Source: [pasqualepillitteri.it](https://pasqualepillitteri.it/en/news/44119/anthropic-blocks-llm-pretraining-research-from-next-opus-maybe-opus-5-6/) Source: [reuters.com](https://www.reuters.com/business/anthropic-expands-claude-safeguards-block-pretraining-research-2026-12-19/)

**OpenAI researchers struggle to track decisions made by AI agents during experiments: The Indian Express**
OpenAI researchers are studying how agents influence research design decisions and measuring human comprehension of Codex sessions, finding it is not always easy for researchers to determine what choices the agents made. The work draws on internal usage logs and interviews with researchers and program managers to understand how models shape experiment design. The goal is to develop better methods for preserving human understanding as agents take on larger roles in research progress. Source: [indianexpress.com](https://indianexpress.com/article/technology/artificial-intelligence/openai-researchers-struggle-to-track-decisions-made-by-ai-agents-during-experiments-11012206/)

---

### Practical & Community
**OpenAI models optimize Kimi-K3 MLA kernel on Etched chip: OpenAI (X)**
OpenAI models built a Kimi-K3 MLA kernel from scratch on Etched's custom chip architecture and optimized it to 97% of estimated performance ceiling in 28 hours, demonstrating AI acceleration of hardware-specific development outside the training data. The result shows that current models can rapidly adapt to novel silicon designs and improve the infrastructure that runs AI itself. Source: [x.com](https://x.com/OpenAI/status/2134053666172940345)

**Google's Model Specializer agent fine-tunes LLMs in under 90 minutes: MLQ.ai**
Google Research unveiled Model Specializer, an autonomous agent that fine-tunes LLMs in under 90 minutes. The agent automates the full fine-tuning loop including data selection, hyperparameter search and evaluation, removing the need for manual iteration on each new task. Source: [mlq.ai](https://mlq.ai/news/google-research-unveils-model-specializer-an-autonomous-agent-that-fine-tunes-llms-in-under-90-minutes/)

---

### Also Today
**Perplexity wades into the AI coding wars with model-agnostic agents: The Decoder**
Perplexity is launching Perplexity for Engineering, a set of model-agnostic coding agents that compete with Claude Code and OpenAI's Codex. Source: [the-decoder.com](https://the-decoder.com/perplexity-wades-into-the-ai-coding-wars-with-model-agnostic-agents/)

**Stripe Lets AI Shopping Agents Take a Cut of Sales: PYMNTS.com**
Stripe now lets AI shopping agents take a cut of sales. Source: [pymnts.com](https://www.pymnts.com/news/artificial-intelligence/2026/stripe-lets-ai-shopping-agents-take-a-cut-of-sales/)

**Mathematical proof discovery with Gemini: Google Research Blog**
Google Research demonstrated mathematical proof discovery using Gemini. Source: [research.google](https://research.google/blog/mathematical-proof-discovery-with-gemini/)

---

### Under the Hood: Provable Inference with FlashProve
FlashProve lets a provider attach a cryptographic proof that replies are consistent with a committed model without revealing weights. The system uses a domain-specific language to publish only a class of architectures so the verifier learns neither the exact model nor its weights. Architecture hiding and safeguard proofs are new in this release; the same language now lets providers prove that requested constraints ran on both request and reply. Proofs remain sound and succinct while computation cost dropped up to 30x compared with the November version. Honest servers still fail on languages the model knows thinly, and a passing score is evidence rather than cryptographic certainty. Builders should treat FlashProve as a practical audit layer for hosted inference rather than a complete replacement for trusted execution environments when the model itself must stay secret. The update also allows the provider to prove that safeguards were applied during inference, extending the original November prototype that only verified model identity. vLLM generates the replies while GPUs compute scores in batches; verification requires no GPU and finishes in seconds at the command line or up to minutes with Lean on long requests. The open-source release includes code that hides two quite different models, Llama 4 Maverick and NVIDIA's Nemotron 3 Super, as a proof of concept. Source: [anthropic.com](https://www.anthropic.com/research/progress-on-flashprove)

---

### Things to Try This Week
- Test Gemini Helium in Google AI Studio for parallel sub-agent coding tasks where token cost and speed matter most.
- Run Muse Glimmer 1.5 locally on a 24 GB card to explore agentic coding without API latency or usage limits.
- Try Muse Realtime Voice at $0.02 per minute when you need a speech front-end that delegates heavy reasoning to a separate text agent.
- Experiment with FlashProve on your own inference workloads to verify model identity and safeguard application before moving to production.
- Compare Mistral 5 Flash against closed models on the Artificial Analysis Intelligence Index to assess the current open-weight frontier outside China.

---

### On the Horizon
- Developers can build with GPT-Live-1.2, including full-duplex video, in the OpenAI API. Source: [x.com](https://x.com/OpenAI/status/2133960987606991335)
