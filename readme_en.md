
English | [中文](./README.md)

# FrameMind - Private AI Video Asset Analysis System

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/)
[![Meilisearch](https://img.shields.io/badge/Meilisearch-1.8+-brightgreen)](https://www.meilisearch.com/)

## 📖 Introduction

**FrameMind** is a privacy-focused video asset analysis system designed for creators. It automatically scans your video library, uses AI models (such as Gemini) to understand the content of each clip, generates structured descriptive tags, and builds a searchable database. From now on, you can find the exact footage you need using natural language — like "a car driving in the snow", "cooking inside the RV", or "sunset by the sea". It runs efficiently even on low‑power devices like NAS.

**Core Philosophy**: **Private + AI Understanding + Precision Search**

**Key Values**:
- 🏠 **100% Private Deployment**: All data and AI analysis run on your local devices. No need to upload footage to the cloud, ensuring privacy and copyright protection.
- 🔍 **Semantic‑level Search**: Say goodbye to primitive filename‑based search. With AI‑generated metadata, you can search by content.
- 🎬 **Fine‑grained Video Search**: Each video is split into multiple events, each with precise start/end times. Search results can preview directly from the event start.
- 🖥️ **Low Hardware Requirements**: Analysis results are stored locally; the containerized services have low memory footprint.
- ⌚️ **Unattended Operation**: Set up watch folders and the system will automatically analyze new videos on a schedule.

## ✨ Key Features

- **Automated Scanning**: Monitor specified folders periodically and process new or modified videos.
- **AI‑Powered Analysis**: Call Gemini or other LLMs to decompose videos into events, generating: scene type, summary, detailed description, keywords, activities, recommended thumbnail time, etc.
- **Multimodal Search**: Using Meilisearch, supports full‑text search, date filters, scene type filters.
- **Resumable & Retry**: Already processed videos are skipped; errors are retried automatically without halting the whole process.
- **Thumbnail Management**: Automatically extract frames for thumbnails and clean up unused temporary files to save space.
- **Video Player**: Built‑in Flask video service with time‑jump playback, "copy filename", "show same‑day videos" features.
- **Multi‑device Collaboration**: Let one device extract frames while another runs the API, sharing the same folders.

## 🛠️ Tech Stack

| Component | Purpose |
|-----------|---------|
| **Python 3.11** | Core language |
| **Gemini API** | Video content analysis & embedding generation |
| **Meilisearch** | Search engine (vector search ready) |
| **MariaDB** | Metadata storage (events, thumbnail paths, embeddings) |
| **FFmpeg** | Video frame extraction & processing |
| **Flask** | Video streaming & stats service |
| **Nginx** | Front‑end proxy & static file server |
| **Docker** | Containerized deployment (optional) |

## 🔧 Running Modes

The system supports two modes:

- **Host‑based**: Analysis scripts run directly on the host machine, accessing the local filesystem – ideal for GPU‑accelerated frame extraction. Use `VIDEO_ROOT_HOST` and `FRAME_ROOT_HOST` to point to the actual paths on the host.

- **Container‑based**: Database, search engine, front‑end and Flask services run in Docker containers. They access files via mounted volumes, with container‑side paths like `/videos`, `/frames`. Use `VIDEO_ROOT_CONTAINER` and `FRAME_ROOT_CONTAINER` for these services.

**Why two sets of path variables?**
- `_HOST` variables are for the analysis script running on the host.
- `_CONTAINER` variables are for the services inside containers, which usually map the same host folders.

Example: if your videos are stored under `/mnt/videos`, in `.env` set:
```

VIDEO_ROOT_HOST=/mnt/videos
VIDEO_ROOT_CONTAINER=/videos

```
And in `docker-compose.yml`, mount `/mnt/videos` to `/videos` in the container. Both the analysis script and container services will then see the same files.

If you only run the analysis script on the host (no containers), you only need to care about `VIDEO_ROOT_HOST` and `FRAME_ROOT_HOST`.

## 🚀 Quick Start

### Prerequisites

- A device running Docker (x86/arm supported)
- A Gemini API Key (or compatible AI model)
- FFmpeg and ffprobe (analysis script requires them; will be auto‑installed if you use the containerized analysis)
- (Optional) A device with NVIDIA GPU for accelerated frame extraction

### 1. Clone the repository

```bash
git clone https://github.com/yourusername/FrameMind.git
cd FrameMind
```

2. Prepare necessary directories

```bash
mkdir -p nginx/conf nginx/html
mkdir -p data/mariadb data/meilisearch
mkdir -p videos frames
```

3. Configure environment variables

Copy .env.example to .env and fill in your settings:

```bash
cp .env.example .env
# Edit .env with your database passwords, API keys, paths, etc.
```

How to obtain API keys?

· Gemini API Key: Visit Google AI Studio, log in, and click "Get API key". Free quota is enough for testing.
· Alternative proxies: Register on the corresponding platform and get your key, then modify BASE_URL and API_KEY in process_video.py.

How does .env work?
docker-compose automatically reads the .env file in the same directory and injects its variables into the container environment. Variables like ${VAR} in docker-compose.yml are replaced with the actual values.

4. Start services with Docker Compose

```bash
docker-compose up -d
```

5. Initialize the database

The database is empty after startup. Just run the analysis script once – it will automatically create the required tables.

6. Replace the Meilisearch master key in the frontend

Open nginx/search.html and locate the apiKey field. Replace its value with your Meilisearch master key (the same as MEILI_MASTER_KEY in your .env).

7. Verify services

· Visit http://your-ip:4003/search.html – you should see the search page (no data yet).
· Visit http://your-ip:4004/stats – should return a JSON statistic (initially 0).
· Visit http://your-ip:4002/health – should return {"status":"available"}.

📁 Project Structure

```
FrameMind/
├── frame_files/                # extracted frames
├── analysis/                   # core analysis scripts
│   ├── process_video.py        # main CPU version
│   ├── process_video_GPU.py    # GPU‑accelerated version
├── flask_server/               # Flask video service
│   ├── requirements.txt
│   └── video_server.py
├── nginx/                      # Nginx configuration
│   ├── search.html             # search frontend
│   ├── bulma.min.css
│   ├── index.min.js            # Meilisearch client
│   └── default.conf
├── data/                       # persistent data
│   ├── meilisearch
│   └── mariadb
├── docker-compose.yml
├── .env.example
└── README.md
```

🧩 Core Workflow

1. Scan videos: The script walks through the configured folders, identifying new videos using the processed_videos table.
2. Dynamic frame extraction: Based on scene changes, it determines sampling points and picks the sharpest frame as thumbnail.
3. AI analysis: Sends the extracted frames to Gemini, which returns structured event descriptions.
4. Store metadata: Events, thumbnail paths, embeddings, etc. are stored in MariaDB.
5. Sync index: Data is synchronized to Meilisearch for front‑end searching.
6. Front‑end search: search.html provides multi‑criteria filtering and semantic search.

🧪 Running the Analysis Script (Core Step)

It is recommended to run the analysis script on a powerful machine (e.g., a laptop with GPU) and let the NAS handle the front‑end services.

On a powerful machine (CPU/GPU optional)

1. Install dependencies (preferably in a virtual environment):
   ```bash
   cd analysis
   pip install -r requirements.txt
   ```
   requirements.txt includes:
   ```
   pymysql
   openai
   opencv-python-headless
   meilisearch
   numpy
   sentence-transformers
   ```
2. Configure environment variables (also use a .env file), focusing on:
   · MYSQL_HOST: IP of your NAS (e.g., 192.168.1.4)
   · MYSQL_PORT: 3307 (the mapped port)
   · MYSQL_USER, MYSQL_PASSWORD, etc.
   · VIDEO_ROOT_HOST: video root path (e.g., \\192.168.1.4\sharetome or mounted drive)
   · FRAME_ROOT_HOST: frames directory (e.g., \\192.168.1.4\person\Docer\video_analysis\frame_files)
3. Run the script (CPU version):
   ```bash
   python process_video.py
   ```
   Or the GPU version:
   ```bash
   python process_video_GPU.py
   ```
4. The script will automatically scan the folders listed in VIDEO_FOLDERS and process each video.

⚠️ Frequently Asked Questions

Q1: Which variables in .env must be modified?
All variables marked “must modify” – database passwords, Meilisearch master key, all path variables (VIDEO_ROOT_HOST, FRAME_ROOT_HOST), and Gemini API key. Others (like ports) can stay default.

Q2: How to get a Gemini API key?

1. Go to Google AI Studio.
2. Sign in with your Google account.
3. Click “Get API key” in the left menu.
4. Create a new key and copy it.

Q3: What if I want to use a different AI model?
Modify the analyze_video_with_frames function in analysis/process_video.py to adapt to your SDK. Also update BASE_URL and API_KEY environment variables accordingly.

Q4: Why is the Nginx port 4003? Can I change it?
Yes. If you change the port mapping in docker-compose.yml, remember that /stats and /play are relative paths in the frontend, so they don’t need adjustment.

Q5: The database is empty after starting containers – how to create tables?
Run the analysis script once – it calls init_database automatically.

Q6: Frame extraction is slow – how to speed up?

· Use the GPU version (process_video_GPU.py), which requires CUDA and appropriate drivers.
· If still slow, the video files might be on a network share; copying them to local storage can help.

Q7: Can I run the analysis script inside a container?
Uncomment the video-analyzer service in docker-compose.yml and write a Dockerfile for analysis/. Note that GPU access inside a container requires nvidia-docker setup.

Q8: How to backup data?

· Database: back up the data/mariadb directory.
· Frames: back up the frames directory.
· Search index: back up data/meilisearch.
  Regularly copy these to a safe location.

Q9: What happens if two devices try to process the same video simultaneously?
It may cause permission conflicts and errors. Currently, we recommend a “one device extracts frames, another runs analysis” workflow (sequential). If there is strong demand, we may explore concurrent processing in future versions.

🤝 Contributing & Feedback

We welcome all forms of contribution! If you encounter issues or have suggestions, you can:

· Open an Issue: Describe the problem or idea in the “Issues” section of the repository. Issues are the main channel for discussing features and reporting bugs.
· Submit a Pull Request: If you fixed a bug or added a feature, feel free to open a PR. Please discuss larger changes via an issue first to avoid duplicated effort.

Both Gitee and GitHub provide default issue/PR templates – you can simply fill them in. No strict formatting is required, but a clear description helps.

📄 License

This project is licensed under the MIT License. Third‑party components (MariaDB, Meilisearch, Flask, etc.) are governed by their own licenses. A list of these components and their licenses can be found in THIRD-PARTY-LICENSES.md.

---

If this project helps you, please give it a ⭐ on GitHub or Gitee!

