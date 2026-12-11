# Overnight Tasks Queue
# 规则：
# - 只会执行 `[ ]` 标记的任务；合并进主分支后改成 `[x]`，想跳过的改成 `[~]`
# - 跑完（READY_TO_MERGE）但还没合并的改成 `[r]`：不会重跑；依赖它的任务从它最近一次的分支开始
# - 补跑少量任务：`python3 .overnight/overnight.py --task a --task b`（不受 4h 下限限制）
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

## [r] evidence-xianghe: 相和系统证据库 + 《江南》《陌上桑》《西门行》约束文件
背景：先读 `docs/PRD.md`（分层复原 L1–L6、证据分级、硬/软约束）。本任务建立证据库与约束文件的格式，后续任务都依赖它。
1. 用 `uv` 在仓库根目录初始化 Python 项目（`pyproject.toml`，Python ≥ 3.11，运行时只用标准库，dev 依赖仅 `pytest`），包目录 `hanyuefu/`。
2. `hanyuefu/evidence.py`：定义并校验两类 JSON 文件，提供 CLI `python -m hanyuefu.evidence check`（校验 `evidence/**/*.json` 与 `constraints/*.json`，有任何错误则非零退出并逐条打印原因）。
   - 证据条目：`id`、`system`（如 `xianghe`）、`layer`（L1–L6）、`claim`、`source`（书名/篇名、卷次或页码、URL 可选）、`excerpt`（原文摘录）、`grade`（`出土实证`/`文献`/`推断`/`拟构`）、`verified`（一律 `false`，由人工抽查后才改）、`notes`。
   - 约束文件（每首诗一份）：`poem_id`、`title`、`text`（全诗）、`category`（《乐府诗集》乐类）、`system`、`constraints` 列表；每条含 `layer`、`kind`（`hard`/`soft`）、`rule`（机器可读，如 `{"type":"pitch_set","degrees":[...]}`、`{"type":"instruments_allowed",...}`、`{"type":"form",...}`、`{"type":"performance",...}`）、`evidence_ids`。
   - 校验规则：引用的证据 id 必须存在；`hard` 约束只能引用 `出土实证`/`文献` 级证据；音高集合用三分损益度数名表示，不得预设为五声（是否五声必须由证据决定，见 PRD 第 7 节）。
3. `evidence/xianghe/*.json`：整理相和歌系统 L1–L4 证据——《乐府诗集》相和歌辞题解、《宋书·乐志》《晋书·乐志》等关于“丝竹更相和，执节者歌”、相和所用乐器、平调/清调/瑟调三调、大曲“艳/解/趋/乱”结构，以及出土乐器（如马王堆瑟）等。
4. `constraints/jiangnan.json`、`constraints/moshangsang.json`、`constraints/ximenxing.json`：先核实三首诗在《乐府诗集》中的乐类归属，再写约束。证据不足的维度宁可留空或标 `soft`，不要硬凑。
5. `tests/test_evidence.py`：覆盖校验器的通过与失败路径（缺失证据 id、hard 引用推断级证据、字段缺失等）。
硬性规则：**严禁编造引用或原文**。查不到原文的条目 `excerpt` 写 `"待核实：未取得原文"`，`grade` 不得高于 `推断`。不调用付费 API。
Estimate: 45m
Gate: uv run pytest -q
Gate: uv run python -m hanyuefu.evidence check
Gate: test -s constraints/jiangnan.json && test -s constraints/moshangsang.json && test -s constraints/ximenxing.json

## [r] vocal-svs-spike: 中文歌声合成本机实测（乐谱驱动，M4 16GB）
目标：验证“由乐谱（歌词 + 音高 + 时值）驱动的普通话演唱”能否在本机跑通，回答 PRD 的 S2。
1. 先读上一轮调研：`git show overnight/20261207-1954-phase1-chinese-vocal-feasibility:docs/chinese_vocal_feasibility.md`。从中选一个**开源、免费、无需登录授权即可下载权重**、支持乐谱输入的歌声合成方案（如 DiffSinger 系、OpenUtau 引擎，或调研文中更合适者）；若首选失败，换一个并记录失败原因。
2. 所有代码与依赖放在 `spikes/vocal/`，使用独立虚拟环境 `spikes/vocal/.venv`（已被 gitignore），**不要修改根目录 `pyproject.toml`**。权重下载到 `spikes/vocal/` 下被忽略的目录或系统缓存，不要提交进 git。
3. 用一段占位旋律（明确标注为非复原）唱出《江南》首句“江南可采莲”，输出 `outputs/spikes/vocal/jiangnan_line1.wav`。
4. 测试能否输入自定义音素序列（绕过普通话字转音），为日后汉代拟音铺路；结果（能/不能/如何做）写进报告。
5. `spikes/vocal/REPORT.md`：选型理由、安装与运行命令（可复现）、峰值内存、合成耗时、音质主观描述、自定义音素测试结果、许可证、遇到的失败。跑不通也必须如实写明卡在哪里。
规则：只用免费开源资源，不调用付费 API，不注册账号。
Estimate: 1h
Gate: test -s spikes/vocal/REPORT.md
Gate: test -s outputs/spikes/vocal/jiangnan_line1.wav

