"""
视频合成模块
使用 moviepy + Pillow 实现角色嘴巴开合动画、运镜、转场效果
"""

import os
import math
import random
import numpy as np
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from moviepy import (
    ImageClip,
    CompositeVideoClip,
    AudioFileClip,
    concatenate_videoclips,
)


# ========== 默认参数 ==========
DEFAULT_VIDEO_SIZE = (1280, 720)
DEFAULT_FPS = 24
MOUTH_FREQUENCY = 5  # 嘴巴开合频率 (Hz)，自然说话约 4-6 Hz
CROSSFADE_DURATION = 0.4  # 转场时长 (秒)
KEN_BURNS_SCALE = 0.03  # Ken Burns 缩放比例 (3%)


def create_rgba_clip(rgba_array: np.ndarray, duration: float) -> ImageClip:
    """
    从 RGBA numpy 数组创建带透明遮罩的 ImageClip
    moviepy 2.x 不自动处理 alpha 通道，需要手动分离 RGB + mask
    """
    rgb = rgba_array[:, :, :3]
    alpha = rgba_array[:, :, 3].astype(np.float64) / 255.0

    clip = ImageClip(rgb).with_duration(duration)
    mask_clip = ImageClip(alpha, is_mask=True).with_duration(duration)
    clip = clip.with_mask(mask_clip)

    return clip


def load_and_resize_image(image_path: str, max_size: tuple = None) -> np.ndarray:
    """加载图片并调整大小，保留透明通道"""
    img = Image.open(image_path).convert("RGBA")
    if max_size:
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
    return np.array(img)


def create_character_position(
    video_size: tuple, char_size: tuple, role: str
) -> tuple:
    """
    计算角色在画面中的位置
    A 角居左下，B 角居右下
    """
    vw, vh = video_size
    cw, ch = char_size

    y = vh - ch - 20

    if role == "A":
        x = int(vw * 0.15) - cw // 2
    else:
        x = int(vw * 0.85) - cw // 2

    x = max(0, min(x, vw - cw))
    y = max(0, min(y, vh - ch))

    return (x, y)


def ensure_same_size(img_closed: np.ndarray, img_open: np.ndarray) -> tuple:
    """
    确保张嘴和闭嘴两张图尺寸一致（以闭嘴图为准）
    返回 (closed_array, open_array)
    """
    h_c, w_c = img_closed.shape[:2]
    h_o, w_o = img_open.shape[:2]

    if (h_c, w_c) != (h_o, w_o):
        # 以闭嘴图尺寸为准，缩放张嘴图
        pil_open = Image.fromarray(img_open)
        pil_open = pil_open.resize((w_c, h_c), Image.Resampling.LANCZOS)
        img_open = np.array(pil_open)

    return img_closed, img_open


def create_mouth_animation_clip(
    img_closed: np.ndarray,
    img_open: np.ndarray,
    duration: float,
    fps: int = DEFAULT_FPS,
    frequency: float = MOUTH_FREQUENCY,
) -> ImageClip:
    """
    创建嘴巴开合动画的视频片段

    原理：用 sin 波控制在闭嘴帧和张嘴帧之间切换
    sin(t) > 0 时张嘴，sin(t) <= 0 时闭嘴

    Args:
        img_closed: 闭嘴 RGBA 图片数组
        img_open: 张嘴 RGBA 图片数组
        duration: 片段时长
        fps: 帧率
        frequency: 开合频率 (Hz)

    Returns:
        带透明遮罩的 ImageClip
    """
    img_closed, img_open = ensure_same_size(img_closed, img_open)

    # 分离 RGB 和 Alpha
    rgb_closed = img_closed[:, :, :3]
    rgb_open = img_open[:, :, :3]
    alpha_closed = img_closed[:, :, 3].astype(np.float64) / 255.0
    alpha_open = img_open[:, :, 3].astype(np.float64) / 255.0

    # 添加随机相位偏移，让每个角色的开合不完全同步
    phase = random.uniform(0, 2 * math.pi)

    def make_frame(t):
        """根据时间返回当前帧（RGB）"""
        # 用 sin 波决定是张嘴还是闭嘴
        val = math.sin(2 * math.pi * frequency * t + phase)
        if val > 0:
            return rgb_open
        else:
            return rgb_closed

    def make_mask_frame(t):
        """根据时间返回当前遮罩帧"""
        val = math.sin(2 * math.pi * frequency * t + phase)
        if val > 0:
            return alpha_open
        else:
            return alpha_closed

    from moviepy import VideoClip

    clip = VideoClip(make_frame, duration=duration)
    mask = VideoClip(make_mask_frame, duration=duration, is_mask=True)
    clip = clip.with_mask(mask)

    return clip


