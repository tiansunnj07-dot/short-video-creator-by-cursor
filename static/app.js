/**
 * 对话视频生成器 - 前端交互逻辑
 * API Key 从 .env 读取，剧本从本地文件读取
 * 上传 5 张图片：A角闭嘴/张嘴、B角闭嘴/张嘴、背景图
 */

// ========== 文件上传处理 ==========

const fileInputs = {
    char_a_closed: { zone: 'dropZoneAClosed', input: 'fileAClosed', preview: 'previewAClosed', file: null },
    char_a_open:   { zone: 'dropZoneAOpen',   input: 'fileAOpen',   preview: 'previewAOpen',   file: null },
    char_b_closed: { zone: 'dropZoneBClosed', input: 'fileBClosed', preview: 'previewBClosed', file: null },
    char_b_open:   { zone: 'dropZoneBOpen',   input: 'fileBOpen',   preview: 'previewBOpen',   file: null },
    background:    { zone: 'dropZoneBG',      input: 'fileBG',      preview: 'previewBG',      file: null },
};

const FILE_LABELS = {
    char_a_closed: 'A角闭嘴抠图',
    char_a_open:   'A角张嘴抠图',
    char_b_closed: 'B角闭嘴抠图',
    char_b_open:   'B角张嘴抠图',
    background:    '背景图',
};

// 初始化文件上传区域
Object.entries(fileInputs).forEach(([key, config]) => {
    const zone = document.getElementById(config.zone);
    const input = document.getElementById(config.input);

    if (!zone || !input) return;

    // 点击上传
    zone.addEventListener('click', () => input.click());

    // 文件选择
    input.addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            handleFileSelect(key, e.target.files[0]);
        }
    });

    // 拖拽事件
    zone.addEventListener('dragover', (e) => {
        e.preventDefault();
        zone.classList.add('dragover');
    });

    zone.addEventListener('dragleave', () => {
        zone.classList.remove('dragover');
    });

    zone.addEventListener('drop', (e) => {
        e.preventDefault();
        zone.classList.remove('dragover');
        if (e.dataTransfer.files.length > 0) {
            handleFileSelect(key, e.dataTransfer.files[0]);
        }
    });
});

function handleFileSelect(key, file) {
    const config = fileInputs[key];
    const zone = document.getElementById(config.zone);
    const preview = document.getElementById(config.preview);
    const placeholder = zone.querySelector('.upload-placeholder');

    config.file = file;

    // 显示预览
    const reader = new FileReader();
    reader.onload = (e) => {
        preview.src = e.target.result;
        preview.style.display = 'block';
        if (placeholder) placeholder.style.display = 'none';
        zone.classList.add('has-file');
    };
    reader.readAsDataURL(file);
}

// ========== 视频生成 ==========

let currentTaskId = null;
let pollInterval = null;

async function startGenerate() {
    // 验证所有文件已上传
    for (const [key, config] of Object.entries(fileInputs)) {
        if (!config.file) {
            alert(`请上传 ${FILE_LABELS[key]}`);
            return;
        }
    }

    // 构建 FormData（API Key 从后端 .env 读取，不需要前端传）
    const formData = new FormData();
    for (const [key, config] of Object.entries(fileInputs)) {
        formData.append(key, config.file);
    }

    // UI 状态切换
    const btn = document.getElementById('generateBtn');
    btn.disabled = true;
    btn.textContent = '⏳ 生成中...';

    document.getElementById('progressSection').style.display = 'block';
    document.getElementById('resultSection').style.display = 'none';
    document.getElementById('errorSection').style.display = 'none';
    updateProgress(0, 1, '正在提交任务...');

    try {
        const response = await fetch('/api/generate', {
            method: 'POST',
            body: formData,
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.error || '请求失败');
        }

        currentTaskId = result.task_id;
        startPolling();
    } catch (e) {
        showError(e.message);
        resetButton();
    }
}

function startPolling() {
    if (pollInterval) clearInterval(pollInterval);

    pollInterval = setInterval(async () => {
        try {
            const response = await fetch(`/api/status/${currentTaskId}`);
            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.error || '查询失败');
            }

            updateProgress(data.progress, data.total_steps, data.message);

            if (data.status === 'completed') {
                clearInterval(pollInterval);
                pollInterval = null;
                showResult();
                resetButton();
            } else if (data.status === 'failed') {
                clearInterval(pollInterval);
                pollInterval = null;
                showError(data.error || data.message);
                resetButton();
            }
        } catch (e) {
            console.error('轮询错误:', e);
        }
    }, 2000);
}

function updateProgress(current, total, message) {
    const percent = total > 0 ? Math.round((current / total) * 100) : 0;
    document.getElementById('progressBar').style.width = `${percent}%`;
    document.getElementById('progressText').textContent = message || `进度: ${percent}%`;
}

function showResult() {
    document.getElementById('progressSection').style.display = 'none';
    document.getElementById('resultSection').style.display = 'block';

    const video = document.getElementById('videoPreview');
    video.src = `/api/download/${currentTaskId}`;
    video.load();
}

function showError(message) {
    document.getElementById('progressSection').style.display = 'none';
    document.getElementById('errorSection').style.display = 'block';
    document.getElementById('errorText').textContent = message;
}

function resetButton() {
    const btn = document.getElementById('generateBtn');
    btn.disabled = false;
    btn.textContent = '🚀 开始生成';
}

function downloadVideo() {
    if (currentTaskId) {
        window.open(`/api/download/${currentTaskId}`, '_blank');
    }
}