## [r] melody-baseline: 约束内旋律拟构最简基线（《江南》，乐谱 + 瑟渲染）
Depends: evidence-xianghe
目标：回答 PRD 的 S3——最简单的约束生成方法能否在给定约束内产出可听、与歌词对位的旋律。先读 `docs/PRD.md` 和 `constraints/jiangnan.json`。
1. `hanyuefu/melody.py`：读取约束文件，按规则/约束搜索（不训练模型）生成 N 个旋律候选（固定 seed 可复现）；歌词按字对位（一字一音或一字多音须有规则），曲式段落与表演形式（如一唱众和的段落交替）遵循约束文件。
2. 硬约束自动检查函数：候选违反任何 `hard` 约束即丢弃并记录原因；`soft` 违反写入候选元数据。约束全部基于未核实证据，元数据中注明 `evidence_verified: false`。
3. 音高用三分损益计算（宫音绝对高度为占位参数）。输出 MusicXML（可用 MuseScore 打开，含歌词；优先手写 MusicXML 避免新增依赖）到 `outputs/melody/jiangnan/cand{1,2,3}.musicxml`，并复用 `spikes/se_physical_model/se_pluck.py` 的瑟模型（`v2_full` 预设）渲染同名 `.wav`，以及 `candidates.json`（每个候选的约束检查结果、seed、参数）。
4. CLI：`python -m hanyuefu.melody --poem jiangnan --n 3 --out outputs/melody/jiangnan`。
5. `tests/test_melody.py`：可复现性、硬约束检查能拒绝违规候选、MusicXML 结构基本有效、歌词与音符数对齐。
规则：不调用付费 API；不改 `evidence/` 中已有条目的内容。
Estimate: 1h
Gate: uv run pytest -q
Gate: uv run python -m hanyuefu.melody --poem jiangnan --n 3 --out outputs/melody/jiangnan
Gate: test $(ls outputs/melody/jiangnan/*.musicxml | wc -l) -eq 3 && test $(ls outputs/melody/jiangnan/*.wav | wc -l) -eq 3

## [r] se-mawangdui-tuning: 马王堆一号汉墓二十五弦瑟定弦考证 + 瑟模型定弦升级
1. 检索一手与学术来源：考古报告《长沙马王堆一号汉墓》（文物出版社，1973）中瑟的记录（弦数、尾岳分组、柱位、弦长）；Mok (1978) 关于该瑟定弦的研究（补全完整出处）；中文学界关于“内九、中七、外九”柱位与五声定弦推算的论文。写入 `docs/research/mawangdui_se_tuning.md`：每个数据点注明出处与原文；区分“报告实测数据”“学者推算”“我们的推断”；查不到原文的标“待核实”。**严禁编造数据或引用。**
2. 修改 `spikes/se_physical_model/se_pluck.py`：新增可配置的定弦布局（内九/中七/外九三组，内外两组同音），按考证结果设定音高（无法确定处保留占位并在代码注释中说明），新增预设 `v3_mawangdui`；**保留现有 `v1_et12`、`v2_no_sympathetic`、`v2_full` 预设与其输出不变**。同音弦组会增强共鸣弦效果，耦合系数如需调整须在文档说明理由。
3. 继续只依赖 numpy/scipy；运行脚本生成 `outputs/spikes/se/v3_mawangdui_{scale,phrase,single}.wav`。
Estimate: 30m
Gate: test -s docs/research/mawangdui_se_tuning.md
Gate: python3 spikes/se_physical_model/se_pluck.py --out outputs/spikes/se && test -s outputs/spikes/se/v3_mawangdui_phrase.wav

## [ ] evidence-guchui-jiaomiao: 鼓吹（汉铙歌）与郊庙（汉郊祀歌）证据库 + 《战城南》《帝临》约束
Depends: evidence-xianghe
沿用 `hanyuefu/evidence.py` 的格式与校验（如需扩展字段，保持向后兼容并补测试）。
1. `evidence/guchui/*.json`：汉鼓吹曲/短箫铙歌——《乐府诗集》鼓吹曲辞题解、正史乐志中鼓吹乐器（鼓、箫/排箫、笳、铙等）与用途（军乐、仪仗），汉铙歌十八曲“声辞杂写”问题，画像石/砖中的鼓吹图像。
2. `evidence/jiaomiao/*.json`：汉《郊祀歌》十九章与《安世房中歌》——《汉书·礼乐志》等对郊祀用乐、乐器（编钟、编磬等是否用于汉郊祀须查证，不要预设）、演唱形式的记载。
3. `constraints/zhanchengnan.json`（《战城南》）与 `constraints/dilin.json`（《帝临》）：先核实乐类归属，再写约束；证据不足宁可 `soft` 或留空。
硬性规则：**严禁编造引用或原文**；查不到原文的条目标“待核实”且等级不高于 `推断`；所有 `verified` 为 `false`。
Estimate: 40m
Gate: uv run pytest -q
Gate: uv run python -m hanyuefu.evidence check
Gate: test -s constraints/zhanchengnan.json && test -s constraints/dilin.json

## [ ] emotion-mapping: 五首诗的情绪解读（带出处）+ 情绪→音乐参数映射规则
Depends: evidence-guchui-jiaomiao
先读 `docs/PRD.md`（原则：乐类优先于情绪，情绪只在乐类允许范围内调整参数）。
1. `emotion/<poem_id>.json`（jiangnan、moshangsang、ximenxing、zhanchengnan、dilin 共 5 份）：情绪解读（可多个维度与强度）、依据（注本/学者论述的出处与原文摘录，查不到标“待核实”）、不同解读之间的分歧。注意《陌上桑》常见解读偏机智、反讽而非单纯愤怒，须按文献而非预设。
2. `emotion/mapping_rules.json`：显式规则，把情绪维度映射到速度、调式倾向、力度、配器密度、唱腔参数；每条规则说明理由，并声明受哪个乐类约束限制（规则输出不得越出约束文件允许的范围）。
3. 扩展 `hanyuefu/evidence.py` 的 `check` 一并校验 `emotion/*.json`（字段完整、poem_id 对应存在的约束文件），补测试。
硬性规则：**严禁编造引用**；不调用付费 API。
Estimate: 30m
Gate: uv run pytest -q
Gate: uv run python -m hanyuefu.evidence check
Gate: test $(ls emotion/*.json | wc -l) -ge 6

## [ ] bells-chime-modal-spike: 编钟/编磬模态合成验证
目标：回答 PRD 的 S6——用模态合成（每个振动模式为一个衰减正弦/共振器，频率取自测音数据）能否做出可信的金石音色，并与丝弦瑟明显区分。
1. 检索已发表测音数据：曾侯乙编钟（正鼓音/侧鼓音“一钟双音”、主要分音频率与衰减），汉代或先秦编磬测音。数据与出处写入 `spikes/modal_bells/REPORT.md`；没有实测数据的参数标“估算”并说明依据。**严禁编造测音数据。**
2. `spikes/modal_bells/modal.py`（只依赖 numpy/scipy，独立于其他目录）：渲染编钟正鼓音与侧鼓音单音、编磬单音、各自一段音列，输出到 `--out` 目录（如 `outputs/spikes/bells/*.wav`）。
3. 报告中写明与瑟模型（`spikes/se_physical_model/`）在建模方法和听感上的区别，以及下一步需要什么数据。
Estimate: 30m
Gate: python3 spikes/modal_bells/modal.py --out outputs/spikes/bells && ls outputs/spikes/bells/*.wav
Gate: test -s spikes/modal_bells/REPORT.md

## [r] ctis-dataset-check: 核查 CCMusic CTIS 数据集的乐器覆盖与许可
目标：回答 PRD 的 S5。数据集：Hugging Face `ccmusic-database/CTIS`（另可看 Zenodo 记录与 CCMusic 论文 arXiv 2503.18802）。
1. 只获取元数据、数据集卡片和文件/乐器清单（Hugging Face API 或页面）；**不要下载完整音频**（如需试听，最多取 3 个小样本，总计 < 200MB，放在被忽略的 `outputs/` 下）。
2. 查找是否包含：瑟、竽、笙、筑、编磬、编钟、排箫、笳、节/拍板，以及任何“复原/仿古”乐器；记录每种是否存在、样本数量、录音形式（单音还是乐曲片段）。
3. 核实许可证（是否允许本地研究使用、是否禁止衍生作品），给出对本项目的使用建议。
4. 写入 `docs/research/ctis_dataset_check.md`，所有结论附来源链接；无法确认的写“未能确认”。
Estimate: 15m
Gate: test -s docs/research/ctis_dataset_check.md
