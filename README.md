# 企业级知识库智能问答系统 (Enterprise Knowledge Base QA System)

基于检索增强生成（RAG）技术的企业级知识库问答系统。本项目使用 Flask 作为后端基础框架，结合基于 DeepSeek 的大语言模型推理与本地化文本向量（Text2Vec），实现了从多格式文档解析、混合检索（向量查询 + BM25）、流式响应（SSE）到带权限控制的管理后台完整闭环。

---

## 🌟 核心特性 (Key Features)

- **智能知识库检索 (RAG)**：
  - 支持上传并解析处理 PDF、Word (doc/docx)、TXT 格式文档。
  - **基于混合检索机制**：依靠本地中文大模型 `text2vec-base-chinese` 生成的高维语义向量（余弦相似度）加上后端的 BM25 算法进行精确词块匹配，显著提升关键编号、姓名的召回准确率。
  
- **流式对话体验 (SSE Streaming)**：
  - 基于 Server-Sent Events (SSE) 实现了打字机式的流式响应输出模型。
  - 将用户当前提出的问题、检索命中分片以及历史对话记录合并发送给大模型，模型作答不卡顿、无假死，极大地提升用户体验。
  - 回复下方会自动显示出处文档来源标签，方便用户溯源查阅。
  - 支持对生成回答的“点赞👍”与“踩👎”质量反馈。

- **动态用户权限与角色管理 (Auth & RBAC)**：
  - 采用 `Flask-Login` 进行 Session 状态保持维护，并运用 `bcrypt` 算法实施安全的密码加深处理。
  - **管理员 (Admin)**：全局管理职能（账户角色提权、冻结黑名单账号）、平台文档管理上传入口以及仪表盘视图。
  - **普通员工 (Employee)**：具备独立的私聊、知识库调取问答能力。

- **数据统计可视化看版 (Admin Dashboard)**：
  - 对用户总数、调用总量统计、文档资料分类占比等数据进行聚合展示。
  - 集成 Apache ECharts 折线分析图与饼图进行呈现，并为管理员单独提供近期遭到差评（👎）的回答明细跟进处理。

---

## 🛠️ 技术栈 (Technology Stack)

- **后端应用**: `Flask 2.3`, `Flask-Login`, `Flask-CORS`
- **数据库**: `MySQL` (配合 `SQLAlchemy 2.0` ORM映射) + `PyMySQL` 
- **大模型核心**:
  - LLM 接口：基于 `DeepSeek-Chat` 
  - 核心编排：`LangChain` 相关生态库
- **文本向量化**: 离线纯本地加载部署 `text2vec-base-chinese` 模型，依赖 `torch` + `transformers`
- **文档处理生态**: `PyPDF2`, `python-docx`, `chardet`, `langchain-text-splitters`
- **前端页面**: 原生 HTML / Vanilla JS / 原生纯 CSS（黑暗深色主题设计），融合 `ECharts` 的数据看版。

---

## 📂 核心目录结构 (Project Structure)

```text
langchain_notme/langchian310/
├── app.py                      # Flask App 注册与主入口文件
├── config.py                   # 全局环境变量与基础配置
├── requirements-1.txt          # Python 包依赖清单
├── .env                        # [在此配置数据库密码、DeepSeek Key]
├── models/
│   ├── __init__.py             # 数据库连接实例 (db = SQLAlchemy())
│   ├── document.py             # 文档库、对话记录、消息存储与反馈模型
│   └── user.py                 # 用户实体模型，附带权限鉴别(Admin/Employee)
├── routes/                     # 蓝图路由层
│   ├── __init__.py             
│   ├── admin.py                # 管理页面 API：数据分析与账号管理
│   ├── auth.py                 # 鉴权中心：注册与登录
│   ├── chat.py                 # 对话中心：历史纪录获取、SSE流式聊天
│   └── document.py             # 文档入库中心：文本切片、存储
├── services/
│   └── embedding_service.py    # 词块切分与嵌入计算（向量抽取和 BM25 加权）
├── static/
│   ├── css/style.css           # UI 通用规范与美化
│   └── js/main.js              # SSE流控制、全局AJAX与组件事件
├── templates/
│   ├── base.html               # 骨架页面母版
│   ├── index.html              # 对话中心及主页UI
│   ├── login.html              # 登录与注册
│   └── admin.html              # 管理员态可视化统计前台
├── local_models/               # 请将下载好的本地向量模型防置于此
└── uploads/                    # 存储系统用户上传上来的文档原件
```

---

## 🚀 快速启动 (Quick Start)

### 1. 环境准备
确保本机已经安装好 `Python 3.10+` 和关系型数据库 `MySQL`。

### 2. 获取代码与依赖安装
克隆代码并进入目录后，推荐建立 `conda` 或 `venv` 虚拟环境。
```bash
# 创建虚拟环境（可选）
conda create -n langchain310 python=3.10
conda activate langchain310

# 安装运行所需依赖
pip install -r requirements-1.txt
```

### 3. 配置运行参数
复制或直接建立 `.env` 环境变量文件，配置必要项：

```ini
# Flask 启动密码配置
SECRET_KEY=your_secret_key_here
FLASK_ENV=development

# MySQL 数据库配置
DB_HOST=localhost
DB_PORT=3306
DB_NAME=langchain_db
DB_USER=root
DB_PASSWORD=your_db_password

# DeepSeek API 配置
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
DEEPSEEK_API_KEY=sk-xxxxxx...

# 文档分块配置
CHUNK_SIZE=500
CHUNK_OVERLAP=50
```

### 4. 初始化结构并运行
请确保本机的本地化词向量大模型已经正确存在于 `local_models/text2vec-base-chinese` 路径内。

执行后，代码内部将自行调用 `db.create_all()` 根据 `models` 下的模型定义在 `MySQL` 中创建表结构。
```bash
python app.py
```
> 控制台将输出预加载向量模型进度情况。加载成功后，可以进入浏览器打开 `http://127.0.0.1:5000` 即可出现登录界面。

---

## 🎨 系统使用指北
1. **第一次运行**：您需要先在“登录”界面注册一个新的账号。此时您自动为普通员工 (employee)。
2. **强制提权管理员**：进入您的本地数据库里（如使用 Navicat 软件），表名为 `users`，将您的当前账户字段的 `role` 内容从 `employee` 手动变更为 `admin`。
3. **上传知识文档**：使用已经具备 Admin 权限再次登录，此时后台左下角将浮现“管理后台”图标。同时，在此页面亦可以向云端系统投喂企业的资料文档用于 RAG 阅读。
4. **问答操作**：左上角创建独立对话进程（Session），在输入框中向 AI 提问时 AI 就会带上检索分片来源为您进行解答。

---

## 📋 待优化项 (TODOs)
- [] 扩展对于 Excel 和 Markdown 文件解析逻辑的集成匹配。
- [] 对高频问题进行答案 Redis/缓存。
- [] 通过完善更复杂的 BM25 公式与语义提取因子获得更高的精确切片权重比。

---
📝 *本项目目前只用作课程毕设、科研研讨以及参考学习之用*。