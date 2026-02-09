"""
Flask 主程序
提供 Web 界面和 API 端点，管理视频生成任务
剧本从本地 对话剧本.json 文件读取
API Key 默认从 .env 读取
"""

import os
import json
import uuid
import threading
from pathlib import Path

from flask import Flask, render_template, request, jsonify, send_file
from dotenv import load_dotenv

from tts_minimax import MiniMaxTTS
from video_maker import generate_video

# 加载 .env 配置
load_dotenv()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 最大 50MB 上传

# 项目目录
BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "output"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

# 本地剧本文件路径
SCRIPT_FILE = BASE_DIR / "对话剧本.json"

# 从 .env 读取默认 API 配置
DEFAULT_API_KEY = os.getenv("MINIMAX_API_KEY", "")
DEFAULT_GROUP_ID = os.getenv("MINIMAX_GROUP_ID", "")

# 任务状态存储 (内存中)
tasks = {}

# 允许的图片扩展名
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

# 需要上传的 5 张图片
REQUIRED_FILES = {
    "char_a_closed": "A角闭嘴抠图",
    "char_a_open": "A角张嘴抠图",
    "char_b_closed": "B角闭嘴抠图",
    "char_b_open": "B角张嘴抠图",
    "background": "背景图",
}


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def load_local_script():
    """加载本地剧本文件"""
    if not SCRIPT_FILE.exists():
        return None, "剧本文件不存在: 对话剧本.json"
    try:
        with open(SCRIPT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        dialogues = data.get("dialogues", [])
        if not dialogues:
            return None, "剧本中没有对话内容"
        return data, None
    except json.JSONDecodeError as e:
        return None, f"剧本 JSON 格式错误: {str(e)}"


# ==================== 路由 ====================


@app.route("/")
def index():
    """返回主页面"""
    script_data, error = load_local_script()
    script_info = None
    if script_data:
        dialogues = script_data.get("dialogues", [])
        script_info = {
            "title": script_data.get("title", "未命名"),
            "voice_A": script_data.get("voice_A", "未设置"),
            "voice_B": script_data.get("voice_B", "未设置"),
            "dialogue_count": len(dialogues),
            "preview": dialogues[:5],
        }

    # 检查 .env 中是否已配置 API Key
    has_api_key = bool(DEFAULT_API_KEY and DEFAULT_GROUP_ID)

    return render_template(
        "index.html",
        script_info=script_info,
        script_error=error,
        has_api_key=has_api_key,
    )


@app.route("/api/generate", methods=["POST"])
def api_generate():
    """
    接收素材图片，读取本地剧本，启动视频生成任务

    期望 multipart/form-data:
      - char_a_closed: A角闭嘴抠图
      - char_a_open: A角张嘴抠图
      - char_b_closed: B角闭嘴抠图
      - char_b_open: B角张嘴抠图
      - background: 背景图
    """
    # --- 验证图片上传 ---
    for field, label in REQUIRED_FILES.items():
        if field not in request.files:
            return jsonify({"error": f"缺少文件: {label}"}), 400
        f = request.files[field]
        if f.filename == "":
            return jsonify({"error": f"文件为空: {label}"}), 400
        if not allowed_file(f.filename):
            return jsonify({"error": f"不支持的文件格式: {f.filename}"}), 400

    # --- 读取本地剧本 ---
    script_data, error = load_local_script()
    if error:
        return jsonify({"error": error}), 400

    dialogues = script_data.get("dialogues", [])

    # --- API 密钥：优先用 .env 配置 ---
    api_key = DEFAULT_API_KEY
    group_id = DEFAULT_GROUP_ID

    if not api_key or not group_id:
        return jsonify({"error": "请在 .env 文件中配置 MINIMAX_API_KEY 和 MINIMAX_GROUP_ID"}), 400

    # --- 创建任务 ---
    task_id = str(uuid.uuid4())[:8]
    task_dir = UPLOAD_DIR / task_id
    task_dir.mkdir(parents=True, exist_ok=True)
    task_output_dir = OUTPUT_DIR / task_id
    task_output_dir.mkdir(parents=True, exist_ok=True)

    # 保存上传的文件
    file_paths = {}
    for field in REQUIRED_FILES:
        f = request.files[field]
        ext = f.filename.rsplit(".", 1)[1].lower()
        save_path = task_dir / f"{field}.{ext}"
        f.save(str(save_path))
        file_paths[field] = str(save_path)

    # 初始化任务状态
    # TTS 阶段按分组数估算（通常 ~10 组），视频阶段按对话条数
    estimated_tts_groups = 15  # 初始估计，实际会在进度回调中更新
    tasks[task_id] = {
        "status": "processing",
        "progress": 0,
        "total_steps": estimated_tts_groups + len(dialogues) + 2,
        "message": "任务已创建，正在初始化...",
        "output_path": None,
        "error": None,
    }

    # 在后台线程中执行任务
    thread = threading.Thread(
        target=_process_task,
        args=(task_id, dialogues, script_data, file_paths, api_key, group_id, str(task_output_dir)),
        daemon=True,
    )
    thread.start()

    return jsonify({"task_id": task_id, "message": "任务已创建"})


@app.route("/api/status/<task_id>")
def api_status(task_id):
    """查询任务进度"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({"error": "任务不存在"}), 404

    return jsonify(
        {
            "status": task["status"],
            "progress": task["progress"],
            "total_steps": task["total_steps"],
            "message": task["message"],
            "error": task["error"],
        }
    )


@app.route("/api/download/<task_id>")
def api_download(task_id):
    """下载生成的视频"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({"error": "任务不存在"}), 404
    if task["status"] != "completed":
        return jsonify({"error": "视频尚未生成完成"}), 400
    if not task["output_path"] or not os.path.exists(task["output_path"]):
        return jsonify({"error": "视频文件不存在"}), 404

    return send_file(
        task["output_path"],
        mimetype="video/mp4",
        as_attachment=True,
        download_name=f"dialogue_video_{task_id}.mp4",
    )


# ==================== 后台任务处理 ====================


def _process_task(
    task_id: str,
    dialogues: list,
    script_data: dict,
    file_paths: dict,
    api_key: str,
    group_id: str,
    task_output_dir: str,
):
    """在后台线程中执行视频生成任务"""
    task = tasks[task_id]
    total_dialogues = len(dialogues)

    try:
        # ======== 阶段 1：批量生成 TTS 音频 ========
        task["message"] = "正在生成语音（批量合成模式）..."
        tts_client = MiniMaxTTS(api_key=api_key, group_id=group_id)

        voice_a = script_data.get("voice_A", "male-qn-qingse")
        voice_b = script_data.get("voice_B", "female-shaonv")
        audio_dir = os.path.join(task_output_dir, "audio")

        def tts_progress(current, total, message):
            task["progress"] = current
            task["total_steps"] = total + total_dialogues + 2
            task["message"] = message

        audio_results = tts_client.synthesize_dialogue(
            dialogues=dialogues,
            voice_a=voice_a,
            voice_b=voice_b,
            output_dir=audio_dir,
            progress_callback=tts_progress,
        )

        # 检查是否有音频生成失败
        errors = [r for r in audio_results if r.get("error")]
        if errors:
            error_msgs = [f"{r['role']}角: {r['error']}" for r in errors[:3]]
            task["message"] = f"部分语音生成失败: {'; '.join(error_msgs)}"

        # 将音频信息合并到对话数据
        dialogue_with_audio = []
        for i, dialogue in enumerate(dialogues):
            entry = {
                "role": dialogue["role"],
                "text": dialogue["text"],
                "audio_path": audio_results[i].get("audio_path") if i < len(audio_results) else None,
                "duration": audio_results[i].get("duration", 3.0) if i < len(audio_results) else 3.0,
            }
            dialogue_with_audio.append(entry)

        # ======== 阶段 2：合成视频 ========
        tts_groups_count = task["progress"]  # TTS 阶段实际完成的步数
        task["message"] = "正在合成视频..."

        output_video_path = os.path.join(task_output_dir, "output.mp4")

        def video_progress(current, total, message):
            task["progress"] = tts_groups_count + current
            task["message"] = message

        generate_video(
            dialogues=dialogue_with_audio,
            background_path=file_paths["background"],
            char_a_closed_path=file_paths["char_a_closed"],
            char_a_open_path=file_paths["char_a_open"],
            char_b_closed_path=file_paths["char_b_closed"],
            char_b_open_path=file_paths["char_b_open"],
            output_path=output_video_path,
            progress_callback=video_progress,
        )

        # ======== 完成 ========
        task["status"] = "completed"
        task["progress"] = task["total_steps"]
        task["message"] = "视频生成完成！"
        task["output_path"] = output_video_path

    except Exception as e:
        task["status"] = "failed"
        task["error"] = str(e)
        task["message"] = f"生成失败: {str(e)}"


# ==================== 启动 ====================

if __name__ == "__main__":
    print(f"\n{'='*50}")
    print(f"  对话视频生成器")
    print(f"  API Key: {'已配置 ✓' if DEFAULT_API_KEY else '未配置 ✗'}")
    print(f"  Group ID: {'已配置 ✓' if DEFAULT_GROUP_ID else '未配置 ✗'}")
    print(f"  剧本文件: {SCRIPT_FILE}")
    print(f"{'='*50}\n")
    app.run(host="0.0.0.0", port=5000, debug=True)
