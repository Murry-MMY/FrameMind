#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
视频分析核心脚本（CPU版）
功能：
- 扫描指定视频文件夹
- 动态抽帧（根据场景变化）
- 调用 Gemini API 分析视频内容
- 生成事件并存入数据库
- 同步到 Meilisearch 索引
"""

import os
import sys
import json
import time
import base64
import shutil
import subprocess
import re
import hashlib
import traceback
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import pymysql
import cv2
import numpy as np
import meilisearch
from openai import OpenAI

# ========== 从环境变量读取配置 ==========

# 数据库配置
MYSQL_HOST = os.getenv('MYSQL_HOST', 'v-mariadb')
MYSQL_PORT = int(os.getenv('MYSQL_PORT', 3306))
MYSQL_USER = os.getenv('MYSQL_USER', 'streamlit')
MYSQL_PASSWORD = os.getenv('MYSQL_PASSWORD', '')
MYSQL_DATABASE = os.getenv('MYSQL_DATABASE', 'video_analysis')

# Meilisearch 配置
MEILISEARCH_URL = os.getenv('MEILISEARCH_URL', 'http://v-meilisearch:7700')
MEILISEARCH_KEY = os.getenv('MEILISEARCH_KEY', '')

# AI API 配置
API_KEY = os.getenv('GEMINI_API_KEY', '')
BASE_URL = os.getenv('GEMINI_BASE_URL', 'https://generativelanguage.googleapis.com/v1beta')
MODEL = os.getenv('MODEL', 'gemini-3-flash-preview')

# 路径配置
VIDEO_ROOT_HOST = os.getenv('VIDEO_ROOT_HOST', '')          # 宿主机视频根目录，用于计算相对路径
VIDEO_ROOT_CONTAINER = os.getenv('VIDEO_ROOT_CONTAINER', '/videos')  # 容器内视频根目录
FRAME_ROOT_HOST = os.getenv('FRAME_ROOT_HOST', '')          # 宿主机抽帧根目录
FRAME_ROOT_CONTAINER = os.getenv('FRAME_ROOT_CONTAINER', '/frames')  # 容器内抽帧根目录

# 视频文件夹列表（相对于 VIDEO_ROOT_HOST 的子文件夹，逗号分隔）
VIDEO_FOLDERS_STR = os.getenv('VIDEO_FOLDERS', '')
VIDEO_FOLDERS = [f.strip() for f in VIDEO_FOLDERS_STR.split(',') if f.strip()]

# 抽帧参数
MAX_FRAMES_PER_VIDEO = int(os.getenv('MAX_FRAMES_PER_VIDEO', 30))
MIN_INTERVAL = float(os.getenv('MIN_INTERVAL', 0.5))
MAX_INTERVAL = float(os.getenv('MAX_INTERVAL', 5.0))
THRESHOLD_HIGH = float(os.getenv('THRESHOLD_HIGH', 0.3))
THRESHOLD_MED = float(os.getenv('THRESHOLD_MED', 0.1))

# 仅抽帧模式（调试用）
EXTRACTION_ONLY = int(os.getenv('EXTRACTION_ONLY', 0))

# 扫描间隔（秒）
SCAN_INTERVAL = int(os.getenv('SCAN_INTERVAL', 3600))

# GPU 开关（设置为0可强制使用CPU，调试用）
USE_GPU = int(os.getenv('USE_GPU', 1))

# ========== 其他常量 ==========
VIDEO_EXTENSIONS = ('.mp4', '.mov', '.avi', '.mkv', '.flv', '.wmv', '.m4v')
PROMPT = """你是一位专业的视频内容分析员，请根据提供的多张连续视频画面，将整个视频分解为一系列有意义的事件。

### 事件定义
- 每个事件应代表一个连贯的场景或动作。
- 如果多张画面内容非常相似，应合并为一个事件。
- 当画面内容发生显著变化时，才开启新的事件。
- 禁止出现空事件，或者start=end。如果只有一张图片，那么结束时间应当是起始时间+5秒。

### 关键词建议
请优先使用以下标准词汇（可以超出，但尽量简洁）：
- 场景类型：车内、车外、房车内、房车外、城市街道、高速公路、山路、海边、露营地、服务区、停车场
- 天气：晴天、阴天、雨天、雪天、黄昏、夜晚
- 人物活动：开车、看风景、交谈、吃东西、拍照、睡觉、做饭、用餐、休息
- 情绪：愉快、平静、疲惫、兴奋
- 物体：欧拉好猫、房车、背包、相机、手机

