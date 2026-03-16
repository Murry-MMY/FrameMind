[English](./README_EN.md) | 中文
# 极影 - 私有AI视频素材分析系统

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/)
[![Meilisearch](https://img.shields.io/badge/Meilisearch-1.8+-brightgreen)](https://www.meilisearch.com/)

## 📖 项目简介

**极影** 是一个为创作者设计的私有化视频素材分析系统。它能自动扫描你的视频库，利用AI大模型（如Gemini）理解每一段视频的内容，生成结构化的描述标签，并构建可搜索的数据库。从此，你可以像用搜索引擎一样，用自然语言找到你需要的镜头——比如“雪地里行驶的汽车”、“房车内做饭”、“夕阳下的海边”。此外，它对硬件要求极低，普通NAS上都可以运行。

**核心理念**：**私有化 + AI理解 + 精准检索**

**核心价值**：
- 🏠 **完全私有化部署**：所有数据和AI分析都在本地设备上运行，无需上传素材到云端，保护隐私与版权。
- 🔍 **语义级精准检索**：告别简陋的文件名搜索。基于AI生成的元数据，实现内容级别的搜索。
- 🎬 **视频精细检索**：每个视频划分为多个事件，并记录了每个事件的精确起止时间，搜索结果可直接从事件开始的位置预览。
- 🖥️ **硬件需求低**：AI分析结果保存在本地数据库，各服务容器内存占用低。
- ⌚️**无人值守**：可以设置监听目录，对目录内的视频自动监听，定时对新视频完成采样。

## ✨ 核心功能

- **自动化扫描**：定时监控指定文件夹，自动处理新增或修改的视频。
- **AI智能分析**：调用Gemini等大模型，将视频分解为多个事件，并生成：场景类型、摘要、详细描述、关键词、人物活动、推荐缩略图时间等。
- **多模态检索**：通过Meilisearch搜索引擎，支持全文搜索、日期筛选、场景类型筛选。
- **断点续传与失败重试**：已处理的视频不会重复分析；遇到错误自动重试，不影响整体进度。
- **缩略图生成与管理**：自动抽帧生成缩略图，并清理未被使用的临时文件，节省空间。
- **视频播放器**：内置Flask视频流服务，支持按时间跳转播放，并集成“复制文件名”、“显示当天视频”等实用功能。
- **多设备协同**：支持一台设备抽帧，另一台设备分析API，通过共享文件夹协作。但请注意：**两台设备同时处理同一个视频文件可能导致权限冲突而报错**。目前建议采用“单机抽帧 → 另一机分析”的分批模式。如果用户对此功能需求强烈，我们将在未来版本中优化并发处理机制。

## 🛠️ 技术栈

| 组件 | 用途 |
|------|------|
| **Python 3.11** | 核心开发语言 |
| **Gemini API** | 视频内容分析与向量生成 |
| **Meilisearch** | 搜索引擎（支持向量检索） |
| **MariaDB** | 元数据存储（事件、缩略图路径、向量等） |
| **FFmpeg** | 视频抽帧与处理 |
| **Flask** | 视频播放与统计服务 |
| **Nginx** | 前端代理与静态文件服务 |
| **Docker** | 容器化部署（可选） |

## 运行方式

本系统支持两种运行模式：

- **宿主机运行**：分析脚本直接在物理机或虚拟机上运行，访问本地文件系统，适合利用 GPU 加速抽帧。此时需要使用 `VIDEO_ROOT_HOST` 和 `FRAME_ROOT_HOST` 指向宿主机上的真实路径。

- **容器内运行**：数据库、搜索引擎、前端等服务通过 Docker 容器运行，它们访问的是容器内部的文件系统。通过卷挂载，将宿主机的路径映射到容器内固定的路径（如 `/videos`、`/frames`），容器内服务使用 `VIDEO_ROOT_CONTAINER` 和 `FRAME_ROOT_CONTAINER` 访问这些挂载点。

**为什么有两套路径变量？**
- 宿主机路径（带 `_HOST`）用于分析脚本在宿主机上寻找视频文件。
- 容器内路径（带 `_CONTAINER`）用于容器内的服务（如 Flask）访问同样的文件，它们通常通过卷挂载与宿主机路径对应。

例如，如果你的视频存放在 `/mnt/videos`，那么在 `.env` 中设置：
```text
VIDEO_ROOT_HOST=/mnt/videos
VIDEO_ROOT_CONTAINER=/videos
```

并在 docker-compose.yml 中将 /mnt/videos 挂载到容器的 /videos。这样分析脚本和容器服务就能访问同一批文件。

如果你只在宿主机上运行分析脚本，而不使用 Docker 容器，则只需关注 VIDEO_ROOT_HOST 和 FRAME_ROOT_HOST，其他容器相关变量可忽略。

🚀 快速开始

前提条件

· 一台运行 Docker 的设备（支持 x86/arm）
· 一个 Gemini API Key（或其他兼容的AI模型）
· FFmpeg 和 ffprobe（分析脚本需要，如果用容器则自动安装）
· （可选）一台带有NVIDIA GPU的设备用于加速抽帧

1. 克隆仓库

```bash
git clone https://gitee.com/murry-my/FrameMind.git
cd FrameMind
```

2. 准备必要的文件

在项目目录下创建以下文件夹，用于存放配置和数据：

```bash
mkdir -p nginx/conf nginx/html
mkdir -p data/mariadb data/meilisearch
mkdir -p videos frames
```

3. 配置环境变量

复制 .env.example 为 .env，并填写你的配置：

```bash
cp .env.example .env
# 编辑 .env 文件，填入数据库密码、API密钥等
```

如何获取 API 密钥？

· Gemini API Key：访问 Google AI Studio，登录后点击「Get API key」创建。免费额度足够测试。
· 老张AI等代理：需在对应平台注册并获取密钥，然后在 process_video.py 中修改 BASE_URL 和 API_KEY。

.env 文件如何生效？
docker-compose 会自动读取同目录下的 .env 文件，将其中的所有变量注入到容器环境中。你在 docker-compose.yml 中使用的 ${VAR} 会被替换为实际值。

4. 启动服务（Docker Compose 方式）

```bash
docker-compose up -d
```

5. 初始化数据库

容器启动后，数据库是空的。需要创建表结构。只需运行一次 process_video.py，它会自动调用 init_database 创建表。

6. 复制 Meilisearch 主密钥

在 nginx/search.html 中找到 apiKey 字段，将其值替换为你的 Meilisearch 主密钥，用于页面访问数据库。

7. 验证服务是否正常

· 访问 http://你的IP:4003/search.html，应该看到搜索页面（虽然还没有数据）。
· 访问 http://你的IP:4004/stats，应该返回统计信息（初始为 0）。
· 访问 http://你的IP:4002/health，应返回 {"status":"available"}。

📁 项目结构

```
FrameMind/
├── frame_files/                # 抽帧图片存放目录
├── analysis/                   # 视频分析核心脚本
│   ├── process_video.py        # 主处理函数
│   ├── process_video_GPU.py    # 启用GPU加速的主处理函数
├── flask_server/               # Flask视频服务
│   ├── requirements.txt        # Python 依赖
│   └── video_server.py
├── nginx/                      # Nginx配置文件
│   ├── search.html             # 视频搜索页面
│   ├── bulma.min.css           # CSS 样式
│   ├── index.min.js            # Meilisearch 客户端
│   └── default.conf            # Nginx 配置文件
├── data/                       # 数据文件
│   ├── meilisearch             # 搜索功能的数据
│   └── mariadb                 # 数据库文件
├── docker-compose.yml          # Docker编排文件
├── .env.example                # 环境变量示例
└── README.md
```

🧩 核心工作流程

1. 扫描视频：脚本遍历配置的文件夹，通过 processed_videos 表识别新视频。
2. 动态抽帧：根据场景变化动态确定采样点，并选取清晰度最高的帧作为缩略图。
3. AI分析：将抽帧图片发送给Gemini，生成结构化的事件描述。
4. 存储元数据：将事件、缩略图路径、向量等存入 MariaDB。
5. 同步索引：数据同步到 Meilisearch，供前端搜索。
6. 前端检索：通过 search.html 实现多条件筛选与语义搜索。

🧪 运行分析脚本（核心步骤）

分析脚本推荐在高性能设备上运行，以便利用 GPU 加速。你也可以将其容器化运行在服务器上（需取消 docker-compose.yml 中 video-analyzer 的注释）。

高性能设备运行（CPU/GPU 可选）

1. 安装依赖（建议使用虚拟环境）：
   ```bash
   cd analysis
   pip install -r requirements.txt
   ```
   requirements.txt 内容如下：
   ```
   pymysql
   openai
   opencv-python-headless
   meilisearch
   numpy
   sentence-transformers
   ```
2. 配置环境变量（同样需要 .env 文件），主要设置：
   · MYSQL_HOST：你的极空间 IP
   · MYSQL_PORT：3307
   · MYSQL_USER、MYSQL_PASSWORD 等
   · VIDEO_ROOT_HOST：视频根目录（如 \\192.168.1.4\sharetome）
   · FRAME_ROOT_HOST：抽帧目录（如 \\192.168.1.4\person\Docer\video_analysis\frame_files）
3. 运行脚本（CPU 版）：
   ```bash
   python process_video.py
   ```
   或 GPU 版：
   ```bash
   python process_video_GPU.py
   ```
4. 脚本会自动扫描 VIDEO_FOLDERS 中的视频，逐个分析并入库。

⚠️ 常见问题

Q1：.env 文件中的变量哪些是必须修改的？

所有带注释“必须修改”的都必须改，包括：数据库密码（两个）、Meilisearch 主密钥、所有目录路径（VIDEO_ROOT_HOST、FRAME_ROOT_HOST 等）、Gemini API 密钥。其余如端口号等可以保留默认值。

Q2：如何获取 Gemini API 密钥？

1. 访问 Google AI Studio。
2. 使用 Google 账号登录。
3. 点击左侧菜单「Get API key」。
4. 创建新密钥，复制保存。

Q3：如果我不想用 Gemini，想用其他模型怎么办？

修改 analysis/process_video.py 中的 analyze_video_with_frames 函数，将 client.chat.completions.create 的调用方式改为你所用模型的 SDK。同时修改 BASE_URL 和 API_KEY 环境变量。

Q4：Nginx 端口为什么用 4003？可以改吗？

可以。如果你改了 docker-compose.yml 中的端口映射，记得同时修改前端页面中请求的地址（/stats 和 /play 已使用相对路径，无需修改）。

Q5：启动容器后，数据库没有表，怎么办？

运行一次分析脚本即可自动创建表结构（见“初始化数据库”一节）。

Q6：抽帧很慢，如何加速？

- 使用 GPU 版脚本（process_video_GPU.py），需安装 CUDA 和对应驱动。
- 如果仍慢，可能是网络路径问题，建议将视频复制到本地处理。

Q7：我想让分析脚本也在容器中运行，怎么做？

取消 docker-compose.yml 中 video-analyzer 服务的注释，并在 analysis/ 目录下创建 Dockerfile（参考 Flask 服务的写法）。但注意：容器内运行可能无法使用 GPU（需配置 nvidia-docker）。

Q8：如何备份数据？

- 数据库：data/mariadb 目录。
- 抽帧图片：frames 目录。
- 搜索引擎索引：data/meilisearch 目录。
  建议定期将这些目录备份到安全位置。

Q9：两台设备同时处理同一个视频文件会怎样？

可能导致权限冲突而报错。目前建议采用“一台设备先抽帧，抽完后另一台再分析”的协作方式。如果用户对此功能有强烈需求，我们将在未来版本中探索更完善的并发机制。

---

🤝 贡献与反馈

我们欢迎任何形式的贡献！如果你在使用中遇到问题或有改进建议，可以通过以下方式参与：

- 提交 Issue：在 Gitee 仓库的「Issues」页面创建新 issue，描述你遇到的问题或建议。Issue 是讨论功能、报告 Bug 的主要渠道。
- 发起 Pull Request：如果你修复了 Bug 或增加了新功能，可以发起 Pull Request（PR）。我们鼓励先通过 Issue 讨论，避免重复劳动。

Gitee 上的 Issue 和 PR 有默认模板，你可以直接填写，没有强制要求。但为了让沟通更高效，建议简要描述修改背景和实现方式。

---

📄 开源协议

本项目采用 MIT 许可证。所依赖的第三方组件（如 MariaDB、Meilisearch、Flask 等）遵循各自的许可证。我们已在 THIRD-PARTY-LICENSES.md 中列出（你可以自行创建该文件，包含各组件的许可证声明）。如果你需要创建此文件，可参考以下模板：

```markdown
# 第三方许可证声明

本项目使用了以下开源组件，并遵守其许可证：

- **MariaDB**：GPL v2 (通过 SQL 协议使用，不构成衍生作品)
- **Meilisearch**：MIT License
- **Flask**：BSD 3-Clause
- **Nginx**：BSD-like
- **OpenCV**：Apache 2.0
- **Python**：Python Software Foundation License
- 其他 Python 库请参考各库的 PyPI 页面
```

---

⭐ 支持项目

如果这个项目对你有帮助，请点个 ⭐，让更多人看到！
