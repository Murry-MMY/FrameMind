#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Flask 视频播放服务
提供视频流、统计信息和播放页面
"""

import os
import json
import pymysql
import meilisearch
from flask import Flask, request, send_file, abort, jsonify
from flask_cors import CORS
from datetime import datetime, timedelta
from pathlib import Path

# ========== 从环境变量读取配置 ==========
# 视频根目录（容器内路径）
VIDEO_ROOT = os.getenv('VIDEO_ROOT', '/videos')
# 抽帧根目录（容器内路径）
FRAME_ROOT = os.getenv('FRAME_ROOT', '/frames')
# Flask 服务端口
FLASK_PORT = int(os.getenv('FLASK_PORT', 5000))

# 数据库配置
MYSQL_CONFIG = {
    'host': os.getenv('MYSQL_HOST', 'v-mariadb'),
    'port': int(os.getenv('MYSQL_PORT', 3306)),
    'user': os.getenv('MYSQL_USER', 'streamlit'),
    'password': os.getenv('MYSQL_PASSWORD', ''),
    'database': os.getenv('MYSQL_DATABASE', 'video_analysis'),
    'charset': 'utf8mb4'
}

# Meilisearch 配置
MEILISEARCH_URL = os.getenv('MEILISEARCH_URL', 'http://v-meilisearch:7700')
MEILISEARCH_KEY = os.getenv('MEILISEARCH_KEY', '')
# =====================================

app = Flask(__name__)
CORS(app)  # 允许跨域访问


def safe_join(root, path):
    """安全地拼接路径，防止路径穿越"""
    full = os.path.normpath(os.path.join(root, path.lstrip('/')))
    if not full.startswith(root):
        return None
    return full


def get_db_connection():
    """获取数据库连接"""
    return pymysql.connect(**MYSQL_CONFIG)


# ========== 路由定义 ==========

@app.route('/play')
def play():
    """视频播放页面"""
    path = request.args.get('path', '')
    t = request.args.get('t', 0, type=float)

    filename = os.path.basename(path) if path else ''

    video_path = safe_join(VIDEO_ROOT, path)
    if not video_path or not os.path.isfile(video_path):
        abort(404, description="Video not found")

    # 查询拍摄日期
    shoot_date = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute("SELECT DISTINCT shoot_date FROM video_events WHERE video_relpath = %s LIMIT 1", (path,))
            row = cursor.fetchone()
            if row:
                shoot_date = row[0].strftime('%Y-%m-%d') if row[0] else None
        conn.close()
    except Exception as e:
        print(f"获取拍摄日期失败: {e}")

    # 生成当天视频按钮（如果有日期）
    day_button_html = ''
    if shoot_date:
        day_button_html = f'<button id="day-button" onclick="location.href=\'/search.html?date={shoot_date}\'">显示当天视频</button>'

    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>播放视频</title>
        <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
        <style>
            body, html {{
                margin: 0;
                padding: 0;
                width: 100%;
                height: 100%;
                background: #000;
                overflow: hidden;
            }}
            #video-container {{
                position: relative;
                width: 100%;
                height: 100%;
                background: #000;
            }}
            video {{
                width: 100%;
                height: 100%;
                object-fit: cover;
                display: block;
            }}
            #copy-button {{
                position: absolute;
                top: 15px;
                left: 15px;
                z-index: 9999;
                padding: 6px 14px;
                background-color: rgba(0, 0, 0, 0.3);
                border: 1px solid rgba(255, 255, 255, 0.2);
                color: white;
                border-radius: 30px;
                font-size: 14px;
                font-weight: 400;
                cursor: pointer;
                backdrop-filter: blur(8px);
                -webkit-backdrop-filter: blur(8px);
                text-shadow: 0 1px 2px rgba(0,0,0,0.5);
                min-width: 44px;
                min-height: 38px;
                display: flex;
                align-items: center;
                justify-content: center;
                line-height: 1;
                -webkit-tap-highlight-color: transparent;
                user-select: none;
                outline: none;
                transition: background-color 0.2s, border-color 0.2s;
            }}
            #copy-button:hover {{
                background-color: rgba(0, 0, 0, 0.5);
                border-color: rgba(255, 255, 255, 0.4);
            }}
            #copy-button:active {{
                transform: scale(0.97);
            }}
            #copy-message {{
                position: absolute;
                top: 15px;
                right: 15px;
                z-index: 9999;
                padding: 8px 16px;
                background-color: rgba(0,0,0,0.8);
                color: #4CAF50;
                border-radius: 20px;
                font-size: 14px;
                visibility: hidden;
                backdrop-filter: blur(4px);
                -webkit-backdrop-filter: blur(4px);
            }}
            #day-button {{
                position: absolute;
                top: 15px;
                right: 15px;
                z-index: 9999;
                padding: 6px 14px;
                background-color: rgba(0, 0, 0, 0.3);
                border: 1px solid rgba(255, 255, 255, 0.2);
                color: white;
                border-radius: 30px;
                font-size: 14px;
                font-weight: 400;
                cursor: pointer;
                backdrop-filter: blur(8px);
                -webkit-backdrop-filter: blur(8px);
                text-shadow: 0 1px 2px rgba(0,0,0,0.5);
                min-width: 44px;
                min-height: 38px;
                display: flex;
                align-items: center;
                justify-content: center;
                line-height: 1;
                -webkit-tap-highlight-color: transparent;
                user-select: none;
                outline: none;
                transition: background-color 0.2s, border-color 0.2s;
            }}
            #day-button:hover {{
                background-color: rgba(0, 0, 0, 0.5);
                border-color: rgba(255, 255, 255, 0.4);
            }}
        </style>
    </head>
    <body>
        <div id="video-container">
            <video id="video" src="/video?path={path}" controls autoplay playsinline oncontextmenu="return false;"></video>
            <button id="copy-button" aria-label="复制文件名">复制文件名</button>
            {day_button_html}
            <div id="copy-message">✓ 已复制</div>
        </div>
        <script>
            var video = document.getElementById('video');
            video.addEventListener('loadedmetadata', function() {{
                this.currentTime = {t};
            }});

            document.getElementById('copy-button').addEventListener('click', function(event) {{
                event.preventDefault();
                var filename = {repr(filename)};
                console.log('尝试复制文件名:', filename);

                function copyToClipboard(text) {{
                    if (navigator.clipboard && navigator.clipboard.writeText) {{
                        navigator.clipboard.writeText(text).then(function() {{
                            console.log('复制成功');
                            showCopyMessage();
                        }}).catch(function(err) {{
                            console.error('Clipboard API 复制失败:', err);
                            fallbackCopy(text);
                        }});
                    }} else {{
                        fallbackCopy(text);
                    }}
                }}

                function fallbackCopy(text) {{
                    var textarea = document.createElement('textarea');
                    textarea.value = text;
                    textarea.style.position = 'fixed';
                    textarea.style.opacity = '0';
                    document.body.appendChild(textarea);
                    textarea.select();
                    try {{
                        var successful = document.execCommand('copy');
                        if (successful) {{
                            console.log('备选复制成功');
                            showCopyMessage();
                        }} else {{
                            console.error('备选复制失败');
                            alert('复制失败，请手动复制');
                        }}
                    }} catch (err) {{
                        console.error('备选复制异常:', err);
                        alert('复制失败，请手动复制');
                    }}
                    document.body.removeChild(textarea);
                }}

                function showCopyMessage() {{
                    var msg = document.getElementById('copy-message');
                    msg.style.visibility = 'visible';
                    setTimeout(function() {{ msg.style.visibility = 'hidden'; }}, 2000);
                }}

                copyToClipboard(filename);
            }});
        </script>
    </body>
    </html>
    """
    return html


