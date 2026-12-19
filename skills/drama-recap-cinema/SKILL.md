---
name: drama-recap-cinema
description: >-
  16:9 / 2.35:1 电影宽银幕剧集出海精讲全流程制作技能（Drama Recap Cinema）。
  适用于将 40–60 分钟长剧集/电影精剪为约 10 分钟、高留存的跨语种解说视频（如韩剧/日剧/华剧英文出海）：
  涵盖竞品拉片与原片体检、A/B/C 三角度差异化选题、中文先审与汉英控字、Whisper 原声词级卡点、
  Hook 先行样片审阅、ElevenLabs 字符级时间戳配音（断点续跑）、2.35:1 去旧字幕/水印与转正锐化、
  三乐章 BGM 原声彻底静默让位混音、-14.0 LUFS 线性标准化、白/金双模式硬字幕 + 同步双语 SRT 与 32 帧 QA 闭环。
  凡要求「剪辑电视剧解说 / 做10分钟剧集精讲 / 英文出海剧评 / 制作类似电影宽银幕解说视频」或呼叫 `drama-recap-cinema` 时立即加载使用。
---

# 电影宽银幕剧集出海精讲（`drama-recap-cinema`）制作技能

一套完全可移植、零硬编码路径、可由 JSON 预设与覆盖参数随时调优的 **剧集精讲视频自动化生产工作流**。将 45 分钟拖沓原片高密度压缩至 **约 10 分钟（4.5:1 黄金压缩比）**，实现“**旁白推进剧情 × 原声高光保留 × 电影级声画呼吸感**”。

- **工具箱 CLI**：[`scripts/tools.py`](./scripts/tools.py)（`drama-recap-tools`：`check-env` / `init-project` / `probe-video` / `pin-orig` / `qa`）
- **配音合成 CLI**：[`scripts/synth_vo.py`](./scripts/synth_vo.py)（`drama-recap-vo`：ElevenLabs `/with-timestamps` 断点续跑与限速重试）
- **渲染总装 CLI**：[`scripts/render.py`](./scripts/render.py)（`drama-recap-render`：帧精准 30fps 裁切、三乐章混音、硬字/SRT、Publish Kit、`--selftest`）
- **内置预设皮肤**：[`presets/`](./presets/)（`cinema_mystery_235` / `clean_editorial_16x9` / `essay_warm_gold`）
- **参考规范**：[`references/schema.md`](./references/schema.md) · [`references/editorial_angles.md`](./references/editorial_angles.md) · [`CUSTOMIZE_GUIDE.md`](./CUSTOMIZE_GUIDE.md)

![2.35:1 Layout Guide](./references/layout_235_guide.png)

---

## 一、8 条不可违背的出片铁律

1. **先审角度，再出 Hook，最后出全片（零返工闸门）**：
   - 未经用户确认选题角度（A/B/C）前不写全片稿；未经用户确认 **Hook 样片（40–50s）** 的声线、字号与原声衔接前，绝不启动全片 10 分钟配音与渲染。
2. **黄金旁白 / 原声呼吸比（禁从头念到尾）**：
   - 10 分钟单集解说推荐 **旁白 `50%–60%` + 原声高光 `40%–45%`**。原声绝不乱切，必留 4 类高光时刻：动作/强音效戏、定人设名句、情绪交锋摊牌、心动/悬念反转。
   - **三明治接缝法**：进原声前旁白只给“搭台句”（禁提前念出台词）；出原声后 `0.2–0.4s` 紧接推进或冷峻反差对照。
3. **跨语种控字与中文先审机制**：
   - 目标配音为英文时，务必先提交中文审阅脚本；按 **汉英 `1.9:1` 时效比** 控字（10 分钟片 ≈ 英文 `750–950` 词、150 wpm 舒适叙事语速）。
4. **2.35:1 物理去旧字与去水印**：
   - 遇倒置片源（`flip_180: true`）或底部带旧硬字幕/角落水印的素材，先用 `drama-recap-tools probe-video` 生成带 `y=100/136/920/944/975/1010` 标尺的 `mask_guides.jpg`，确认 `letterbox` 上下黑边（默认 `136px`）能 **100% 物理遮净旧字与水印且不裁主体**。
5. **原声窗 BGM 彻底静默让位**：
   - 任何原声（`orig`）片段切入前 `0.42s`，解说 BGM 通过余弦包络平滑淡出至 **`0.0`**，原声全程保持 `0.0`，结束后 `0.46s` 再平滑淡入；多幕间 BGM 自动 `1.4s` 交叉淡化。
6. **线性 `-14.0 LUFS` 标准化（禁 FFmpeg `alimiter` 自动提电平）**：
   - 全片先测 `ebur128` 积分响度，施加纯线性 `volume` 增益至 `-14.0 LUFS`，接 **`alimiter=level=disabled:limit=0.750:attack=4:release=60`**（为 AAC 有损编码留足余量，保证最终 **`True Peak <= -1.2 dBFS`** 且保留自然电影动态 `LRA >= 4.5 LU`）。
