# Han Yuefu / Ancient Poetry-to-Music-Video — Project Context

> **2026-12-11 update:** Product positioning is now **evidence-based layered reconstruction** — see `docs/PRD.md`, which supersedes this file's "historically informed creative generation" default and its prompt-only Phase 1 approach. The rest of this file remains background.

**Status:** Planning; no experiments completed yet.  
**Purpose:** Persistent context for a coding/research agent. Read this before planning implementation.  
**Last updated:** 2026-12-06.

## 1. Product vision and boundaries

Build an AI-powered product that transforms ancient Chinese poetry and Yuefu lyrics into music and eventually a music video:

`Poem → historically informed music specification → generated music → visual storyboard / video → final music video`

The long-term default positioning is **historically informed creative generation**, not a promise to recover authentic lost ancient melodies. The first content domain is **Han Yuefu**; later expansion to other classical Chinese poetry is possible. Treat historical reconstruction as an **experimental method / optional mode**, not an assumed product-wide requirement.

This is a **learning-by-building and product engineering project**, not a commitment to novel ML research. Prefer existing open-source/pretrained tools, small reproducible experiments, and evidence-based decisions. The agent should explain architecture and key technical concepts while implementing them.

**Important: No technical route has been chosen conclusively.** Do not commit prematurely to MusicGen, Stable Audio, symbolic generation, RAG, fine-tuning, or a specific video stack without a baseline and discussion with the user.

## 2. Two historical approaches (do not prematurely choose one)

### Historical reconstruction / evidence-constrained exploration

Use archaeological instruments, textual sources, historical musicology, and documented performance practices to constrain candidate interpretations. This is **not** a claim to recover an original melody when no reliable score survives. Clearly separate attested facts, scholarly hypotheses, and creative choices. Unknown features remain unknown; generate multiple plausible candidates when useful.

### Historically informed generation

Use available period-specific historical context to guide a creatively generated composition, with more freedom to optimize musical quality, emotional fit, and scalability. This is the preferred *tentative product positioning*, subject to the MVP experiment.

These are not mutually exclusive engineering architectures. Distinguish three axes:
1. **Content scope** (one Han Yuefu poem, multiple Han Yuefu poems, later other periods).
2. **Historical fidelity / evidence standard** (creative, informed, strictly evidence-constrained).
3. **Generation method** (prompting, structured conditions, symbolic generation, retrieval, fine-tuning).

Never equate a narrower corpus with automatic historical authenticity.

## 3. Roadmap and decision gates

### Phase 1 — Zero-training 《江南》 music MVP (CURRENT)

Start only with the Han Yuefu poem **《江南》** (江南可采莲，莲叶何田田，鱼戏莲叶间，鱼戏莲叶东，鱼戏莲叶西，鱼戏莲叶南，鱼戏莲叶北).

Goal: produce **at least one playable audio file** through a reproducible Python-based pipeline using a pretrained model, with **no model training or fine-tuning**. Prefer the simplest viable baseline. Investigate Chinese lyric singing, but do not make accurate vocal synthesis a blocker: an instrumental output is an acceptable first milestone, with vocal synthesis as a later extension.

Run a small, controlled comparison using the same base model when feasible:

- **A. Pure generative baseline:** poem/theme + minimal style prompt; no detailed historical constraints.
- **B. Historically informed generation:** manually curated music specification informed by historical sources (e.g. hypothesized call-and-response, period-plausible instrumentation, repetitive melodic motifs). Label uncertainty.
- **C. Evidence-constrained historical exploration:** apply only explicit, source-traceable constraints; do not invent certainty about missing melodies. Produce multiple candidates if needed.

Keep duration, model version, and sampling conditions comparable across A/B/C. Avoid changing both the model and the historical treatment at once. Evaluate **musical quality, emotional/lyrical fit, control/constraint satisfaction, evidence traceability, runtime/cost, and implementation complexity**. A higher historical-evidence score does not prove authentic reconstruction.

**MVP deliverables:** WAV output(s), generation scripts, environment/setup instructions, prompts, model identifiers/versions, seeds, settings, historical-assumption notes, experiment comparison, and an explicit recommendation for the next iteration.

**Decision gate:** Review the outputs and trade-offs with the user before selecting the longer-term historical generation strategy or investing in additional architecture.

### Phase 2 — Generalize to a second, contrasting Han Yuefu poem

Add at least one poem with a markedly different emotional character (e.g. **《上邪》** as a candidate, subject to corpus/genre verification). The immediate test is **two poems**, not the entire Han Yuefu corpus.

Requirements:
- Reusable poem input/configuration, not 《江南》-specific hardcoding.
- Configurable mood, structure, vocal arrangement, instruments, and historical constraints.
- Demonstrably contrasting musical outputs and basic cross-poem evaluation.
- Only then consider scaling the corpus more broadly.

**Decision gate:** Does the pipeline generalize beyond the first poem? Which controls work reliably, and which fail?

### Phase 3 — Optional dataset adaptation / fine-tuning

Only after the multi-poem baseline exposes a specific capability gap. Research licenses and suitability of traditional Chinese music datasets, such as CTMusic, symbolic Chinese folk-song corpora, guqin scores, and instrument recordings. Their contents are **not direct ground truth for lost Han melodies**.

Compare, if justified:
1. Pretrained + prompt only.
2. Pretrained + structured historical/music constraints.
3. Fine-tuned or LoRA-adapted model + comparable conditioning.