@app.route('/video')
def video():
    """返回视频流"""
    path = request.args.get('path', '')
    video_path = safe_join(VIDEO_ROOT, path)
    if not video_path or not os.path.isfile(video_path):
        abort(404)
    return send_file(video_path, conditional=True)


@app.route('/stats')
def stats():
    """返回视频统计信息"""
    try:
        # 统计视频总数（递归扫描 VIDEO_ROOT）
        video_extensions = ('.mp4', '.mov', '.avi', '.mkv', '.flv', '.wmv', '.m4v')
        total_videos = 0
        for root, dirs, files in os.walk(VIDEO_ROOT):
            for file in files:
                if file.lower().endswith(video_extensions):
                    total_videos += 1

                # 查询已处理视频数
                conn = get_db_connection()
                with conn.cursor() as cursor:
                    cursor.execute("SELECT COUNT(*) FROM processed_videos")
                    processed = cursor.fetchone()[0] or 0
                    cursor.execute("SELECT MAX(processed_time) FROM processed_videos")
                    last_time = cursor.fetchone()[0]
                conn.close()

                is_processing = False
                last_time_str = '无记录'
                if last_time:
                    now = datetime.now()
                    delta = now - last_time
                    is_processing = delta < timedelta(minutes=30)
                    last_time_str = last_time.strftime('%Y-%m-%d %H:%M')

                return {
                    'processed': processed,
                    'total': total_videos,
                    'last_processed': last_time_str,
                    'is_processing': is_processing
                }
    except Exception as e:
        print(f"统计接口出错: {e}")
        return {'error': str(e)}, 500

    @app.route('/similar')
    def similar():
        """相似视频推荐"""
        video_id = request.args.get('id', type=int)
        limit = int(request.args.get('limit', 20))
        if not video_id:
            return jsonify({'error': 'Missing video id'}), 400

        conn = get_db_connection()
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute("SELECT embedding, shoot_date FROM video_events WHERE id = %s", (video_id,))
            row = cursor.fetchone()
        conn.close()
        if not row or not row['embedding']:
            return jsonify({'error': 'No embedding found'}), 404

        embedding = json.loads(row['embedding'])
        shoot_date = row['shoot_date']

        # 计算日期范围（前后7天）
        start_date = (shoot_date - timedelta(days=7)).strftime('%Y-%m-%d')
        end_date = (shoot_date + timedelta(days=7)).strftime('%Y-%m-%d')

        # 查询 Meilisearch
        client = meilisearch.Client(MEILISEARCH_URL, MEILISEARCH_KEY)
        index = client.index('video_events')
        results = index.search('', {
            'vector': embedding,
            'limit': limit,
            'filter': f'id != {video_id} AND processed = false AND shoot_date BETWEEN "{start_date}" AND "{end_date}"'
        })

        return jsonify(results['hits'])

    @app.route('/mark-processed', methods=['POST'])
    def mark_processed():
        """标记视频为已处理（用于相似视频）"""
        ids = request.args.get('ids') or request.args.get('id')
        if not ids:
            return jsonify({'error': 'No id'}), 400
        id_list = ids.split(',')
        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.executemany("UPDATE video_events SET processed = TRUE WHERE id = %s", [(i,) for i in id_list])
        conn.commit()
        conn.close()
        return jsonify({'status': 'ok'})

    def init_database(conn):
        """初始化数据库表结构"""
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
                        embedding JSON,
                        car_details JSON,
                        rv_details JSON,
                        landscape_details JSON,
                        other_details JSON,
                        raw_response JSON,
                        processed BOOLEAN DEFAULT FALSE,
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

    if __name__ == '__main__':
        # 可选：启动时初始化数据库（但通常由分析脚本负责）
        # 如果希望 Flask 也负责建表，可以取消下面的注释
        # try:
        #     conn = get_db_connection()
        #     init_database(conn)
        #     conn.close()
        # except Exception as e:
        #     print(f"数据库初始化失败: {e}")
        app.run(host='0.0.0.0', port=FLASK_PORT)