### 输出格式
请严格按以下 JSON Schema 输出，包含一个 events 数组。请务必使用提供的图片时间戳作为事件的起止时间，确保时间准确。每个事件应基于画面内容变化来划分，时间戳应来自对应图片的描述。

{
  "events": [
    {
      "start": 事件开始时间（秒），
      "end": 事件结束时间（秒），
      "thumbnail_time": 推荐缩略图时间点（秒，从抽帧中选择，与description最贴近的帧，或者这一段最具代表性的帧）,
      "scene_type": "car_driving / rv_living / landscape / other",
      "summary": "一句话总结",
      "description": "详细描述",
      "persons": [{"name": "小莹/少俞/未知", "activity": "...", "features": "..."}],
      "location": "地点",
      "weather": "天气",
      "terrain": "地形",
      "atmosphere": "氛围",
      "keywords": ["关键词1", "关键词2"],
      "orientation": "横屏/竖屏",
      // 以下字段根据 scene_type 选择性填写，不适用时设为 null
      "car_details": { ... },
      "rv_details": { ... },
      "landscape_details": { ... },
      "other_details": { ... }
    }
  ]
}

请分析以下提供的多张连续画面：
"""

# ========== 日志函数 ==========
def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)

# ========== 数据库连接 ==========
def get_db_connection():
    return pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DATABASE,
        charset='utf8mb4'
    )

# ========== 辅助函数 ==========
def file_md5(filepath, blocksize=65536):
    hash_md5 = hashlib.md5()
    with open(filepath, 'rb') as f:
        for block in iter(lambda: f.read(blocksize), b''):
            hash_md5.update(block)
    return hash_md5.hexdigest()

def get_video_info(video_path):
    """获取视频时长（秒）、帧率和拍摄日期（优先元数据）"""
    # 时长
    cmd_dur = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of',
               'default=noprint_wrappers=1:nokey=1', video_path]
    dur = float(subprocess.check_output(cmd_dur, universal_newlines=True).strip())

    # 帧率
    cmd_fps = ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-of',
               'default=noprint_wrappers=1:nokey=1',
               '-show_entries', 'stream=r_frame_rate', video_path]
    fps_str = subprocess.check_output(cmd_fps, universal_newlines=True).strip()
    cleaned = re.sub(r'\s+', '', fps_str)
    if '/' in cleaned:
        num, den = map(int, cleaned.split('/'))
    else:
        num = int(cleaned)
        den = 1
    fps = num / den

    # 拍摄日期
    shoot_date = None
    try:
        cmd_date = ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                    '-show_entries', 'format_tags=creation_time', '-of',
                    'default=noprint_wrappers=1:nokey=1', video_path]
        output = subprocess.check_output(cmd_date, universal_newlines=True).strip()
        if output:
            date_part = output.split('T')[0]
            shoot_date = date_part
    except Exception:
        pass

    return dur, fps, shoot_date

def get_scene_scores(video_path, fps, total_frames):
    """获取每一帧的场景分数"""
    cmd = ['ffmpeg', '-i', video_path, '-vf', "select='gte(scene,0)',metadata=print:file=-", '-an', '-f', 'null', '-']
    result = subprocess.run(cmd, capture_output=True)
    stderr = result.stderr.decode('utf-8', errors='ignore')
    scores = []
    for line in stderr.split('\n'):
        if 'lavfi.scene_score' in line:
            try:
                score = float(line.split('=')[-1].strip())
                scores.append(score)
            except:
                continue
    if len(scores) < total_frames:
        scores.extend([0.0] * (total_frames - len(scores)))
    return scores[:total_frames]

def get_interval(score):
    if score >= THRESHOLD_HIGH:
        return MIN_INTERVAL
    elif score >= THRESHOLD_MED:
        return 1.0
    else:
        return MAX_INTERVAL

def frame_sharpness(image_path):
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return 0
    return cv2.Laplacian(img, cv2.CV_64F).var()

def get_video_codec(video_path):
    """获取视频流的编码格式（如 h264, hevc 等）"""
    try:
        cmd = ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
               '-show_entries', 'stream=codec_name', '-of',
               'default=noprint_wrappers=1:nokey=1', video_path]
        codec = subprocess.check_output(cmd, universal_newlines=True).strip()
        return codec
    except Exception as e:
        log(f"获取视频编码失败: {e}，将使用 CPU 解码")
        return None

def dynamic_sample_frames(video_path, output_dir, duration, fps):
    """动态抽帧（GPU加速版）"""
    os.makedirs(output_dir, exist_ok=True)
    video_name = os.path.splitext(os.path.basename(video_path))[0]
    print(f"[DEBUG] 开始处理视频: {video_name}", flush=True)
    print(f"[DEBUG] 视频持续时长: {duration:.2f}s, fps: {fps:.2f}")

    # 获取视频编码，用于选择硬件解码器
    codec = get_video_codec(video_path) if USE_GPU else None
    if codec in ['h264', 'hevc'] and USE_GPU:
        if codec == 'h264':
            decoder = 'h264_cuvid'
        else:
            decoder = 'hevc_cuvid'
        print(f"[DEBUG] 使用硬件解码: {decoder}", flush=True)
    else:
        decoder = None
        print(f"[DEBUG] 使用 CPU 软解", flush=True)

    total_frames = int(duration * fps)
    scores = get_scene_scores(video_path, fps, total_frames)
    print(f"[DEBUG] 共获取 {len(scores)} 帧的场景分数")

    sample_times = []
    t = 0.0
    in_motion = False
    motion_start_time = None
    last_stable_time = -10.0
    MIN_ACCEPTABLE_SHARPNESS = 50.0

    def process_candidate(cand_t):
        import threading
        tid = threading.current_thread().name
        temp_path = os.path.join(output_dir, f"temp_{video_name}_{cand_t:.3f}.jpg")
        cmd = ['ffmpeg']
        if decoder:
            cmd.extend(['-c:v', decoder])
        cmd.extend(['-ss', str(cand_t), '-i', video_path,
                    '-frames:v', '1', '-q:v', '2', '-y', temp_path])
        subprocess.run(cmd, capture_output=True)
        if os.path.exists(temp_path):
            sharp = frame_sharpness(temp_path)
            os.remove(temp_path)
            return cand_t, sharp
        return cand_t, -1

    while t < duration:
        idx = int(t * fps)
        if idx >= len(scores):
            break
        score = scores[idx]

        if score >= THRESHOLD_HIGH:
            if not in_motion:
                in_motion = True
                motion_start_time = t
            t += get_interval(score)
        else:
            if in_motion:
                in_motion = False
                win_start = max(0, motion_start_time - 0.1)
                win_end = min(duration, motion_start_time + 0.1)
                candidate_times = np.linspace(win_start, win_end, num=5)
                best_time = motion_start_time
                best_sharpness = -1
                with ThreadPoolExecutor(max_workers=3) as executor:
                    futures = [executor.submit(process_candidate, ct) for ct in candidate_times]
                    for future in as_completed(futures):
                        cand_t, sharp = future.result()
                        if sharp > best_sharpness:
                            best_sharpness = sharp
                            best_time = cand_t
                sample_times.append(float(best_time))
                last_stable_time = float(best_time)
                t = win_end + 0.2
                continue
            else:
                interval = get_interval(score)
                if t - last_stable_time >= interval - 0.2:
                    test_path = os.path.join(output_dir, f"temp_{video_name}_test_{t:.3f}.jpg")
                    test_cmd = ['ffmpeg']
                    if decoder:
                        test_cmd.extend(['-c:v', decoder])
                    test_cmd.extend(['-ss', str(t), '-i', video_path,
                                     '-frames:v', '1', '-q:v', '2', '-y', test_path])
                    subprocess.run(test_cmd, capture_output=True)
                    test_sharpness = -1
                    if os.path.exists(test_path):
                        test_sharpness = frame_sharpness(test_path)
                        os.remove(test_path)

                    if test_sharpness >= MIN_ACCEPTABLE_SHARPNESS:
                        sample_times.append(float(t))
                        last_stable_time = float(t)
                    else:
                        window = 1.2
                        win_start = max(0, t - window / 2)
                        win_end = min(duration, t + window / 2)
                        candidate_times = np.linspace(win_start, win_end, num=9)
                        best_time = t
                        best_sharpness = test_sharpness
                        with ThreadPoolExecutor(max_workers=3) as executor:
                            futures = [executor.submit(process_candidate, ct) for ct in candidate_times]
                            for future in as_completed(futures):
                                cand_t, sharp = future.result()
                                if sharp > best_sharpness:
                                    best_sharpness = sharp
                                    best_time = cand_t
                        sample_times.append(float(best_time))
                        last_stable_time = float(best_time)
                t += interval
                continue

    # 结尾抖动处理
    END_DETECT_SEC = 3.0
    JITTER_THRESHOLD = 0.7
    end_start = max(0, duration - END_DETECT_SEC)
    start_idx = int(end_start * fps)
    end_idx = len(scores) - 1
    last_stable_time_end = None
    for i in range(end_idx, start_idx, -1):
        if i < len(scores) and scores[i] <= JITTER_THRESHOLD:
            last_stable_time_end = i / fps
            break
    if last_stable_time_end is None:
        last_stable_time_end = end_start
    if not any(abs(t - last_stable_time_end) < 0.5 for t in sample_times):
        sample_times.append(float(last_stable_time_end))

    sample_times = sorted(set(sample_times))
    if len(sample_times) > MAX_FRAMES_PER_VIDEO:
        indices = np.linspace(0, len(sample_times)-1, MAX_FRAMES_PER_VIDEO, dtype=int)
        sample_times = [sample_times[i] for i in indices]

    # 最终帧抽取
    frame_paths = []
    for i, t in enumerate(sample_times):
        out_path = os.path.join(output_dir, f"{video_name}_{t:.3f}.jpg")
        cmd = ['ffmpeg']
        if decoder:
            cmd.extend(['-c:v', decoder])
        cmd.extend(['-ss', str(t), '-i', video_path, '-frames:v', '1', '-q:v', '2', '-y', out_path])
        subprocess.run(cmd, capture_output=True)
        if os.path.exists(out_path):
            frame_paths.append(out_path)
    return frame_paths

# ========== AI 分析相关 ==========
def analyze_video_with_frames(frame_paths, client):
    """发送图片给AI，返回分析结果"""
    content = [{"type": "text", "text": PROMPT}]
    MAX_IMAGE_DIM = 1024
    JPEG_QUALITY = 85

    for fp in frame_paths:
        basename = os.path.basename(fp)
        try:
            time_str = basename.split('_')[-1].replace('.jpg', '')
            t = float(time_str)
        except:
            t = 0.0

        img = cv2.imread(fp)
        if img is None:
            continue
        h, w = img.shape[:2]
        if max(h, w) > MAX_IMAGE_DIM:
            scale = MAX_IMAGE_DIM / max(h, w)
            new_w = int(w * scale)
            new_h = int(h * scale)
            img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
        encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY]
        _, buffer = cv2.imencode('.jpg', img, encode_param)
        b64 = base64.b64encode(buffer).decode()
        content.append({"type": "text", "text": f"这是视频在 {t:.3f} 秒的画面："})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})

    response = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": content}],
        response_format={"type": "json_object"}
    )
    return json.loads(response.choices[0].message.content)

def parse_events(api_result, video_name, shoot_date, video_relpath):
    """解析AI返回的事件"""
    events = []
    events_data = None
    if isinstance(api_result, list):
        if len(api_result) == 1 and isinstance(api_result[0], dict) and 'events' in api_result[0]:
            events_data = api_result[0].get('events')
        else:
            events_data = api_result
    elif isinstance(api_result, dict):
        events_data = api_result.get('events')
    else:
        return events

    if not events_data:
        return events

    for evt in events_data:
        start_sec = evt.get('start', 0)
        end_sec = evt.get('end', 0)
        if start_sec >= end_sec:
            continue
        thumb_time = evt.get('thumbnail_time', start_sec)
        event = {
            'video_name': video_name,
            'start_sec': start_sec,
            'end_sec': end_sec,
            'thumbnail_time': thumb_time,
            'scene_type': evt.get('scene_type'),
            'summary': evt.get('summary'),
            'description': evt.get('description'),
            'persons': json.dumps(evt.get('persons', []), ensure_ascii=False),
            'location': evt.get('location'),
            'weather': evt.get('weather'),
            'terrain': evt.get('terrain'),
            'atmosphere': evt.get('atmosphere'),
            'keywords': ','.join(evt.get('keywords', [])),
            'orientation': evt.get('orientation'),
            'shoot_date': shoot_date,
            'thumbnail': None,
            'car_details': json.dumps(evt.get('car_details'), ensure_ascii=False),
            'rv_details': json.dumps(evt.get('rv_details'), ensure_ascii=False),
            'landscape_details': json.dumps(evt.get('landscape_details'), ensure_ascii=False),
            'other_details': json.dumps(evt.get('other_details'), ensure_ascii=False),
            'raw_response': json.dumps(api_result),
            'video_relpath': video_relpath,
        }
        events.append(event)
    return events

def insert_events(conn, events):
    ids = []
    with conn.cursor() as cursor:
        sql = """
            INSERT INTO video_events
            (video_name, start_sec, end_sec, scene_type, summary, description,
             persons, location, weather, terrain, atmosphere, keywords, orientation,
             shoot_date, video_relpath, thumbnail,
             car_details, rv_details, landscape_details, other_details, raw_response)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        for evt in events:
            cursor.execute(sql, (
                evt['video_name'], evt['start_sec'], evt['end_sec'], evt['scene_type'],
                evt['summary'], evt['description'], evt['persons'], evt['location'],
                evt['weather'], evt['terrain'], evt['atmosphere'], evt['keywords'],
                evt['orientation'], evt['shoot_date'], evt['video_relpath'], evt['thumbnail'],
                evt['car_details'], evt['rv_details'],
                evt['landscape_details'], evt['other_details'], evt['raw_response']
            ))
            ids.append(cursor.lastrowid)
    conn.commit()
    return ids