Fine-tuning is **not mandatory**. It should improve a measurable capability, not simply memorize a single poem. Do not fine-tune on one invented 《江南》 performance and claim generalization. Keep training, validation, and held-out evaluation separate. The **training examples are music data**, whereas the **evaluation prompts may be Han Yuefu texts**. Evaluate across multiple poems if claiming transfer or generalization.

**Decision gate:** Is there a measurable gain over cheaper prompting, conditioning, or symbolic-control alternatives?

### Phase 4 — Music-video MVP (FUTURE, NOT CURRENT SCOPE)

Once music generation is satisfactory, create a simple ancient-style video to accompany the audio. Prefer existing open-source image/video generation, scene planning, and audio-video editing tools. No novel video research required.

Possible flow: `Poem + generated audio + timing metadata → storyboard → visuals / clips → synchronization / editing → MP4`.

Focus on scene relevance, visual consistency, musical timing, and cost. No video implementation during Phase 1. Fine-tuning is **not** a prerequisite for entering video development.

### Phase 5 — Integrated product (LONG-TERM)

Potential user flow: input a poem, select style and historical interpretation level, generate music, generate visuals, export music video. UI, accounts, deployment infrastructure, and product operations are explicitly deferred.

## 4. Tentative architecture: separate history from sound generation

A scalable candidate architecture is:

`Poetry input → historical knowledge / curated profiles → structured music specification → pretrained music generator → audio output + metadata`

Later append `→ storyboard → image/video generation → audio-video composition`.

**Do not implement a full RAG system in the first MVP.** Start with a small manually curated, source-referenced 《江南》 specification. Consider RAG or a structured knowledge base only when scaling makes manual curation a bottleneck.

Historical texts should generally be retrieved, curated, and translated into generation constraints rather than indiscriminately fine-tuned into an audio model. A retrieval layer cannot manufacture missing historical evidence or force a generative audio model to obey constraints.

A `music_spec` may include poem ID, source/period, mood, section plan, vocal style, instrumentation, rhythmic/melodic hypotheses, constraints, evidence references, uncertainty levels, and model prompt. Treat attributes like 'pentatonic' or 'call-and-response' as **hypotheses unless documented for the specific work**.

## 5. Technical options to learn and compare

- **Audio fundamentals:** waveform, sampling rate, STFT, mel spectrogram, PCM/WAV.
- **Neural compression:** audio autoencoders, neural codecs, RVQ, discrete audio tokens, continuous audio latents.
- **Autoregressive audio:** MusicGen / AudioCraft-style codec-token Transformers and sampling.
- **Diffusion audio:** Stable Audio-style latent diffusion / diffusion Transformer; distinguish network architecture from generative objective.
- **Symbolic music:** MIDI/MusicXML, note-event Transformers, explicit melody/rhythm constraints, instrument rendering.
- **Vocals:** Chinese lyric alignment and singing synthesis, possibly a separate subsystem.
- **Fine-tuning:** LoRA / parameter-efficient adaptation, licensing, evaluation, overfitting and generalization.

Prefer Python and PyTorch for music experiments. Model selection should consider available compute, reproducibility, openness, licensing, Chinese vocal capabilities, controllability, and output quality. Explain tensor shapes, model components, and inference steps at the point they become relevant. Do not let theoretical study block a first working generation.

## 6. Engineering and evidence practices

- Keep modules small and replaceable; do not over-engineer for a future video product.
- Save each run's poem ID, model/version, prompt, seed, generation settings, audio path, elapsed time, and historical assumptions in machine-readable metadata (JSON is sufficient).
- Preserve citations or bibliographic references for historical constraints and mark **attested / inferred / speculative** claims.
- Distinguish *historical plausibility* from *historical authenticity* and from *musical pleasantness*.
- Check model licenses, dataset rights, audio recording rights, and commercial-use constraints before making product claims.
- Prefer small testable milestones; discuss major technical choices with the user rather than making irreversible architectural decisions.
- Do not claim that a generated melody is the original Han dynasty melody.

## 7. Immediate agent instructions

1. Read this context document and treat it as the current project direction, not a fixed technical design.
2. Focus **only on Phase 1**.
3. Briefly compare viable open-source pretrained models and select the simplest practical **no-training** baseline, explaining trade-offs and local/cloud compute needs.
4. Propose a minimal repository structure and a sequence of executable milestones.
5. Generate and save the first 《江南》 audio baseline; document the actual output and limitations.
6. Prepare the A/B/C comparison using a manually curated historical specification with evidence labels.
7. Present experimental results to the user **before** committing to symbolic generation, RAG, fine-tuning, or video implementation.

**Out of scope now:** training a model, building a dataset at scale, implementing RAG, building video generation, frontend, accounts, deployment, and full-corpus ingestion.

## 8. Open questions for experiments, not upfront assumptions

- Can a pretrained model generate a convincing 《江南》 interpretation with Chinese lyrics, or should vocals be a separate component?
- How much historical constraint can be expressed through prompts versus symbolic controls?
- Which historical attributes are truly supported by evidence for 《江南》?
- Does historically informed prompting outperform generic prompting in perceptual quality or constraint satisfaction?
- Does stricter evidence-constrained generation meaningfully change the output, and is that change useful?
- What minimum structured input is needed to support a second, contrasting poem?
- Is model adaptation needed at all, or can prompting/conditioning and external synthesis meet product requirements?

**Guiding principle:** Experiment first, then choose architecture. Keep the long-term product vision visible while maintaining a narrow, measurable current scope.
