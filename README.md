# voice-quick-input · 语音快输

Windows 本地离线语音输入工具。按 `Ctrl+Alt+V` 开始说话，再按一次结束，识别出的文字自动打进当前窗口光标处。

模型跑在自己电脑上（SenseVoice + sherpa-onnx, int8），不上传音频、不花钱、不依赖网络。UI 是纯 Win32，零第三方界面库。

## 特性

- 中文 / 英文 / 粤语 / 日文 / 韩语自动识别，带标点与数字转换（ITN）
- 全局热键 `Ctrl+Alt+V`，两次切换录音起止
- 左上角小卡片可拖动，录音时变红点
- 短于 400ms 的录音自动丢弃
- 可指定麦克风关键字、改热键、改最长录音时间
- 配置写在 `config.json`，日志写在 `运行日志.txt`，都不会进 Git

## 安装

需要 Windows 和 Python 3.10+：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install sherpa-onnx sounddevice numpy
```

## 准备模型

本项目不包含模型文件，也不包含任何账号凭证。请从 sherpa-onnx 官方发布页下载 SenseVoice 中文等多语种 int8 模型，解压到：

```
voice-quick-input/
└── model/
    └── sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/
        ├── model.int8.onnx
        └── tokens.txt
```

程序会自动扫描 `model/` 下的子目录找这两个文件。模型本身的许可请遵循其上游发布页。

## 运行

双击 `启动.bat`；想无窗口启动就双击 `启动-无窗口.vbs`。或者直接：

```powershell
python voice_input.py
```

## 配置

把 `config.example.json` 复制成 `config.json` 后修改：

| 字段 | 含义 |
| --- | --- |
| `hotkey_vk` | Windows 虚拟键码，V = 0x56；Ctrl+Alt 组合固定 |
| `mic_device_keyword` | 麦克风名称关键字，留空用系统默认 |
| `max_record_seconds` | 最长录音秒数，默认 120 |
| `min_record_ms` | 短于此毫秒数自动丢弃，默认 400 |
| `beep_on_start` | 起止是否响一声 |
| `card_x` / `card_y` | 小卡片初始位置 |

## 常见问题

- 卡片提示麦克风被占用：先关掉会议软件等占用麦克风的程序。
- 找不到模型：确认 `model/` 下的子目录里同时有 `model.int8.onnx` 和 `tokens.txt`。
- 识别不出文字：确认模型是 SenseVoice 版本，其他 sherpa-onnx 模型目录结构不同。

## 许可

代码个人非商用免费：**PolyForm Noncommercial 1.0.0**，见 [LICENSE](LICENSE)。商用需另行付费授权，见 [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md)。SenseVoice 模型与第三方依赖的许可各自遵循其上游发布页。