# ========== 数据库与文件状态管理 ==========
def init_database(conn):
    with conn.cursor() as cursor:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS video_events (
                id INT AUTO_INCREMENT PRIMARY KEY,
                video_name VARCHAR(255) NOT NULL,
                start_sec FLOAT NOT NULL,
                end_sec FLOAT NOT NULL,
                scene_type VARCHAR(20),
                summary TEXT,
                description TEXT,
                persons JSON,
                location VARCHAR(100),
                weather VARCHAR(20),
                terrain VARCHAR(20),
                atmosphere VARCHAR(20),
                keywords TEXT,
                orientation ENUM('横屏', '竖屏'),
                shoot_date DATE,
                video_relpath VARCHAR(500),
                thumbnail VARCHAR(255),
                car_details JSON,
                rv_details JSON,
                landscape_details JSON,
                other_details JSON,
                raw_response JSON,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_video_name (video_name),
                INDEX idx_start (start_sec),
                INDEX idx_video_relpath (video_relpath),
                FULLTEXT INDEX ft_summary (summary),
                FULLTEXT INDEX ft_keywords (keywords)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS processed_videos (
                id INT AUTO_INCREMENT PRIMARY KEY,
                video_path VARCHAR(500) NOT NULL UNIQUE,
                file_size BIGINT,
                modified_time DATETIME,
                processed_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    conn.commit()

def is_video_processed(conn, video_relpath, file_size, modified_time):
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM processed_videos WHERE video_path = %s AND file_size = %s",
            (video_relpath, file_size)
        )
        return cursor.fetchone() is not None

def mark_video_processed(conn, video_relpath, file_size, modified_time):
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO processed_videos (video_path, file_size, modified_time) VALUES (%s, %s, %s) "
            "ON DUPLICATE KEY UPDATE file_size = VALUES(file_size), modified_time = VALUES(modified_time), processed_time = CURRENT_TIMESTAMP",
            (video_relpath, file_size, modified_time)
        )
    conn.commit()

