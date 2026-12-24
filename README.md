# holdem-sim：德州扑克（无限注）模型对战模拟器

一个模型玩家（座位 0）对 5 个规则机器人（TAG×2、跟注站×2、随机跟注×1），6 人桌，盲注 $5/$10，
所有人起始 $1000 虚拟筹码；对手输光自动补码，模型不补码。按墙钟时间跑（默认 600 秒），
每手写入 JSONL，最后输出中文 Markdown 报告。

## 安装
```bash
cd /workspace/holdem-sim
python3 -m venv .venv && .venv/bin/pip install treys pytest   # treys 只用于测试对照
.venv/bin/python -m pytest -q
```

## 运行
```bash
# 1) Jev（TypeSafe 决策模型）——需要 key
export JEV_API_KEY=...                                     # TypeSafe console 的 key
# 默认 JEV_BASE_URL=https://api.typesafe.ai/v1/systemone  JEV_MODEL=jev-latest
# 用 OpenRouter 的 key：
#   export JEV_API_KEY=$OPENROUTER_API_KEY JEV_BASE_URL=https://openrouter.ai/api/alpha/decisions JEV_MODEL=typesafe/jev-1.14
# 用 Venice 的 key：
#   export JEV_BASE_URL=https://api.venice.ai/api/v1/decisions JEV_MODEL=jev-latest
.venv/bin/python run.py --backend jev --seconds 600 --seed 42

# 2) DeepSeek 替身（不是 Jev）
.venv/bin/python run.py --backend deepseek --seconds 600 --seed 42

# 3) 任意 OpenAI 兼容聊天模型
LLM_BASE_URL=https://.../v1 LLM_MODEL=xxx LLM_API_KEY=... .venv/bin/python run.py --backend openai

# 4) 离线冒烟测试（规则机器人当主角）
.venv/bin/python run.py --backend bot --seconds 20
```
输出在 `runs/<时间戳>-<backend>/`：`hands.jsonl`、`meta.json`、`report.md`。

## 结构
- `holdem/evaluator.py` 5–7 张牌型评估（已与 treys 对照 2 万局随机对决一致）
- `holdem/pots.py` 边池构建与分配（平分、零头给按钮左侧第一位）
- `holdem/engine.py` 牌局引擎：盲注轮转、最小加注、全下、不完整加注不重开、未跟注退回、跑完公共牌
- `holdem/players.py` `Player` 接口 + 规则机器人
- `holdem/llm.py` `LLMPlayer`（聊天模型，必须返回 JSON 动作；无效 → 过牌/弃牌并计为错误）、
  `OpenAICompatBackend`、`DeepSeekBackend`、`JevPlayer`/`JevBackend`

## 关于 Jev 的接法
Jev 不是聊天模型，**不兼容 OpenAI /chat/completions**：它只回答类型化问题（Choice/Noul/Score），
返回选项和概率。所以 `JevPlayer` 把牌局状态作为 `state`，问一个 Choice 问题：
`fold / check / call / raise_small(≈1/3 池) / raise_medium(≈2/3 池) / raise_large(≈1 池) / all_in`
（只列出当前合法的选项），具体下注金额由代码换算（TypeSafe 文档也建议数学交给代码）。
