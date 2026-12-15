# Melodio（音乐 Agent）

Melodio 是一个「对话式音乐播放」小程序：用户用自然语言和 AI 助手聊天，助手负责搜索歌曲、播放、点播第几首、推荐、切换账号等一切操作。

- **melodio_frontend** — 微信小程序前端（原生开发，无第三方 UI 框架）
- **agent_backend** — Python 后端：FastAPI + LangGraph，接入网易云音乐能力并驱动 AI Agent

> 后端由 Spring Boot + LangChain4j 重写而来，接口契约与前端完全兼容（`/api/music`、`/api/user`、`/api/rank`）。

## 核心特性

### AI 对话 Agent（LangGraph）
- **意图预筛 + 双路径编排**：11 种意图规则分类（顺序短路，LLM 仅对短消息兜底），简单分支直接生成回复；搜索/点歌分支进入真 tool-calling 循环（`create_react_agent`），模型自主决定搜索关键词与数量
- **工具集**（`@tool` 注册）：搜索歌曲并缓存歌单、按序号取歌、查歌单、播放链接、退出登录、切换账号、播放器控制等
- **上下文记忆**：对话历史 MySQL 持久化 + Redis 热缓存（超 20 条裁剪、TTL 1 小时），每次携带最近 10 轮
- **RAG 音乐知识库**：本地 ONNX 向量模型（bge-small-zh-v1.5）+ 内存余弦检索，仅知识类意图触发；知识表空时自动创建 9 条默认知识；`init-default` 幂等
- **个性化推荐**：基于播放历史（近 7 天完整播放）与歌手偏好统计生成推荐关键词，过滤最近听过的歌保证多样性
- **账号切换**：多轮引导式切换（记账号追问密码，Redis pending 记忆 TTL 10 分钟）

### 音乐能力（网易云音乐）
- 关键词搜歌、逐字/普通歌词、无损播放链接（Cookie 鉴权）
- 网易云授权：账号密码登录、手机验证码登录、扫码登录，Cookie 存 Redis（TTL 30 天）+ MySQL 兜底
- 播放历史记录（≥5 秒计入，按歌曲去重、上限 50 条）+ 歌手偏好统计
- 排行榜（热歌/新歌/飙升），Redis 缓存 10 分钟 + MySQL 兜底，支持强制刷新

### 容错设计
- **Redis 可选**：不配置 REDIS_HOST 时全部降级 MySQL，行为不变
- **网易云网关不可达**：搜索返回空列表、Cookie 校验走宽松策略，对话不中断
- **LLM 失败/超时**：各环节有降级路径（风格推断 2 秒超时 → 歌手名猜测）

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | 微信小程序原生（WXML/WXSS/JS） |
| 后端 | Python 3.12 · FastAPI · SQLAlchemy 2.0 |
| Agent | LangGraph 0.6（StateGraph 意图编排 + create_react_agent 工具循环） |
| LLM | OpenAI 兼容协议（阿里云百炼，deepseek-v4.1-flash-1017） |
| 向量 | fastembed（本地 ONNX，bge-small-zh-v1.5） |
| 存储 | MySQL 8 · Redis（可选，缺失时自动降级） |
| 音乐源 | NeteaseCloudMusicApi 网关（Docker） |

## 项目结构