def ken_burns_effect(clip, direction="zoom_in", scale=KEN_BURNS_SCALE):
    """
    Ken Burns 运镜效果：缓慢缩放
    """
    w, h = clip.size
    duration = clip.duration

    def apply_effect(get_frame, t):
        progress = t / duration if duration > 0 else 0
        if direction == "zoom_in":
            current_scale = 1.0 + scale * progress
        else:
            current_scale = 1.0 + scale * (1.0 - progress)

        frame = get_frame(t)
        img = Image.fromarray(frame)

        new_w = int(w / current_scale)
        new_h = int(h / current_scale)
        left = (w - new_w) // 2
        top = (h - new_h) // 2

        cropped = img.crop((left, top, left + new_w, top + new_h))
        resized = cropped.resize((w, h), Image.Resampling.LANCZOS)
        return np.array(resized)

    return clip.transform(apply_effect)


def create_subtitle_frame(
    text: str, video_size: tuple, font_size: int = 32
) -> np.ndarray:
    """创建字幕图层（使用 Pillow 渲染），返回 RGBA 数组"""
    vw, vh = video_size

    img = Image.new("RGBA", (vw, vh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    font = None
    font_paths = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "C:/Windows/Fonts/msyh.ttc",
    ]
    for fp in font_paths:
        if os.path.exists(fp):
            try:
                font = ImageFont.truetype(fp, font_size)
                break
            except Exception:
                continue

    if font is None:
        font = ImageFont.load_default()

    # 每 20 个字符强制换行
    max_chars_per_line = 20
    lines = []
    current_line = ""
    for char in text:
        current_line += char
        if len(current_line) >= max_chars_per_line:
            lines.append(current_line)
            current_line = ""
    if current_line:
        lines.append(current_line)

    line_height = font_size + 6
    total_text_height = len(lines) * line_height
    y_start = vh - total_text_height - 60

    padding = 12
    max_line_width = 0
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        max_line_width = max(max_line_width, bbox[2] - bbox[0])

    bg_x = (vw - max_line_width) // 2
    bg_rect = [
        bg_x - padding,
        y_start - padding,
        bg_x + max_line_width + padding,
        y_start + total_text_height + padding,
    ]
    draw.rounded_rectangle(bg_rect, radius=8, fill=(0, 0, 0, 160))

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font)
        text_w = bbox[2] - bbox[0]
        x = (vw - text_w) // 2
        y = y_start + i * line_height
        draw.text((x, y), line, fill=(255, 255, 255, 255), font=font)

    return np.array(img)


