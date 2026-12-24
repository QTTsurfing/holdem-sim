# holdem-sim：德州理性副驾（线下朋友局防上头 PWA）+ 无限注模型对战模拟器

本项目包含两部分能力：
1. **德州理性副驾（`docs/`，移动端离线 PWA）**：专为 **4–5 人线下朋友局** 打造的极速决策与防上头工具。单手 1.5 秒点选四色牌面、毫秒级本地算力（~1.5ms 零网络延迟）、支持 **2–9 人桌自由切换（默认 5 人）**、零全桌筹码记账、**可随时开关的「🛡️ 上头刹车」**与听劝躲坑计数。
2. **AI 模型对战模拟器（`holdem/`、`run.py`、`compare_big.py`）**：原有的 6 人桌无限注德州引擎，支持 Jev / DeepSeek / OpenAI 兼容模型与规则机器人对战评测及大样本 duplicate 对照。

---

## 一、线下朋友局 · 移动端理性副驾（推荐）

### 方式 1：GitHub Pages 免费托管，手机随时随地离线打开（无需电脑）
1. 在 GitHub 仓库进入 **Settings → Pages**，将 Source 设为 **Deploy from a branch**，分支选 `main`，目录选 **`/docs`** 并保存。
2. 用手机浏览器（Safari / 微信 / Chrome）打开生成的网址即可秒用；在 iPhone Safari 点击「分享 → 添加到主屏幕」即可像小程序一样全屏离线使用。

### 方式 2：本机 / 局域网立即启动
```bash
# 局域网启动（手机和电脑连同一 Wi-Fi，按终端提示地址扫码/打开）
python3 run.py --companion --host 0.0.0.0 --port 8765
```

### 核心防上头与极速设计
- **极速算力（~1–2ms）**：位掩码 5–7 张牌型评估器（与 `holdem/evaluator.py` 跨语言 21,000 局对照 0 误差）+ 范围加权蒙特卡洛（2,800 次采样）+ 精确补牌 Outs + 牌面高危扫描，完全在手机浏览器本地运行，不依赖任何后端或慢速 API。
- **单手 1.5 秒四色选牌**：大号「点数 + 四色花色（♠黑 ♥红 ♦蓝 ♣绿）」分离按键，先点点数或先点花色都可，点已选牌位即移除，一键「下一手」清空。
- **2–9 人短桌适配（默认 5 人）**：翻前范围与位置标签随桌人数动态变化，专门预警 `A2o–A9o / K2o–K9o` 等朋友局高危被压制陷阱牌；翻后可一键切换在池对手人数与对手松紧风格（紧 / 常规 / 松浪）。
- **免记全桌筹码**：直接点选对手下注尺度（`过牌 / 1/3池 / 半池 / 2/3池 / 满池 / 1.5× / 2×全下`）即可精确换算回本底池赔率与“每跟 100 筹码期望盈亏”，也支持随时切换手填精确底池/跟注额。
- **可开关「🛡️ 上头刹车」**：一键开启后自动收紧翻前入池范围、将翻后跟注安全门槛提高 `+5%~+8%`、并在潮湿危险面拦截单对硬跟超池大注；配合「✅ 听劝弃牌（理性 +1）」本地计数，帮助稳住情绪。

---

## 二、AI 模型对战模拟器（原有功能）

### 安装与测试
```bash
python3 -m venv .venv && .venv/bin/pip install treys pytest   # treys 只用于测试对照
.venv/bin/python -m pytest -q
```

### 运行模拟器
```bash
# 1) Jev（TypeSafe 决策模型）——需要 key
export JEV_API_KEY=...
.venv/bin/python run.py --backend jev --seconds 600 --seed 42

# 2) DeepSeek 替身
.venv/bin/python run.py --backend deepseek --seconds 600 --seed 42

# 3) 任意 OpenAI 兼容聊天模型
LLM_BASE_URL=https://.../v1 LLM_MODEL=xxx LLM_API_KEY=... .venv/bin/python run.py --backend openai

# 4) 离线冒烟测试（规则机器人当主角）
.venv/bin/python run.py --backend bot --seconds 20
```

## 项目结构
- `docs/`：零依赖移动端离线 PWA（`index.html`、`styles.css`、`engine.js`、`app.js`、`manifest.json`、`sw.js`），可直接用于 GitHub Pages
- `holdem/equity.py`：升级版胜率与理性分析核心（已修复多人平局按 `1/n` 平分、新增对手范围采样、翻后下注范围过滤、精确 Outs、牌面危险扫描与 `analyze_spot`）
- `holdem/companion.py`：本地静态服务入口（`run.py --companion`）
- `holdem/evaluator.py`：5–7 张牌型评估（已与 treys 对照 2 万局一致）
- `holdem/pots.py`：边池构建与分配
- `holdem/engine.py`：无限注牌局引擎
- `holdem/players.py` / `holdem/llm.py` / `holdem/viewer.py` / `holdem/report.py`：规则机器人、LLM/Jev 接入、实时观战与报告生成