```
melodio/
├── agent_backend/                # Python 后端
│   ├── app/
│   │   ├── main.py               # FastAPI 入口（CORS/校验异常处理/启动初始化）
│   │   ├── config.py             # pydantic-settings 配置（.env + 环境变量）
│   │   ├── db.py / models.py     # SQLAlchemy 引擎与 ORM（8 张表）
│   │   ├── schemas.py            # Pydantic DTO（JSON camelCase，与前端契约一致）
│   │   ├── netease.py            # 网易云网关 HTTP 客户端
│   │   ├── cache_store.py        # Redis 可选层（5 类 key + TTL）
│   │   ├── store.py              # Redis 优先 + MySQL 降级的组合读写
│   │   ├── llm.py                # ChatOpenAI 封装
│   │   ├── tools.py              # 普通工具函数（保真路径）
│   │   ├── agent_tools.py        # @tool 注册（Agent 化路径）
│   │   ├── rag/                  # 向量化 + 内存检索 + 默认知识库
│   │   ├── graph/                # LangGraph：意图分类/节点/状态图/子 Agent
│   │   ├── services/             # 账号、历史偏好、风格、网易云授权、排行榜、对话
│   │   └── routers/              # music / user / rank / knowledge 四组路由
│   ├── tests/regression.py       # 全端点回归脚本
│   ├── requirements.txt
│   └── .env                      # 本地配置（不入库）
├── melodio_frontend/             # 微信小程序
│   ├── pages/                    # index（聊天主页）/ login / my / rank / search / settings
│   ├── components/               # song-card / command-input / o3ic-panel 等
│   └── utils/                    # api.js（统一网关请求）/ player.js / netease.js
└── er_diagram.drawio             # 数据库 ER 图
```

## 快速开始

### 1. 准备依赖服务（Docker）

- **MySQL 8**：库名 `music_agent`（表由后端自动创建，无需手工导入 SQL）
- **Redis**：可选，未启动则相关功能自动降级
- **网易云 API 网关**：默认 `http://127.0.0.1:3000`（NeteaseCloudMusicApi / ncm-api 镜像）

### 2. 配置并启动后端

`agent_backend/.env`（参考项，密钥请勿提交仓库）：

```ini
# LLM API Key 直接取系统环境变量 ALIQWEN_API_KEY（OpenAI 兼容协议）
AI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
AI_MODEL=deepseek-v4.1-flash-1017
MUSIC_API_BASE_URL=http://127.0.0.1:3000
DATABASE_URL=mysql+pymysql://root:<密码>@127.0.0.1:3306/music_agent?charset=utf8mb4
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_PASSWORD=<密码>
```

启动（首次会自动建表并向量化知识库）：

```bash
cd agent_backend
python -m app.init_db        # 可选：手动建表
python -m uvicorn app.main:app --host 0.0.0.0 --port 8080
```

### 3. 启动小程序

1. 微信开发者工具打开 `melodio_frontend`
2. `utils/api.js` 中 `gatewayBaseURL` 指向后端地址（默认 `http://localhost:8080`）
3. 开启「不校验合法域名」，编译预览

## 主要接口

统一网关 `http://localhost:8080`，完整契约见 `melodio_frontend/utils/api.js`：

| 前缀 | 说明 |
| --- | --- |
| `POST /api/music/chat` · `GET /api/music/greeting` | AI 对话与个性化开场白（AgentReply：reply + songs 歌单 + action 前端指令） |
| `GET /api/music/search` · `/play-url` · `/lyric/new` · `/cache-song-id` | 搜索 / 播放 / 歌词 / 序号点歌 |
| `POST /api/music/login` · `/register`（`/api/user/*` 同义） | 账号密码登录注册 |
| `/api/user/qr-key` · `/qr-create` · `/qr-check` · `/qr-login` | 扫码登录 |
| `POST /api/music/play-history` · `GET/DELETE /api/music/play-history` | 播放历史记录 / 查询 / 清空 |
| `GET /api/music/user-preference` · `/genre` · `/genres/batch` | 偏好统计 / 歌曲风格 |
| `GET /api/rank/list?type=hot|new|rising` · `POST /api/rank/refresh-all` | 排行榜 |
| `/api/music/knowledge/*` | 知识库增删查（add/search/rebuild-index/init-default） |

## 运行回归测试

```bash
# 终端 1：启动后端
cd agent_backend && python -m uvicorn app.main:app --port 8080
# 终端 2：跑全端点回归（账号/音乐/授权/排行/知识库/全部意图对话）
cd agent_backend && python tests/regression.py
```

## 说明

- 前端已含深色/浅色主题、左滑历史记录、歌曲卡片等交互；播放器状态由 `utils/player.js` 全局共享
- Cookie 与 API Key 等敏感信息不入库：`.env` 已在 `.gitignore` 中
- 数据库含两套 ID 语义：`play_history/user_preference` 存网易云用户 ID，其余表 FK 到 `user_account` 主键