def is_frame_folder_done(frame_folder):
    done_file = os.path.join(frame_folder, '.done')
    if os.path.exists(done_file):
        try:
            with open(done_file, 'r') as f:
                content = f.read().strip()
            if 'delete=1' in content:
                return False
            return True
        except:
            return False
    return False

def mark_frame_folder_done(frame_folder, deleted=False):
    done_file = os.path.join(frame_folder, '.done')
    try:
        with open(done_file, 'w') as f:
            f.write('delete=1' if deleted else 'done')
    except Exception as e:
        print(f"[WARN] 无法写入 .done 文件 {done_file}: {e}")

def get_final_frame_paths(frame_folder):
    frame_paths = []
    for f in sorted(os.listdir(frame_folder)):
        if f.startswith('.') or f.startswith('temp_') or f == '.done':
            continue
        if f.endswith('.jpg'):
            frame_paths.append(os.path.join(frame_folder, f))
    return frame_paths

def get_frame_folder(video_relpath, base_dir):
    basename = os.path.splitext(os.path.basename(video_relpath))[0]
    basename = re.sub(r'[^\w\-_]', '_', basename)
    if len(basename) > 100:
        basename = basename[:100]
    hash_obj = hashlib.md5(video_relpath.encode('utf-8'))
    hash_part = hash_obj.hexdigest()[:4]
    folder_name = f"{basename}_{hash_part}"
    return os.path.join(base_dir, folder_name)

