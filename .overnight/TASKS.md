# Overnight Tasks Queue
# 规则：
# - 只会执行 `[ ]` 标记的任务；改完或想跳过的改成 `[x]` 或 `[~]`
# - 每个任务可以写 0 或多行 `Gate: <command>` 作为硬门禁（不写则用 models.json 里的 defaults.gate_commands）
# - 每个任务必须写一行 `Estimate: 45m`（或 2h / 1h30m）；预估总和须 ≥ 4h 才能启动，运行最长 8h，放不下的任务留到下次
# - 文件顺序 = 优先级；可选 `Depends: <task-id>`（只能一个，且必须写在本任务之前），依赖没成功则本任务跳过

## [~] example-task: 示例任务（改为 [ ] 即可运行）
在这里写清你的需求、期望结果和边界条件。
Gate: pytest -q

## [x] phase1-jiangnan-music-mvp: Phase 1《江南》零训练音乐生成管线与 A/B/C 受控对照实验
按照 CONTEXT.md（Phase 1）与 CLAUDE.md 要求，构建《江南》零训练可复现音乐生成 MVP 并跑完 A/B/C 受控对照实验：
1. 环境与卫生：使用 `uv` 初始化 `pyproject.toml`（最小依赖：`torch`、`transformers`、`scipy`、`pytest`；通过 `transformers` 直接加载模型，避免 `audiocraft` 依赖冲突）。更新 `.gitignore` 忽略 `.venv/`、`outputs/`、`__pycache__/`、`.pytest_cache/`（生成的音频保存在本地 `outputs/`，不提交 git）。
2. 核心模块（保持极简、可替换、无过度设计）：
   - `src/schema.py`：定义并校验 `music_spec` 结构（含 `poem_id`、`group`、`source_period`、`mood`、`section_plan`、`vocal_style`、`instrumentation`、`hypotheses`、`constraints`、`evidence` 列表——每条必须标注 `attested` / `inferred` / `speculative` 及出处——以及 `prompt`）。
   - `src/prompt_builder.py`：将 `music_spec` 确定性地编译为模型 prompt，保证历史假设到提示词可追溯。
   - `src/generate.py`：基于 `facebook/musicgen-small`（通过 HuggingFace `transformers`），支持固定时长（默认 20s）与固定随机种子；显式处理 Apple Silicon MPS / CPU 选择与失败报错（不静默吞错）；输出 `audio.wav` 与完整 `metadata.json`（含诗ID、组别、模型ID/版本、prompt、seed、时长、采样参数、设备、耗时、音频路径、历史假设快照）。
   - `src/run_experiment.py`：批量运行 A/B/C 对照实验（同一 `facebook/musicgen-small`、20s 时长、统一采样参数、2 个固定 seeds：`42` 和 `123`，共 6 条 WAV），保存到 `outputs/phase1_abc/<group>_seed<seed>/` 并输出 `outputs/phase1_abc/summary.json`；同时提供 `--verify-only --out outputs/phase1_abc` 校验全部 6 条 WAV 非空可读、时长接近 20s（15–25s）、且 6 份 `metadata.json` 与 `summary.json` 字段完整。
3. 历史规格与文档：
   - 编写 `docs/jiangnan_historical_notes.md`，梳理《江南》相关文献出处与音乐学背景，严格区分 `attested` / `inferred` / `speculative`，绝不声称复原汉代原曲。
   - 编写三组配置：`specs/jiangnan/baseline_a.json`（A 纯生成基线，最少风格提示）、`specs/jiangnan/informed_b.json`（B 历史启发生成，标注不确定性）、`specs/jiangnan/evidence_c.json`（C 证据约束探索，仅使用可追溯文献约束，不编造失传旋律）。
4. 测试、实验运行与报告：
   - 编写 `tests/test_pipeline.py`（离线单测：schema 校验、证据等级校验、三组 spec 加载与 prompt 编译确定性、verify 逻辑，不依赖联网下载权重）。
   - 实际运行 `uv run python -m src.run_experiment --out outputs/phase1_abc` 生成 6 条本地 WAV。
   - 编写 `docs/phase1_experiment_report.md`：汇总客观运行指标（耗时、设备、参数、A/B/C 约束差异）、6 维度人工听测打分表（音乐质量、情感/歌词契合度、约束满足度、证据可追溯性、耗时/成本、复杂度）、已知限制（如 `musicgen-small` CC-BY-NC-4.0 协议及纯器乐限制）以及 Phase 2 路线建议。
   - 更新 `README.md` 补充 `uv` 环境搭建与完整复现命令。
边界条件：不做模型训练/微调、不做 RAG、不做视频/前端、不调用任何付费 API。
Gate: uv run pytest -q
Gate: uv run python -m src.run_experiment --verify-only --out outputs/phase1_abc
Gate: test -s docs/jiangnan_historical_notes.md && test -s docs/phase1_experiment_report.md && test -s README.md

## [x] phase1-chinese-vocal-feasibility: 调研开源中文人声音乐模型在 Apple M4 16GB 的可行性
仅创建并编写独立文档 `docs/chinese_vocal_feasibility.md`（不修改其他代码或配置，避免与主实验分支冲突）：
1. 针对汉乐府中文歌词演唱（如《江南》），系统调研主流开源预训练方案（重点对比 DiffRhythm、ACE-Step、YuE，并简述“纯器乐 + 独立中文歌声合成”分轨方案）。
2. 从 6 个维度对比：模型规模与 Apple M4 16 GB 统一内存（MPS/CPU）可行性、中文吐字与韵律对齐能力、对古风/极简约束的可控性、开源协议与商用风险、环境依赖复杂度、以及 Phase 2 的推荐接入策略。
3. 严禁虚构未实测的跑分数字；未在本机实测的内存/耗时须明确标注为估算或文献/官方参数。
Gate: test -s docs/chinese_vocal_feasibility.md
