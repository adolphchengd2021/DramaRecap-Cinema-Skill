# Data Schema Reference (`episode_manifest.json` & `preset.json`)

## 1. `episode_manifest.json`

| 字段 | 必填 | 类型 | 说明 |
| :--- | :---: | :--- | :--- |
| `project_name` | 是 | string | 项目标识，写入发布包标题 |
| `project_title_en` | 是 | string | 主推目标语言标题 |
| `project_title_zh` | 否 | string | 审阅用中文标题 |
| `alt_titles_en` | 否 | string[] | 备选标题列表（A/B 测试） |
| `preset` | 否 | string | 内置预设名（`cinema_mystery_235` / `clean_editorial_16x9` / `essay_warm_gold`）或自定义 JSON 路径 |
| `preset_overrides` | 否 | object | 递归覆盖 preset 中任意字段 |
| `source_video` | 是 | string | 原始剧集路径（相对项目根目录或绝对路径） |
| `output_video_name` | 否 | string | 全片 MP4 输出文件名（位于 `05_output/`） |
| `output_review_srt_name` | 否 | string | 全片审阅 SRT 文件名（位于 `05_output/`） |
| `output_hook_video_name` | 否 | string | `--only-hook` 模式下 MP4 文件名 |
| `output_hook_srt_name` | 否 | string | `--only-hook` 模式下 SRT 文件名 |
| `bgm_tracks` | 是 | object | `{ "<BGM_KEY>": { "path": "...", "credit": "..." } }` |
| `sfx_tracks` | 否 | object | `{ "<SFX_KEY>": { "path": "...", "credit": "..." } }` |
| `acts` | 是 | array | 按播放顺序排列的分幕数组 |

### `acts[]` 结构
- `act`：幕名（如 `"Hook"`, `"Act 1"`）
- `is_hook`：boolean，配合 `--only-hook` 筛选审阅样片
- `chapter_title`：YouTube Chapters 显示名称（自动按实测整数帧时间写入 `YouTube_publish_kit.txt`）
- `bgm`：对应 `bgm_tracks` 中的 key
- `bgm_offset_s`：从该 BGM 第几秒起播（避免每幕重复相同前奏）
- `blocks`：有序块数组，每块为 `"type": "vo"` 或 `"type": "orig"`

### `block` (`type: "vo"`)
- `id`：唯一块 ID（对应 `03_audio/vo_blocks/<id>.mp3` 和 `<id>_align.json`）
- `text`：完整旁白原文（送给 ElevenLabs 合成）
- `pre_pad` / `post_pad`：旁白前后静音呼吸秒数（默认 `0.30`）
- `fade_in_s` / `fade_out_s`：首镜头淡入 / 末镜头淡出黑场时长
- `bgm_override` / `bgm_override_offset_s`：可选在幕内切换情绪 BGM（如尾声高潮切回悬疑）
- `pre_sfx`：`{ "key": "THUD", "lead_s": 0.06, "gain": 0.16, "dur_cap_s": null }`
- `sfx`：块内踩点音效数组 `[{ "key": "...", "offset_s": 2.8, "gain": 0.11, "dur_cap_s": 2.2 }]`
- `clauses`：字幕拆分数组，每项 `{ "en": "硬字幕(支持\\n)", "zh": "审阅SRT文字", "needle": "text中的连续原文子串" }`
- `broll`：原片起播秒数列表（如 `[12.0, 24.5, 38.0]`），引擎自动均分本块整数帧数

### `block` (`type: "orig"`)
- `id`：唯一块 ID
- `pre_sfx`：可选在进原声前铺垫反向镲片/转场音
- `clips`：连续拼接的原片片段列表：
  - `src_start` / `src_end`：精确起止秒数（建议先用 `drama-recap-tools pin-orig` 词级定位）
  - `cues`：原声字幕数组 `[{ "rel_start": 0.3, "rel_end": 4.2, "en": "香槟金斜体英字", "zh": "[角色] 中文对照" }]`；留空 `[]` 表示纯动作/音效高光无字幕

---

## 2. `preset.json` 主要分区
- `video`：`width`、`height`、`fps`、`flip_180`、`hflip`、`crop_scale_zoom`、`cas_strength`、`letterbox`（`enabled`, `top_px`, `bottom_px`, `color`）、`crf`、`clip_crf`、`preset_x264`、`clip_preset_x264`、`profile`、`level`
- `audio`：`sample_rate`、`aac_bitrate`、`target_lufs`、`limiter_linear_limit`、`limiter_attack_ms`、`limiter_release_ms`、`bgm_bed_dbfs`、`act_crossfade_s`、`duck_fade_out_s`、`duck_fade_in_s`、`orig_min_gain`、`orig_max_gain`、`orig_edge_fade_in_s`、`orig_edge_fade_out_s`、`vo_edge_fade_in_s`、`vo_edge_fade_out_s`
- `voice`：`provider`、`voice_id`、`voice_name`、`model_id`、`voice_settings`、`rate_limit_s`
- `subtitles`：`max_line_chars`、`min_cue_dur_s`、`merge_gap_s`、`narrator`（ASS 样式对象）、`dialogue`（ASS 样式对象）
