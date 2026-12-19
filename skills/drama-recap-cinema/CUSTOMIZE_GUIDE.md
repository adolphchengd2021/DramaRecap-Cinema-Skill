# 二开调优与零改代码定制指南（`CUSTOMIZE_GUIDE.md`）

本技能把所有视觉、音频、配音与字幕参数全部从核心 Python 代码中抽离为 **Preset JSON**。团队成员可以**零改代码**在单集 `episode_manifest.json` 里用 `preset_overrides` 精细调整，也可以 Fork 仓库持续迭代。

---

## 一、零改代码快速调参（在 `episode_manifest.json` 中覆盖）

示例：把默认 2.35:1 遮幅改为更窄的 110px、关闭 180° 翻转、换一位 ElevenLabs 声线、把目标响度调到 `-14.0`、把原声 BGM 压低更多：

```json
{
  "preset": "cinema_mystery_235",
  "preset_overrides": {
    "video": {
      "flip_180": false,
      "crop_scale_zoom": 1.03,
      "cas_strength": 0.20,
      "letterbox": { "enabled": true, "top_px": 110, "bottom_px": 110, "color": "black" }
    },
    "voice": {
      "voice_id": "JBFqnCBsd6RMkjVDRZzb",
      "voice_name": "George",
      "voice_settings": { "stability": 0.55, "style": 0.22 }
    },
    "audio": {
      "bgm_bed_dbfs": -40.0,
      "duck_fade_out_s": 0.50,
      "limiter_linear_limit": 0.74
    },
    "subtitles": {
      "narrator": { "font_name": "Arial", "font_size": 42, "margin_v": 20 },
      "dialogue": { "font_name": "Georgia", "font_size": 46, "primary_colour": "&H0090E0FF" }
    }
  }
}
```

---

## 二、常见定制场景速查

| 场景 | 推荐修改字段 | 说明 |
| :--- | :--- | :--- |
| **干净片源（无旧字幕/无水印）** | `"preset": "clean_editorial_16x9"` | 关闭上下黑边，开启 `1.04×` 轻缩放与更粗黑描边保证亮画面可读性 |
| **水平镜像盗版源** | `"video": { "flip_180": false, "hflip": true }` | 自动镜像翻回正向 |
| **原片旧字幕偏高，136px 遮不住** | `"letterbox": { "top_px": 152, "bottom_px": 152 }` | 先跑 `probe-video` 看标尺，再加大 `bottom_px` |
| **改做其他语言配音（如日/西/法/葡/繁中）** | `"voice": { "voice_id": "...", "model_id": "eleven_multilingual_v2" }` | 同步替换 `clauses[].en`（主硬字）与 `clauses[].zh`（审阅 SRT） |
| **原声台词整体偏小或偏爆** | `"audio": { "orig_min_gain": 0.9, "orig_max_gain": 1.6 }` | 压低 `orig_max_gain` 可防止极安静场景抬高底噪 |
| **AAC 编码后 True Peak 仍 > `-1.2 dBFS`** | `"audio": { "limiter_linear_limit": 0.72 }` | 改完执行 `--audio-remux`，无需重编码视频 |
| **macOS / Linux 缺 Windows 字体** | `"font_name": "DejaVu Sans"` / `"Helvetica"` | 先用 `drama-recap-tools check-env` 查看本机可用字体 |

> **ASS 颜色格式提醒**：`.ass` 的 `primary_colour` 使用 `&HAABBGGRR`（**BGR 顺序**，不是 RGB！）。例如暖香槟金 `RGB(250, 228, 162)` 对应 `&H00A2E4FA`。

---

## 三、新增自定义 Preset

1. 复制 `skills/drama-recap-cinema/presets/cinema_mystery_235.json` 为 `my_custom_preset.json`；
2. 调整参数后即可通过 CLI `--preset ./path/to/my_custom_preset.json` 调用；
3. 若想沉淀为团队内置预设，放回 `presets/` 目录提交 PR / push 到仓库。

---

## 四、团队持续迭代与远程一键升级

当你或同事在 GitHub 仓库优化了脚本、预设或 `SKILL.md` 后：
```bash
# 1. 本地提交并推送新版本
git add .
git commit -m "feat: add new preset or improve audio ducking"
git push origin main

# 2. 其他人同步更新 Agent Skill
npx skills update

# 3. 其他人同步升级 Python CLI
pip install --upgrade "git+https://github.com/adolphchengd2021/DramaRecap-Cinema-Skill.git"
```