def sync_to_meilisearch(conn, new_events=None):
    client = meilisearch.Client(MEILISEARCH_URL, MEILISEARCH_KEY)
    index_name = 'video_events'
    index = client.index(index_name)

    if new_events is None:
        # 全量同步
        try:
            client.delete_index(index_name)
        except meilisearch.errors.MeiliSearchApiError as e:
            if e.code != 'index_not_found':
                raise
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute("SELECT * FROM video_events")
            rows = cursor.fetchall()
        documents = []
        for row in rows:
            embedding_str = row.get('embedding')
            embedding_data = json.loads(embedding_str) if embedding_str else None
            keywords = row['keywords']
            keywords_list = keywords.split(',') if keywords else []
            doc = {
                'id': str(row['id']),
                'video_name': row['video_name'] or '',
                'start_sec': row['start_sec'] or 0,
                'end_sec': row['end_sec'] or 0,
                'scene_type': row['scene_type'] or '',
                'summary': row['summary'] or '',
                'description': row['description'] or '',
                'persons': row['persons'] or '[]',
                'location': row['location'] or '',
                'weather': row['weather'] or '',
                'terrain': row['terrain'] or '',
                'atmosphere': row['atmosphere'] or '',
                'keywords': keywords_list,
                'orientation': row['orientation'] or '',
                'shoot_date': row['shoot_date'].strftime('%Y-%m-%d') if row['shoot_date'] else None,
                'thumbnail': row['thumbnail'] or '',
                'car_details': row['car_details'] or '{}',
                'rv_details': row['rv_details'] or '{}',
                'landscape_details': row['landscape_details'] or '{}',
                'other_details': row['other_details'] or '{}',
                'video_relpath': row['video_relpath'] or '',
                '_vectors': {
                    'default': embedding_data
                }
            }
            documents.append(doc)
        # 设置索引配置
        index.update_filterable_attributes(['shoot_date', 'scene_type'])
        index.update_sortable_attributes(['shoot_date'])
        index.update_settings({
            'embedders': {
                'default': {
                    'source': 'userProvided',
                    'dimensions': 384
                }
            }
        })
        batch_size = 100
        for i in range(0, len(documents), batch_size):
            index.add_documents(documents[i:i+batch_size])
        log(f"全量同步完成，共 {len(documents)} 条")
        return

    # 增量同步
    if not new_events:
        log("[sync_to_meilisearch] 增量同步：无新事件")
        return

    # 获取 Meilisearch 当前文档数
    try:
        stats = index.get_stats()
        if hasattr(stats, 'number_of_documents'):
            ms_count = stats.number_of_documents
        else:
            ms_count = stats.get('numberOfDocuments', 0)
    except Exception as e:
        log(f"[sync_to_meilisearch] 获取 Meilisearch 统计失败: {e}")
        traceback.print_exc()
        log("将执行全量同步")
        sync_to_meilisearch(conn, new_events=None)
        return

    # 获取数据库总数
    with conn.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM video_events")
        db_count = cursor.fetchone()[0]

    # 如果文档数不一致，回退全量同步
    if ms_count != (db_count - len(new_events)):
        log(f"文档数量不一致 (Meilisearch={ms_count}, 应得={db_count - len(new_events)})，执行全量同步")
        sync_to_meilisearch(conn, new_events=None)
        return

    # 构建增量文档
    documents = []
    for evt in new_events:
        try:
            # evt 中应包含 embedding 字段（列表）或 embedding_json 字符串
            embedding_data = evt.get('embedding')
            if isinstance(embedding_data, str):
                try:
                    embedding_data = json.loads(embedding_data)
                except:
                    embedding_data = None
            elif embedding_data is None and 'embedding_json' in evt:
                # 兼容旧版本
                embedding_data = evt.get('embedding_json')
                if isinstance(embedding_data, str):
                    try:
                        embedding_data = json.loads(embedding_data)
                    except:
                        embedding_data = None

            keywords = evt.get('keywords', '')
            keywords_list = keywords.split(',') if keywords else []

            doc = {
                'id': str(evt['id']),
                'video_name': evt.get('video_name', ''),
                'start_sec': evt.get('start_sec', 0),
                'end_sec': evt.get('end_sec', 0),
                'scene_type': evt.get('scene_type', ''),
                'summary': evt.get('summary', ''),
                'description': evt.get('description', ''),
                'persons': evt.get('persons', '[]'),
                'location': evt.get('location', ''),
                'weather': evt.get('weather', ''),
                'terrain': evt.get('terrain', ''),
                'atmosphere': evt.get('atmosphere', ''),
                'keywords': keywords_list,
                'orientation': evt.get('orientation', ''),
                'shoot_date': evt.get('shoot_date'),
                'thumbnail': evt.get('thumbnail', ''),
                'car_details': evt.get('car_details', '{}'),
                'rv_details': evt.get('rv_details', '{}'),
                'landscape_details': evt.get('landscape_details', '{}'),
                'other_details': evt.get('other_details', '{}'),
                'video_relpath': evt.get('video_relpath', ''),
                '_vectors': {
                    'default': embedding_data
                }
            }
        except Exception as e:
            log(f"[sync_to_meilisearch] 构造文档时出错: {e}")
            traceback.print_exc()
            continue
        documents.append(doc)

    if documents:
        try:
            task = index.add_documents(documents)
            log(f"增量同步完成，新增 {len(documents)} 条，任务ID: {task.task_uid}")
        except Exception as e:
            log(f"[sync_to_meilisearch] 增量同步失败: {e}")
            traceback.print_exc()
    else:
        log("增量同步：无有效文档")