7. **帧精准 CFR 与零重叠双轨字幕**：
   - 每段视频切片严格 `-frames:v <N>` 锁定整数帧（30fps CFR），彻底消除 10 分钟多切片拼接漂移。
   - 字幕时间轴严格源于 ElevenLabs 字符时间戳；烧录硬字幕时必须切 `cwd` 至 `.ass` 同目录传相对文件名（彻底规避 Windows 盘符与中文路径转义崩坏）；同步导出无 UTF-8 BOM 的审查用 `.srt`，强制校验 `overlaps = 0` 且与 `.ass` 条数 100% 一致。
8. **全维度 QA 闭环（亲眼 + 亲耳）**：
   - 交付前必跑 `drama-recap-tools qa --sample-audio`：检查 `ffprobe` / `ebur128`、亲眼检查 16 帧（Hook）或 32 帧（全片）QA 拼图（0 倒置、0 旧字泄漏、字幕居中零叠字）、亲耳试听 3 段跨幕与原声衔接音频。

---

## 二、标准 6 步端到端工作流（SOP）

### Step 0｜环境体检与建案
```bash
drama-recap-tools check-env
drama-recap-tools init-project --dir "./my_drama_ep01" --preset cinema_mystery_235
```
将原片、免版权 BGM、CC0 SFX 放入 `01_source/`，确认环境变量 `ELEVENLABS_API_KEY` 已设置。

### Step 1｜原片体检 & 标尺核验（避开旧字/黑场/水印）
```bash
drama-recap-tools probe-video --video "./my_drama_ep01/01_source/episode_01.mp4" --out-dir "./my_drama_ep01/04_storyboard/probe" --flip180
```
检查 `mask_guides.jpg`（确认旧字幕未突破 `y=944`）与 `overview_16grid.jpg`（记录有效剧情起止秒数，剔除冗长片头/演职员表）。

### Step 2｜提出 3 个差异化选题角度（中文先审）
参考 [`references/editorial_angles.md`](./references/editorial_angles.md)，结合原片真实高光戏核输出 **A（反差爽感流）/ B（权力心理深度流）/ C（奇幻悬疑伏笔流）** 三个方案供用户拍板；确认后编写完整双语台本并落盘 `02_script/episode_manifest.json`。

### Step 3｜原声词级卡点（可选 Whisper 精确定位）
```bash
drama-recap-tools pin-orig --video "./my_drama_ep01/01_source/episode_01.mp4" --ranges "./my_drama_ep01/02_script/orig_ranges.json" --language ko --output "./my_drama_ep01/02_script/orig_word_times.json"
```
根据精确毫秒起止点填写 `episode_manifest.json` 中每个 `orig` 块的 `src_start`/`src_end` 与 `rel_start`/`rel_end`。

### Step 4｜Hook 先行配音、渲染与审阅
```bash
drama-recap-vo --manifest "./my_drama_ep01/02_script/episode_manifest.json" --dry-run
drama-recap-vo --manifest "./my_drama_ep01/02_script/episode_manifest.json" --only-hook
drama-recap-render --manifest "./my_drama_ep01/02_script/episode_manifest.json" --only-hook
drama-recap-tools qa --video "./my_drama_ep01/05_output/example_ep01_hook.mp4" --srt "./my_drama_ep01/05_output/example_ep01_hook_zh.srt" --ass "./my_drama_ep01/04_storyboard/hook_primary.ass" --out-dir "./my_drama_ep01/05_output/qa_hook" --sample-audio
```
将 Hook MP4、同步中文 `.srt` 和 QA 拼图交用户审阅通过。

### Step 5｜全片合成、渲染与快速音轨微调
```bash
drama-recap-vo --manifest "./my_drama_ep01/02_script/episode_manifest.json"
drama-recap-render --manifest "./my_drama_ep01/02_script/episode_manifest.json"
```
*仅需调整 BGM 音量、原声增益或压限余量时，使用 `--audio-remux` 跳过视频重编码，约 10 秒完成 `-c:v copy` 无损画面换轨*：
```bash
drama-recap-render --manifest "./my_drama_ep01/02_script/episode_manifest.json" --audio-remux
```

### Step 6｜全片终检 QA 与发布资料包交付
```bash
drama-recap-tools qa --video "./my_drama_ep01/05_output/example_ep01_final.mp4" --srt "./my_drama_ep01/05_output/example_ep01_review_zh.srt" --ass "./my_drama_ep01/04_storyboard/full_primary.ass" --out-dir "./my_drama_ep01/05_output/qa_full" --sample-audio
```
最终交付：`final.mp4` + `review_zh.srt` + `YouTube_publish_kit.txt`（精确 Chapters + CC-BY 4.0 / CC0 版权署名）+ 双 16 帧 QA 拼图。

---

## 三、错误处理与依赖说明

- **核心依赖**：Python `>=3.9`、`numpy`、`Pillow`、`imageio-ffmpeg`（当系统无 `ffmpeg` 时自动回退）。
- **可选依赖**：`openai-whisper`（仅 `pin-orig` 命令需要）。
- **API 限速与故障**：`drama-recap-vo` 内置 `time.monotonic()` 速率间隔（默认 `0.6s`）、5xx 指数退避重试 3 次，429 明确抛出 `RateLimitError`，401/402/403 打印完整响应体并立即中止（**绝不静默降级为低质机械 TTS**），且所有已成功块均缓存支持断点续跑。
- **版权与素材合规**：本工具仅处理用户合法拥有的视频、免版权 BGM 与 CC0 SFX；禁止在仓库或发布包中混入无授权音乐或泄露 API Key。