def compose_dialogue_clip(
    background_path: str,
    char_a_closed_path: str,
    char_a_open_path: str,
    char_b_closed_path: str,
    char_b_open_path: str,
    role: str,
    text: str,
    audio_path: str,
    duration: float,
    video_size: tuple = DEFAULT_VIDEO_SIZE,
    fps: int = DEFAULT_FPS,
    ken_burns_direction: str = "zoom_in",
) -> CompositeVideoClip:
    """
    为一句对话合成视频片段

    说话的角色 → 嘴巴开合动画
    不说话的角色 → 静态闭嘴图
    """
    vw, vh = video_size

    # --- 背景层 ---
    bg_img = Image.open(background_path).convert("RGB")
    bg_img = bg_img.resize(video_size, Image.Resampling.LANCZOS)
    bg_clip = ImageClip(np.array(bg_img)).with_duration(duration)

    # 应用 Ken Burns 运镜
    bg_clip = ken_burns_effect(bg_clip, direction=ken_burns_direction)

    # --- 角色尺寸 ---
    char_max_height = int(vh * 0.6)
    char_max_width = int(vw * 0.35)
    char_max_size = (char_max_width, char_max_height)

    # --- A 角 ---
    a_closed_img = load_and_resize_image(char_a_closed_path, max_size=char_max_size)
    a_open_img = load_and_resize_image(char_a_open_path, max_size=char_max_size)
    ca_h, ca_w = a_closed_img.shape[:2]
    a_pos = create_character_position(video_size, (ca_w, ca_h), "A")

    # --- B 角 ---
    b_closed_img = load_and_resize_image(char_b_closed_path, max_size=char_max_size)
    b_open_img = load_and_resize_image(char_b_open_path, max_size=char_max_size)
    cb_h, cb_w = b_closed_img.shape[:2]
    b_pos = create_character_position(video_size, (cb_w, cb_h), "B")

    # --- 创建角色 clip ---
    if role == "A":
        # A 说话 → 嘴巴开合; B 静止闭嘴
        char_a_clip = create_mouth_animation_clip(a_closed_img, a_open_img, duration, fps)
        char_a_clip = char_a_clip.with_position(a_pos)
        char_b_clip = create_rgba_clip(b_closed_img, duration)
        char_b_clip = char_b_clip.with_position(b_pos)
    else:
        # A 静止闭嘴; B 说话 → 嘴巴开合
        char_a_clip = create_rgba_clip(a_closed_img, duration)
        char_a_clip = char_a_clip.with_position(a_pos)
        char_b_clip = create_mouth_animation_clip(b_closed_img, b_open_img, duration, fps)
        char_b_clip = char_b_clip.with_position(b_pos)

    # --- 字幕层 ---
    subtitle_frame = create_subtitle_frame(text, video_size)
    subtitle_clip = create_rgba_clip(subtitle_frame, duration)

    # --- 合成 ---
    layers = [bg_clip, char_a_clip, char_b_clip, subtitle_clip]
    composite = CompositeVideoClip(layers, size=video_size)

    # 添加音频
    if audio_path and os.path.exists(audio_path):
        try:
            audio_clip = AudioFileClip(audio_path)
            composite = composite.with_audio(audio_clip)
        except Exception as e:
            print(f"[警告] 加载音频失败 {audio_path}: {e}")

    return composite


def generate_video(
    dialogues: list,
    background_path: str,
    char_a_closed_path: str,
    char_a_open_path: str,
    char_b_closed_path: str,
    char_b_open_path: str,
    output_path: str,
    video_size: tuple = DEFAULT_VIDEO_SIZE,
    fps: int = DEFAULT_FPS,
    crossfade_duration: float = CROSSFADE_DURATION,
    progress_callback=None,
) -> str:
    """
    根据对话列表生成完整视频

    Args:
        dialogues: 对话列表 (含 audio_path, duration 字段)
        background_path: 背景图路径
        char_a_closed_path: A角闭嘴图路径
        char_a_open_path: A角张嘴图路径
        char_b_closed_path: B角闭嘴图路径
        char_b_open_path: B角张嘴图路径
        output_path: 输出视频路径
        video_size: 视频分辨率
        fps: 帧率
        crossfade_duration: 转场时长
        progress_callback: 进度回调
    """
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    clips = []
    total = len(dialogues)
    ken_burns_directions = ["zoom_in", "zoom_out"]

    for i, dialogue in enumerate(dialogues):
        if progress_callback:
            progress_callback(
                i,
                total,
                f"正在合成第 {i + 1}/{total} 个片段...",
            )

        role = dialogue["role"]
        text = dialogue["text"]
        audio_path = dialogue.get("audio_path")
        duration = dialogue.get("duration", 3.0)

        # 确保最少 1 秒，音频后多留 0.3 秒间隔
        duration = max(duration + 0.3, 1.0)

        # 交替使用不同运镜方向
        kb_dir = ken_burns_directions[i % 2]

        clip = compose_dialogue_clip(
            background_path=background_path,
            char_a_closed_path=char_a_closed_path,
            char_a_open_path=char_a_open_path,
            char_b_closed_path=char_b_closed_path,
            char_b_open_path=char_b_open_path,
            role=role,
            text=text,
            audio_path=audio_path,
            duration=duration,
            video_size=video_size,
            fps=fps,
            ken_burns_direction=kb_dir,
        )

        clips.append(clip)

    if progress_callback:
        progress_callback(total, total, "正在拼接视频片段...")

    # 拼接
    if len(clips) == 1:
        final = clips[0]
    else:
        final = concatenate_videoclips(clips, method="compose")

    if progress_callback:
        progress_callback(total, total, "正在导出视频文件...")

    final.write_videofile(
        output_path,
        fps=fps,
        codec="libx264",
        audio_codec="aac",
        threads=4,
        logger="bar",
    )

    final.close()
    for clip in clips:
        clip.close()

    if progress_callback:
        progress_callback(total, total, "视频生成完成！")

    return output_path