# ========== 视频处理主函数 ==========
def process_video(video_path, conn):
    # 计算相对路径
    try:
        video_relpath = os.path.relpath(video_path, VIDEO_ROOT_HOST)
        video_relpath = video_relpath.replace('\\', '/')
        video_relpath = ''.join(c for c in video_relpath if c >= ' ' or c in '/')
    except ValueError:
        video_relpath = os.path.basename(video_path)
        log(f"[WARN] 视频不在根目录下，使用文件名作为相对路径: {video_relpath}")

    video_name = os.path.basename(video_path)
    stat = os.stat(video_path)
    file_size = stat.st_size
    modified_time = datetime.fromtimestamp(stat.st_mtime)
    shoot_date = modified_time.strftime('%Y-%m-%d')

    # 检查是否已处理
    if is_video_processed(conn, video_relpath, file_size, modified_time):
        return True, "skip_db"

    # 获取视频信息（时长、fps、元数据拍摄日期）
    duration, fps, meta_shoot_date = get_video_info(video_path)
    if meta_shoot_date:
        shoot_date = meta_shoot_date

    # 抽帧文件夹
    frame_folder = get_frame_folder(video_relpath, FRAME_ROOT_HOST)
    os.makedirs(FRAME_ROOT_HOST, exist_ok=True)

    # 检查是否已有完整抽帧结果
    if os.path.exists(frame_folder) and is_frame_folder_done(frame_folder):
        frame_paths = get_final_frame_paths(frame_folder)
        if not frame_paths:
            shutil.rmtree(frame_folder)
            os.makedirs(frame_folder, exist_ok=True)
        else:
            pass  # 直接使用现有帧
    else:
        if os.path.exists(frame_folder):
            shutil.rmtree(frame_folder)
        os.makedirs(frame_folder, exist_ok=True)
        frame_paths = dynamic_sample_frames(video_path, frame_folder, duration, fps)
        if not frame_paths:
            return False, "无帧"
        mark_frame_folder_done(frame_folder)

    if EXTRACTION_ONLY:
        return True, 'debug'

    # 调用AI
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    max_retries = 3
    retry_delay = 5
    events = None
    for attempt in range(1, max_retries+1):
        try:
            result = analyze_video_with_frames(frame_paths, client)
            events = parse_events(result, video_name, shoot_date, video_relpath)
            if events:
                break
            else:
                log(f"[WARN] 尝试 {attempt}: 解析事件为空")
                if attempt < max_retries:
                    time.sleep(retry_delay)
        except Exception as e:
            log(f"API调用失败 (尝试 {attempt}): {e}")
            if attempt < max_retries:
                time.sleep(retry_delay)
    else:
        return False, f"API分析失败（重试{max_retries}次）"

    # 生成缩略图路径
    if events and frame_paths:
        time_to_path = {}
        base_name = os.path.splitext(video_name)[0]
        pattern = re.compile(rf'{re.escape(base_name)}_([\d.]+)\.jpg$')
        for fp in frame_paths:
            fname = os.path.basename(fp)
            match = pattern.search(fname)
            if match:
                t = float(match.group(1))
                time_to_path[t] = fp
        if time_to_path:
            folder_name = os.path.basename(frame_folder)
            for evt in events:
                target = evt['thumbnail_time']
                closest_t = min(time_to_path.keys(), key=lambda x: abs(x - target))
                closest_fp = time_to_path[closest_t]
                rel_path = os.path.relpath(closest_fp, FRAME_ROOT_HOST).replace('\\', '/')
                evt['thumbnail'] = rel_path

    # 插入数据库
    inserted_ids = insert_events(conn, events)
    for i, evt in enumerate(events):
        evt['id'] = inserted_ids[i]
    mark_video_processed(conn, video_relpath, file_size, modified_time)
    log(f"已插入 {len(events)} 个事件")

    # 同步到 Meilisearch（增量）
    sync_to_meilisearch(conn, new_events=events)

    # 清理未使用的缩略图
    used_thumbnails = set()
    for evt in events:
        if evt.get('thumbnail'):
            abs_thumb = os.path.join(FRAME_ROOT_HOST, evt['thumbnail'].replace('/', os.sep))
            used_thumbnails.add(os.path.normpath(abs_thumb))
    deleted = False
    for fp in frame_paths:
        if os.path.normpath(fp) not in used_thumbnails:
            try:
                os.remove(fp)
                deleted = True
            except Exception as e:
                log(f"[CLEAN] 删除失败 {fp}: {e}")
    if deleted:
        mark_frame_folder_done(frame_folder, deleted=True)

    return True, "success"

