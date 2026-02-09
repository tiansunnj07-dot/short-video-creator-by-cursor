"""
MiniMax TTS 语音合成模块
封装 MiniMax T2A V2 API 调用
支持按 (角色+语气) 分组批量合成，然后静音切分回单句
"""

import os
import time
import json
import base64
import requests
from pathlib import Path
from pydub import AudioSegment
from pydub.silence import split_on_silence


# MiniMax API 配置
API_BASE_URL = "https://api.minimaxi.com"
T2A_ENDPOINT = "/v1/t2a_v2"

# 限流：普通用户 1 分钟 3 次请求
MIN_REQUEST_INTERVAL = 22  # 秒（留一些余量）

# 批量合成分隔符 —— 5 个句号制造约 1 秒静音间隙
BATCH_SEPARATOR = "。。。。。"

# 静音切分参数
SILENCE_THRESH_DB = -40      # 静音判定阈值 (dBFS)
MIN_SILENCE_LEN_MS = 600     # 最短静音段长度 (ms)


class MiniMaxTTS:
    """MiniMax 语音合成客户端"""

    def __init__(self, api_key: str, group_id: str):
        self.api_key = api_key
        self.group_id = group_id
        self._last_request_time = 0

    def _wait_for_rate_limit(self):
        """等待以满足限流要求"""
        elapsed = time.time() - self._last_request_time
        if elapsed < MIN_REQUEST_INTERVAL:
            wait_time = MIN_REQUEST_INTERVAL - elapsed
            print(f"  [限流] 等待 {wait_time:.1f} 秒...")
            time.sleep(wait_time)

    def _call_api(self, text: str, voice_id: str, emotion: str, speed: float = 1.0) -> bytes:
        """
        调用 MiniMax T2A V2 API，返回音频二进制数据

        Raises:
            Exception: API 调用失败时抛出异常
        """
        self._wait_for_rate_limit()

        url = f"{API_BASE_URL}{T2A_ENDPOINT}?GroupId={self.group_id}"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": "speech-02-hd",
            "text": text,
            "stream": False,
            "voice_setting": {
                "voice_id": voice_id,
                "speed": speed,
                "vol": 1.0,
                "pitch": 0,
                "emotion": emotion,
            },
            "audio_setting": {
                "sample_rate": 32000,
                "bitrate": 128000,
                "format": "mp3",
            },
        }

        text_preview = text[:60].replace('\n', ' ')
        print(f"  [TTS] 调用 API: voice={voice_id}, emotion={emotion}")
        print(f"         文本预览: {text_preview}...")

        try:
            response = requests.post(url, headers=headers, json=payload, timeout=120)
            self._last_request_time = time.time()

            if response.status_code != 200:
                error_msg = f"MiniMax API HTTP {response.status_code}: {response.text[:300]}"
                print(f"  [TTS 错误] {error_msg}")
                raise Exception(error_msg)

            result = response.json()

            # 检查返回状态
            base_resp = result.get("base_resp", {})
            status_code = base_resp.get("status_code", 0)
            if status_code != 0:
                error_msg = f"MiniMax API 错误 (code={status_code}): {base_resp.get('status_msg', '未知错误')}"
                print(f"  [TTS 错误] {error_msg}")
                raise Exception(error_msg)

            # 提取音频数据 — 兼容多种响应格式
            audio_data = None

            # 格式1: data.audio (hex 编码，MiniMax 常用)
            data_field = result.get("data", {})
            if isinstance(data_field, dict):
                audio_hex = data_field.get("audio", "")
                if audio_hex:
                    try:
                        audio_data = bytes.fromhex(audio_hex)
                    except ValueError:
                        try:
                            audio_data = base64.b64decode(audio_hex)
                        except Exception:
                            pass

            # 格式2: 顶层 audio 字段
            if audio_data is None:
                audio_b64 = result.get("audio", "")
                if audio_b64:
                    try:
                        audio_data = base64.b64decode(audio_b64)
                    except Exception:
                        try:
                            audio_data = bytes.fromhex(audio_b64)
                        except Exception:
                            pass

            if not audio_data:
                resp_keys = list(result.keys())
                data_keys = list(data_field.keys()) if isinstance(data_field, dict) else str(type(data_field))
                error_msg = f"MiniMax API 未返回音频数据。响应键: {resp_keys}, data键: {data_keys}"
                print(f"  [TTS 错误] {error_msg}")
                print(f"  [TTS 调试] 响应片段: {json.dumps(result, ensure_ascii=False)[:500]}")
                raise Exception(error_msg)

            print(f"  [TTS] API 返回音频: {len(audio_data)} bytes")
            return audio_data

        except requests.exceptions.Timeout:
            error_msg = "MiniMax API 请求超时 (120s)"
            print(f"  [TTS 错误] {error_msg}")
            raise Exception(error_msg)
        except requests.exceptions.ConnectionError as e:
            error_msg = f"无法连接到 MiniMax API: {e}"
            print(f"  [TTS 错误] {error_msg}")
            raise Exception(error_msg)

    def _get_audio_duration(self, audio_path: str) -> float:
        """获取音频文件时长（秒）"""
        try:
            audio = AudioSegment.from_file(audio_path)
            return len(audio) / 1000.0
        except Exception as e:
            print(f"  [警告] pydub 解析音频失败: {e}")
            file_size = os.path.getsize(audio_path)
            estimated = file_size / (128000 / 8)
            return estimated

    def _split_batch_audio(
        self,
        audio_path: str,
        expected_count: int,
        output_paths: list,
    ) -> list:
        """
        将批量合成的长音频按静音段切分回单句

        Args:
            audio_path: 合并音频文件路径
            expected_count: 预期切分段数
            output_paths: 各段输出路径列表

        Returns:
            list of dict: [{"path": ..., "duration": ...}, ...]
        """
        audio = AudioSegment.from_file(audio_path)
        total_duration = len(audio) / 1000.0
        print(f"  [切分] 总音频时长: {total_duration:.2f}s，预期 {expected_count} 段")

        if expected_count == 1:
            # 只有一段，不需要切分
            audio.export(output_paths[0], format="mp3")
            return [{"path": output_paths[0], "duration": total_duration}]

        # 使用 pydub 的静音检测切分
        chunks = split_on_silence(
            audio,
            min_silence_len=MIN_SILENCE_LEN_MS,
            silence_thresh=SILENCE_THRESH_DB,
            keep_silence=200,  # 每段前后保留 200ms
        )

        print(f"  [切分] 检测到 {len(chunks)} 段音频")

        # 如果切分段数与预期不符，尝试调整参数
        if len(chunks) != expected_count:
            print(f"  [切分] 段数不匹配，尝试调整参数...")
            # 尝试更短的静音阈值
            for silence_len in [400, 300, 500, 700, 800]:
                for thresh in [-40, -35, -45, -30, -50]:
                    chunks = split_on_silence(
                        audio,
                        min_silence_len=silence_len,
                        silence_thresh=thresh,
                        keep_silence=200,
                    )
                    if len(chunks) == expected_count:
                        print(f"  [切分] 参数调整成功: silence_len={silence_len}, thresh={thresh}")
                        break
                if len(chunks) == expected_count:
                    break

        # 如果仍然不匹配，按时间均分
        if len(chunks) != expected_count:
            print(f"  [切分] 参数调整失败({len(chunks)}段 vs 预期{expected_count}段)，改用时间均分")
            segment_len = len(audio) // expected_count
            chunks = []
            for i in range(expected_count):
                start = i * segment_len
                end = start + segment_len if i < expected_count - 1 else len(audio)
                chunks.append(audio[start:end])

        results = []
        for i, chunk in enumerate(chunks):
            if i < len(output_paths):
                path = output_paths[i]
            else:
                path = output_paths[-1].replace(".mp3", f"_extra_{i}.mp3")

            Path(path).parent.mkdir(parents=True, exist_ok=True)
            chunk.export(path, format="mp3")
            duration = len(chunk) / 1000.0
            results.append({"path": path, "duration": duration})
            print(f"    段 {i+1}: {duration:.2f}s → {os.path.basename(path)}")

        # 如果切分段数少于预期，补空结果
        while len(results) < expected_count:
            results.append({"path": None, "duration": 0})

        return results

    def synthesize_dialogue(
        self,
        dialogues: list,
        voice_a: str,
        voice_b: str,
        output_dir: str,
        progress_callback=None,
    ) -> list:
        """
        按 (角色+语气) 分组批量合成对话音频，然后切分回单句

        策略：
        1. 将对话按 (voice_id, emotion) 分组
        2. 每组内的文本用分隔符连接，一次 API 调用
        3. 将返回的长音频按静音切分回各句
        4. 按原始顺序返回结果

        Args:
            dialogues: 对话列表 [{"role": "A", "text": "...", "emotion": "neutral"}, ...]
            voice_a: A角音色 ID
            voice_b: B角音色 ID
            output_dir: 音频文件输出目录
            progress_callback: 进度回调函数

        Returns:
            list: 与 dialogues 同序的结果列表
        """
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        total = len(dialogues)

        # ---- 步骤 1：按 (voice_id, emotion) 分组 ----
        groups = {}  # key: (voice_id, emotion) → value: [(original_index, text), ...]
        for i, d in enumerate(dialogues):
            voice_id = voice_a if d["role"] == "A" else voice_b
            emotion = d.get("emotion", "neutral")
            key = (voice_id, emotion)
            if key not in groups:
                groups[key] = []
            groups[key].append((i, d["text"]))

        num_groups = len(groups)
        print(f"\n{'='*60}")
        print(f"[TTS] 共 {total} 条对话，分为 {num_groups} 组批量请求")
        print(f"[TTS] A角音色: {voice_a}, B角音色: {voice_b}")
        for key, items in groups.items():
            print(f"  组 {key}: {len(items)} 条")
        print(f"{'='*60}")

        # 准备结果数组（按原始顺序）
        results = [None] * total
        group_idx = 0
        success_count = 0
        fail_count = 0

        # ---- 步骤 2：逐组调用 API 并切分 ----
        for (voice_id, emotion), items in groups.items():
            group_idx += 1
            indices = [item[0] for item in items]
            texts = [item[1] for item in items]

            print(f"\n[组 {group_idx}/{num_groups}] voice={voice_id}, emotion={emotion}, {len(texts)} 句")

            if progress_callback:
                progress_callback(
                    group_idx - 1,
                    num_groups,
                    f"正在合成第 {group_idx}/{num_groups} 组语音 ({voice_id}/{emotion}, {len(texts)}句)...",
                )

            # 合并文本
            combined_text = BATCH_SEPARATOR.join(texts)

            # 输出路径
            batch_audio_path = os.path.join(output_dir, f"batch_{group_idx:02d}_{voice_id}_{emotion}.mp3")
            segment_paths = [
                os.path.join(output_dir, f"dialogue_{idx:03d}.mp3") for idx in indices
            ]

            try:
                # 调用 API
                audio_data = self._call_api(
                    text=combined_text,
                    voice_id=voice_id,
                    emotion=emotion,
                )

                # 保存合并音频
                Path(batch_audio_path).parent.mkdir(parents=True, exist_ok=True)
                with open(batch_audio_path, "wb") as f:
                    f.write(audio_data)
                print(f"  [TTS] 批量音频已保存: {batch_audio_path} ({len(audio_data)} bytes)")

                # 切分
                segments = self._split_batch_audio(
                    audio_path=batch_audio_path,
                    expected_count=len(texts),
                    output_paths=segment_paths,
                )

                # 写回结果
                for j, idx in enumerate(indices):
                    if j < len(segments) and segments[j]["path"]:
                        results[idx] = {
                            "role": dialogues[idx]["role"],
                            "text": dialogues[idx]["text"],
                            "audio_path": segments[j]["path"],
                            "duration": segments[j]["duration"],
                        }
                        success_count += 1
                    else:
                        results[idx] = {
                            "role": dialogues[idx]["role"],
                            "text": dialogues[idx]["text"],
                            "audio_path": None,
                            "duration": 0,
                            "error": "切分失败",
                        }
                        fail_count += 1

            except Exception as e:
                print(f"  [组失败] {e}")
                fail_count += len(texts)
                for idx in indices:
                    results[idx] = {
                        "role": dialogues[idx]["role"],
                        "text": dialogues[idx]["text"],
                        "audio_path": None,
                        "duration": 0,
                        "error": str(e),
                    }

        # 填补漏掉的
        for i in range(total):
            if results[i] is None:
                results[i] = {
                    "role": dialogues[i]["role"],
                    "text": dialogues[i]["text"],
                    "audio_path": None,
                    "duration": 0,
                    "error": "未处理",
                }

        print(f"\n{'='*60}")
        print(f"[TTS] 批量合成完成: 成功 {success_count}/{total}, 失败 {fail_count}")
        print(f"[TTS] API 实际调用次数: {num_groups} (原需 {total} 次)")
        print(f"{'='*60}\n")

        if progress_callback:
            progress_callback(num_groups, num_groups, "语音生成完成！")

        return results
