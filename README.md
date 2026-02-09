# 对话视频生成器

上传角色抠图 + 背景图，编写 JSON 对话剧本，自动调用 MiniMax TTS 生成语音，合成带角色抖动动画和运镜效果的对话视频。

---

## 环境要求

- **Python 3.10+**（推荐 3.11）
- **ffmpeg**（moviepy 依赖，macOS 可通过 `brew install ffmpeg` 安装）

## 快速启动

### 1. 创建虚拟环境（推荐）

使用虚拟环境可以隔离项目依赖，避免污染系统 Python 环境：

```bash
cd 20260208简易小视频工作流

# 创建虚拟环境
python3 -m venv venv

# 激活虚拟环境
source venv/bin/activate     # macOS / Linux
# venv\Scripts\activate      # Windows
```

激活后终端前面会出现 `(venv)` 标识。

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置 MiniMax API

将 `.env.example` 复制为 `.env`，填入你的 API 密钥：

```bash
cp .env.example .env
```

编辑 `.env` 文件：

```
MINIMAX_API_KEY=你的API Key
MINIMAX_GROUP_ID=你的Group ID
```

> API Key 在 https://platform.minimaxi.com/user-center/basic-information/interface-key 创建

也可以不配置 `.env`，直接在网页界面中输入。

### 4. 启动服务

```bash
python app.py
```

看到以下输出表示启动成功：

```
 * Running on http://0.0.0.0:5000
```

### 5. 打开网页

浏览器访问 **http://localhost:5000** ，按页面提示操作：

1. 填入 MiniMax API Key 和 Group ID
2. 上传 A角抠图、B角抠图、背景图（PNG 格式，抠图需透明背景）
3. 编辑 JSON 对话剧本
4. 点击「开始生成」，等待完成后预览和下载视频

---

## 不用虚拟环境也可以吗？

可以，但不推荐。如果你不想用虚拟环境，跳过第 1 步，直接用 `pip3 install -r requirements.txt` 安装依赖，然后 `python3 app.py` 启动即可。区别在于：

| | 虚拟环境 | 直接安装 |
|---|---|---|
| 依赖隔离 | 项目独立，不影响其他项目 | 装到全局，可能版本冲突 |
| 清理方便 | 删 `venv` 文件夹即可 | 需手动卸载 |
| 推荐场景 | 长期使用、多项目并存 | 临时跑一次 |

---

## 项目文件说明

```
├── app.py              # Flask 后端主程序（启动入口）
├── tts_minimax.py      # MiniMax TTS 语音合成模块
├── video_maker.py      # 视频合成模块（抖动/运镜/字幕）
├── templates/
│   └── index.html      # 网页界面
├── static/
│   ├── style.css       # 样式
│   └── app.js          # 前端交互逻辑
├── requirements.txt    # Python 依赖列表
├── .env.example        # 环境变量模板
├── uploads/            # 上传素材（运行时生成）
└── output/             # 生成的视频（运行时生成）
```

## JSON 剧本格式示例

```json
{
  "title": "示例对话",
  "voice_A": "male-qn-qingse",
  "voice_B": "female-shaonv",
  "dialogues": [
    {"role": "A", "text": "你好！", "emotion": "happy"},
    {"role": "B", "text": "你好啊！", "emotion": "neutral"},
    {"role": "A", "text": "今天天气真好。"}
  ]
}
```

- `voice_A` / `voice_B`：MiniMax 音色 ID
- `emotion`：可选，支持 happy / sad / angry / fear / disgust / surprise / neutral
- `role`：A 或 B

## 注意事项

- MiniMax 普通用户限流：**每分钟 3 次请求**，10 句对话大约需要 4-5 分钟生成语音，请耐心等待
- 视频默认分辨率 1280×720，角色抠图会自动缩放
- A 角显示在画面左侧，B 角显示在画面右侧
