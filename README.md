# Melodio（音乐 Agent）

Melodio 是一个「对话式音乐播放」小程序：用户用自然语言和 AI 助手聊天，助手负责搜索歌曲、播放、点播第几首、推荐、切换账号等一切操作。项目由两部分组成：

- **claudeio_frontend** — 微信小程序前端（原生开发，无第三方 UI 框架）
- **claudeio_backend** — Spring Boot 3 + LangChain4j 的后端服务，接入网易云音乐能力并驱动 AI Agent

## 核心特性

### AI 对话 Agent
- 基于 **LangChain4j** 构建，大模型通过 OpenAI 兼容接口接入（默认 DeepSeek，可配置）
- **意图分类驱动**：先将用户消息分类为 `GREETING / SEARCH / PLAY_BY_INDEX / PLAY_BY_KEYWORD / KNOWLEDGE / CHAT / LOGOUT / SWITCH_ACCOUNT / PLAYER_CONTROL` 等 11 种意图，再按意图走不同处理链路，避免所有请求都走完整 Agent
- **Function Calling 工具集**（`MusicTools`）：搜索歌曲、获取播放链接、从缓存推荐列表按序号点歌（支持"播放第二首"）、退出登录、切换账号等
- **上下文记忆**：对话历史持久化到 MySQL，每次对话携带最近 10 轮历史，支持上下文追问
- **RAG 音乐知识库**：使用 AllMiniLmL6V2 本地向量化 + 内存向量库，仅在实际需要知识的意图下触发检索，并可设置相似度阈值

### 音乐能力（网易云音乐）
- 关键词搜歌、获取歌词、获取播放链接
- 账号体系：账号密码注册/登录
- 网易云授权接入：Cookie 登录、扫码登录、图形验证码登录，Cookie 加密存储（`user_cookie` 表）
- 播放历史记录 + 基于歌手的偏好统计，用于个性化推荐
- 推荐结果缓存（Redis + MySQL `recommend_cache_log` 双写），点播序号时直接从缓存取歌

### 小程序前端
- 主页即聊天界面，AI 回复以打字机效果呈现，识别回复中的歌曲卡片
- 歌曲卡片：播放/暂停、切歌、查看歌词、滑入播放列表
- 左滑查看历史播放记录；排行、搜索、我的等多个页面
- 深色/浅色主题切换（`styles/theme.wxss` / `theme-light.wxss`）
- 播放器状态独立封装于 `utils/player.js`，全局通过 `getApp()` 共享

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | 微信小程序原生（WXML/WXSS/JS） |
| 后端 | Java 21 · Spring Boot 3.4.5 · Spring Web / JPA / Validation |
| AI | LangChain4j 0.36.2（AiService + @Tool + OpenAI 兼容模型） |
| 向量 | langchain4j-embeddings-all-minilm-l6-v2（本地 ONNX，InMemoryEmbeddingStore） |
| 存储 | MySQL 8 · Redis（可选，缺失时自动降级） |
| 构建工具 | Maven · 微信开发者工具 |

## 项目结构

```
melodio/
├── claudeio_backend/                 # Spring Boot 后端
│   └── src/main/java/org/example/
│       ├── agent/                    # MusicAgent（LangChain4j @AiService）
│       ├── config/                   # AI、RAG、Redis、CORS 等配置
│       ├── controller/               # MusicController / KnowledgeController
│       ├── service/                  # 意图分类、对话编排、RAG、网易云 API、登录等
│       ├── tools/                    # MusicTools（Agent 可调用的 @Tool）
│       ├── entity/ · repo/ · dto/    # JPA 实体、仓库、请求/响应 DTO
│       └── resources/
│           ├── db/migration/         # SQL 迁移脚本（V2~V4）
│           └── schema.sql            # 基础建表语句
├── claudeio_frontend/                # 微信小程序
│   ├── pages/                        # index（聊天主页）/ login / my / rank / search / settings / logs
│   ├── components/                   # song-card / command-input / o3ic-panel
│   ├── utils/                        # api.js（统一网关请求）/ player.js / netease.js / agent.js
│   └── styles/                       # 主题样式
├── music_agent.sql                   # MySQL 完整库导出（库名 music_agent）
├── insert_rag_test_data.sql          # RAG 知识库测试数据
└── er_diagram.drawio                 # ER 图
```

## 快速开始

### 1. 准备依赖服务

- MySQL 8：导入根目录的 `music_agent.sql`（或执行 `claudeio_backend/src/main/resources/schema.sql` + `db/migration/` 下的迁移脚本），库名为 `music_agent`
- Redis（可选）：未启动 Redis 时后端会自动降级，相关功能（推荐缓存等）不可用
- 网易云 API 网关：后端默认调用 `http://127.0.0.1:3000` 的 NeteaseCloudMusicApi 服务，请自行部署并保持地址一致

### 2. 配置并启动后端

`src/main/resources` 下需要自行创建 `application.yml`（已在 .gitignore 范围内）：

```yaml
spring:
  datasource:
    url: jdbc:mysql://localhost:3306/music_agent?useSSL=false&serverTimezone=Asia/Shanghai
    username: root
    password: 你的密码
  jpa:
    hibernate:
      ddl-auto: none

spring.data.redis:
  host: localhost
  port: 6379

music:
  ai:
    api-key: 你的 DeepSeek/OpenAI 兼容 API Key
    base-url: https://api.deepseek.com   # 默认值
    model: deepseek-chat                 # 默认值 deepseek-v4-pro
  api:
    base-url: http://127.0.0.1:3000      # NeteaseCloudMusicApi 地址（默认值）

rag:
  max-results: 3                         # RAG 检索条数（默认值）
  similarity-threshold: 0.7              # 相似度阈值（默认值）
```

启动：

```bash
cd claudeio_backend
mvn spring-boot:run        # 或 mvn package 后运行 target/*.jar
```

服务默认监听 `8080` 端口。

### 3. 启动小程序

1. 用微信开发者工具打开 `claudeio_frontend` 目录（appid 已写入 `project.config.json`）
2. 在 `utils/api.js` 中确认 `gatewayBaseURL` 指向后端地址（默认 `http://localhost:8080`）
3. 在开发者工具中开启「不校验合法域名」，编译预览即可

## 主要接口

统一前缀 `/api/music`：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/chat` | 对话入口，返回 Agent 回复 |
| GET | `/greeting` | 生成个性化开场白 |
| GET | `/search` | 关键词搜索歌曲 |
| GET | `/play-url` | 获取播放链接 |
| GET | `/cache-song-id` | 从缓存的推荐列表按序号取歌 ID |
| POST | `/login` · `/register` | 账号密码登录/注册 |
| GET | `/lyric/new` | 获取歌词 |
| POST | `/play-history` | 记录播放历史并更新偏好 |
| GET | `/user-preference` | 查询用户偏好 |

另含扫码登录、Cookie 状态、验证码登录等网易云授权相关接口。

## 运行测试

```bash
cd claudeio_backend
mvn test
```

测试覆盖意图分类上下文、Cookie 校验、登录服务（含无 Redis 场景）、播放链接有效性、推荐多样性、RAG 检索等。

## 说明

- 项目内部代号 `claudeio`（后端目录与 Java 包名 `org.example`），对外产品名为 Melodio
- Cookie 等敏感信息在数据库中以密文形式存储，`application.yml` 中的 API Key 请勿提交到仓库