# ========== 扫描主循环 ==========
def scan_and_process(conn):
    # 收集所有视频文件
    all_videos = []
    for folder in VIDEO_FOLDERS:
        folder_path = os.path.join(VIDEO_ROOT_HOST, folder)
        if not os.path.isdir(folder_path):
            log(f"警告：文件夹不存在 {folder_path}")
            continue
        for root, dirs, files in os.walk(folder_path):
            for file in files:
                if file.lower().endswith(VIDEO_EXTENSIONS):
                    all_videos.append(os.path.join(root, file))
    total = len(all_videos)
    log(f"总共发现 {total} 个视频文件")

    # 去重
    size_to_paths = {}
    for path in all_videos:
        try:
            size = os.path.getsize(path)
            size_to_paths.setdefault(size, []).append(path)
        except OSError as e:
            log(f"无法获取文件大小 {path}: {e}")
    deleted_count = 0
    for size, paths in size_to_paths.items():
        if len(paths) <= 1:
            continue
        md5_to_paths = {}
        for p in paths:
            try:
                md5 = file_md5(p)
                md5_to_paths.setdefault(md5, []).append(p)
            except Exception as e:
                log(f"计算 MD5 失败 {p}: {e}")
        for md5, same_paths in md5_to_paths.items():
            if len(same_paths) <= 1:
                continue
            same_paths.sort(key=lambda x: len(os.path.basename(x)))
            keep = same_paths[0]
            to_delete = same_paths[1:]
            for d in to_delete:
                try:
                    os.remove(d)
                    log(f"删除重复视频: {d} (保留: {keep})")
                    deleted_count += 1
                except Exception as e:
                    log(f"删除文件失败 {d}: {e}")
    if deleted_count > 0:
        log(f"共删除 {deleted_count} 个重复视频文件")
    all_videos = [p for p in all_videos if os.path.exists(p)]
    total = len(all_videos)

    skipped = 0
    processed = 0
    failed = 0

    for i, video_path in enumerate(all_videos, 1):
        log(f"[{i}/{total}] 处理: {os.path.basename(video_path)}")
        try:
            success, reason = process_video(video_path, conn)
            if success:
                if reason == "skip":
                    skipped += 1
                else:
                    processed += 1
            else:
                failed += 1
                log(f"处理失败: {reason}")
                # 继续处理下一个，不退出
                continue
        except Exception as e:
            failed += 1
            log(f"处理过程抛出异常: {e}")
            traceback.print_exc()
            continue

    log(f"本轮统计：总计 {total}，跳过 {skipped}，成功 {processed}，失败 {failed}")

def main():
    log("视频分析脚本启动")
    log(f"监控文件夹: {VIDEO_FOLDERS}")
    log(f"扫描间隔: {SCAN_INTERVAL} 秒")

    conn = get_db_connection()
    init_database(conn)
    conn.close()

    while True:
        try:
            conn = get_db_connection()
            scan_and_process(conn)
            conn.close()
        except Exception as e:
            log(f"扫描过程中出现未捕获的异常: {e}")
            traceback.print_exc()
            # 不退出，等待下次扫描
        log(f"等待 {SCAN_INTERVAL} 秒后下一次扫描...")
        time.sleep(SCAN_INTERVAL)

if __name__ == "__main__":
    main()







