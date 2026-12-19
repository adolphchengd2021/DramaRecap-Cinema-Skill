# DramaRecap-Cinema (`drama-recap-cinema`)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](pyproject.toml)

一套**开箱即用、可远程一键安装、完全配置驱动**的 **16:9 / 2.35:1 电影宽银幕剧集出海精讲** 自动化引擎与 AI Agent Skill。

将 40–60 分钟长剧集压缩为约 **10 分钟** 高留存跨语种解说成片：**悬疑叙事旁白 × 原声高光彻底让位 × 三乐章 BGM 情绪跨淡 × 双模式硬字幕 + 同步审阅 SRT × 全维度自动化 QA**。

![2.35:1 Layout Guide](skills/drama-recap-cinema/references/layout_235_guide.png)

---

## 一键远程安装（4 种方式任选）

### 方式 1：一键装为 AI Agent Skill（推荐：Claude Code / Cursor / Codex / Antigravity / Orca）
```bash
npx skills add adolphchengd2021/DramaRecap-Cinema-Skill
```
后续团队仓库升级时，使用者只需运行：
```bash
npx skills update
```

### 方式 2：`pip` 远程安装为全局 CLI 工具
```bash
pip install "git+https://github.com/adolphchengd2021/DramaRecap-Cinema-Skill.git"

# 可选：加装本地 Whisper 以启用原声词级时间戳定位（pin-orig）
pip install "drama-recap-cinema[ai] @ git+https://github.com/adolphchengd2021/DramaRecap-Cinema-Skill.git"
```
安装后直接获得 3 个全域命令：
- `drama-recap-tools`（`check-env` / `init-project` / `probe-video` / `pin-orig` / `qa`）
- `drama-recap-vo`（ElevenLabs `/with-timestamps` 批量配音、断点续跑、限速重试、`--only-hook`）
- `drama-recap-render`（帧精准裁切、多乐章混音、原声静默让位、`-14.0 LUFS` 线性压限、`--audio-remux`、`--selftest`）

### 方式 3：`uvx` 零克隆直跑
```bash
uvx --from git+https://github.com/adolphchengd2021/DramaRecap-Cinema-Skill drama-recap-tools check-env
```

### 方式 4：Fork / 克隆仓库二开优化
```bash
git clone https://github.com/adolphchengd2021/DramaRecap-Cinema-Skill.git
cd DramaRecap-Cinema-Skill
pip install -e .
drama-recap-render --selftest
```

---

## 核心特性与实战规范沉淀

- **FFmpeg 自动兜底**：优先使用系统 `ffmpeg`；未安装时自动回退至 `imageio-ffmpeg`。
- **2.35:1 物理去旧字幕 / 去水印**：支持 180° 倒置修复（`flip_180`）、镜像纠偏（`hflip`）、`CAS` 轻锐化与上下纯黑电影遮幅；附带 `y=100/136/920/944/975/1010` 标尺抽帧体检图。
- **三乐章 BGM + 原声彻底静默让位**：多乐章无缝 `1.4s` 跨淡；每段原声切入前 `0.42s` 余弦淡出至 `0.0`，原声全程零干扰，并自动做原声活跃 RMS 对齐。
- **线性 `-14.0 LUFS` 母带标准**：先测 `ebur128` 积分响度再施加纯线性增益 + `alimiter=level=disabled:limit=0.750`，既保留自然电影动态（`LRA ≥ 4.5 LU`），又确保 AAC 编码后 `True Peak ≤ -1.2 dBFS`。
- **双模式硬字幕 + 同步双语 SRT**：旁白（粗白无衬线 `Segoe UI`）与原声（暖香槟金斜体 `Georgia`）视觉区分清晰；强制校验零重叠、无 UTF-8 BOM、与 `.ass` 条数 100% 一致；内置 `cwd` 相对路径烧录，彻底规避 Windows 路径转义坑。
- **零改代码换风格**：内置 3 套 JSON 预设，任何单集均可通过 `preset_overrides` 定制遮幅、声线、响度与字幕配色。

---

## 内置预设一览（`skills/drama-recap-cinema/presets/`）

| 预设名 | 画幅与遮幅 | 适用场景 | 字幕风格 |
| :--- | :--- | :--- | :--- |
| **`cinema_mystery_235`** | 1920×1080 + 上下 `136px` 纯黑 2.35:1 | 带旧字幕/水印/倒置片源、悬疑爽感解说 | 粗白无衬线旁白 + 香槟金斜体原声 |
| **`clean_editorial_16x9`** | 1920×1080 全满版 + `1.04×` 轻缩放 | 无旧字幕干净原片、通用剧集精讲 | 加粗黑描边白/金双色字幕 |
| **`essay_warm_gold`** | 1920×1080 + 上下 `120px` 宽银幕 | 深度剧评（Video Essay）、情绪心理分析 | 柔暖衬线 `Georgia` + 更轻底噪 BGM |

---

## 文档导航

- 完整 6 步 SOP 与 8 条出片铁律：[`skills/drama-recap-cinema/SKILL.md`](skills/drama-recap-cinema/SKILL.md)
- 零改代码调参 / 二开 / 团队升级指南：[`skills/drama-recap-cinema/CUSTOMIZE_GUIDE.md`](skills/drama-recap-cinema/CUSTOMIZE_GUIDE.md)
- JSON 字段字典：[`skills/drama-recap-cinema/references/schema.md`](skills/drama-recap-cinema/references/schema.md)
- 3 大出海选题框架：[`skills/drama-recap-cinema/references/editorial_angles.md`](skills/drama-recap-cinema/references/editorial_angles.md)

## 合规说明

- 本仓库仅包含开源脚本、预设配置与制作规范文档，**不含任何影视版权素材、音乐文件或 API 密钥**。
- 音频合成需自行配置环境变量 `ELEVENLABS_API_KEY`；配乐与音效请使用获授权的免版权曲库（YouTube Audio Library / CC-BY 4.0 / CC0）并按 `YouTube_publish_kit.txt` 规范署名。

## License

[MIT License](LICENSE)
