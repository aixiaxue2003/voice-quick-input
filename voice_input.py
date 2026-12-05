# -*- coding: utf-8 -*-
"""
语音快输 —— 本地离线语音输入工具（纯 Win32 UI，零第三方 UI 依赖）
按 Ctrl+Alt+V 开始说话，再按一次结束，识别出的文字自动打进当前窗口光标处。
模型：SenseVoice (sherpa-onnx, int8)，全程本地运行，不上传任何音频。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import threading
import time
import traceback
import wave

import numpy as np
import sherpa_onnx
import sounddevice as sd
import winsound

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
LOG_PATH = os.path.join(BASE, "运行日志.txt")

DEFAULT_CONFIG = {
    "hotkey_vk": 0x56,          # V；Ctrl+Alt 固定
    "mic_device_keyword": "",   # 留空 = 系统默认麦克风；可填 "EMEET"、"BH900" 等
    "max_record_seconds": 120,
    "min_record_ms": 400,
    "beep_on_start": True,
    "card_x": 40, "card_y": 40
}


def log(msg):
    line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + str(msg)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            log(f"config.json 读取失败: {e}")
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ---------------------------------------------------------------- 模型
def find_model_dir():
    root = os.path.join(BASE, "model")
    for name in os.listdir(root) if os.path.isdir(root) else []:
        d = os.path.join(root, name)
        if os.path.isdir(d):
            m = os.path.join(d, "model.int8.onnx")
            t = os.path.join(d, "tokens.txt")
            if os.path.exists(m) and os.path.exists(t):
                return m, t
    return None, None


class Recognizer:
    def __init__(self):
        model, tokens = find_model_dir()
        if not model:
            raise RuntimeError("没找到模型：请把模型目录放到本项目的 model/ 下，"
                               "目录中需含 model.int8.onnx 与 tokens.txt")
        t0 = time.time()
        self.asr = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=model, tokens=tokens, use_itn=True, num_threads=2, debug=False)
        log(f"模型加载完成 {(time.time()-t0):.1f}s: {model}")

    def transcribe(self, samples_16k):
        s = self.asr.create_stream()
        s.accept_waveform(16000, samples_16k)
        self.asr.decode_stream(s)
        return s.result.text


# ---------------------------------------------------------------- 录音
def pick_input_device(keyword):
    if keyword:
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and keyword.lower() in d["name"].lower():
                return i, d["name"]
        log(f"没找到包含 '{keyword}' 的麦克风，改用系统默认")
    di = sd.default.device[0]
    name = sd.query_devices(di)["name"] if di is not None and di >= 0 else "系统默认"
    return (None if di is None or di < 0 else di), name


class Recorder:
    def __init__(self, device_index):
        self.chunks = []
        self.stream = sd.InputStream(
            samplerate=16000, channels=1, dtype="float32",
            device=device_index, blocksize=1600, callback=self._cb)

    def _cb(self, indata, frames, t, status):
        if status:
            log(f"录音状态: {status}")
        self.chunks.append(indata.copy())

    def start(self):
        self.chunks = []
        self.stream.start()

    def stop_and_get(self):
        self.stream.stop()
        if not self.chunks:
            return None
        return np.concatenate(self.chunks, axis=0).reshape(-1)

    def close(self):
        try:
            self.stream.close()
        except Exception:
            pass


# ---------------------------------------------------------------- SendInput 打字
INPUT_KEYBOARD = 1
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002
PUL = ctypes.POINTER(ctypes.c_ulong)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", PUL)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("union", _INPUTUNION)]


user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, ctypes.c_ssize_t, ctypes.c_ssize_t]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, ctypes.c_ssize_t, ctypes.c_ssize_t]
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, ctypes.c_ssize_t, ctypes.c_ssize_t]


def _send_unit(u):
    for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
        ki = KEYBDINPUT(0, u, flags, 0, None)
        inp = INPUT(INPUT_KEYBOARD, _INPUTUNION(ki))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def type_text(text):
    ok = 0
    for ch in text:
        code = ord(ch)
        units = [code] if code <= 0xFFFF else list(map(ord, chr(code).encode("utf-16-le").decode("utf-16")))
        try:
            for u in units:
                _send_unit(u)
            ok += 1
        except Exception:
            break
    return ok


def copy_to_clipboard(text):
    CF_UNICODETEXT = 13
    if not user32.OpenClipboard(0):
        return False
    try:
        user32.EmptyClipboard()
        data = text.encode("utf-16-le") + b"\x00\x00"
        h = kernel32.GlobalAlloc(0x0002, len(data))
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        user32.SetClipboardData(CF_UNICODETEXT, h)
        return True
    finally:
        user32.CloseClipboard()


# ---------------------------------------------------------------- Win32 卡片 UI
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x8
WS_EX_TOOLWINDOW = 0x80
WS_EX_LAYERED = 0x80000
COLOR_WINDOW = 5
WM_HOTKEY = 0x0312
WM_APP_STATUS = 0x8000 + 1     # wParam=state(0 idle,1 rec,2 busy), lParam=字符串指针
MOD_ALT, MOD_CONTROL = 0x1, 0x2
HTCAPTION = 2
WM_NCLBUTTONDOWN = 0xA1
TRANSPARENT_COLOR = 0x00ABCDEF  # 不用
GWL_EXSTYLE = -20

kernel32.GetModuleHandleW.restype = wt.HMODULE
user32.DefWindowProcW.restype = ctypes.c_ssize_t  # LRESULT


LRESULT = ctypes.c_ssize_t


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", wt.RECT),
                ("fRestore", wt.BOOL), ("fIncUpdate", wt.BOOL),
                ("rgbReserved", ctypes.c_byte * 32)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


class App:
    W, H = 320, 60

    def __init__(self, cfg, on_hotkey, on_close):
        self.cfg = cfg
        self.on_hotkey = on_hotkey
        self.on_close = on_close
        self.hwnd = None
        self.state = 0
        self.text = " 语音快输   Ctrl+Alt+V"
        self.hint = ""
        self.queue = []
        self.lock = threading.Lock()
        self.WndProc = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)(self._wndproc)

    def create(self):
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self.WndProc
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.hbrBackground = None
        wc.lpszClassName = "VoiceQuickInputCard"
        if not user32.RegisterClassW(ctypes.byref(wc)):
            raise RuntimeError("RegisterClass 失败")
        x, y = self.cfg.get("card_x", 40), self.cfg.get("card_y", 40)
        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST | WS_EX_TOOLWINDOW, wc.lpszClassName, "语音快输",
            WS_POPUP, x, y, self.W, self.H, None, None, wc.hInstance, None)
        if not self.hwnd:
            raise RuntimeError("CreateWindow 失败")
        if not user32.RegisterHotKey(self.hwnd, 1, MOD_CONTROL | MOD_ALT, self.cfg["hotkey_vk"]):
            raise RuntimeError("注册热键失败：Ctrl+Alt+V 可能被其他程序占用")
        log("热键注册成功: Ctrl+Alt+V")
        user32.ShowWindow(self.hwnd, 1)
        user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x43)  # TOPMOST|NOMOVE|NOSIZE|NOACTIVATE

    def set_status(self, state, text, hint=""):
        """线程安全：把状态放进队列，向 UI 线程投递索引"""
        with self.lock:
            self.queue.append((state, text, hint))
            idx = len(self.queue) - 1
        user32.PostMessageW(self.hwnd, WM_APP_STATUS, state, idx)

    def _paint(self, hdc):
        gdi32 = ctypes.windll.gdi32
        # 背景
        bg = gdi32.CreateSolidBrush(0x241F1E)
        rc = wt.RECT(0, 0, self.W, self.H)
        user32.FillRect(hdc, ctypes.byref(rc), bg)
        gdi32.DeleteObject(bg)
        # 左侧圆点
        colors = {0: 0x988F8A, 1: 0x5252E0, 2: 0x39B3E8}  # BGR: 灰/红/黄
        dot = gdi32.CreateSolidBrush(colors.get(self.state, 0x988F8A))
        old = gdi32.SelectObject(hdc, dot)
        pen = gdi32.CreatePen(0, 1, colors.get(self.state, 0x988F8A))
        oldpen = gdi32.SelectObject(hdc, pen)
        gdi32.Ellipse(hdc, 16, 22, 32, 38)
        gdi32.SelectObject(hdc, old)
        gdi32.SelectObject(hdc, oldpen)
        gdi32.DeleteObject(dot)
        gdi32.DeleteObject(pen)
        # 主文字
        gdi32.SetBkMode(hdc, 1)
        gdi32.SetTextColor(hdc, 0xEDE8E4)
        font = gdi32.CreateFontW(-15, 0, 0, 0, 500, 0, 0, 0, 1, 0, 0, 0, 0, "Microsoft YaHei UI")
        oldf = gdi32.SelectObject(hdc, font)
        r1 = wt.RECT(42, 8, self.W, 34)
        user32.DrawTextW(hdc, self.text, -1, ctypes.byref(r1), 0x0000)
        gdi32.SetTextColor(hdc, 0x837B76)
        font2 = gdi32.CreateFontW(-11, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, "Microsoft YaHei UI")
        gdi32.SelectObject(hdc, font2)
        r2 = wt.RECT(42, 33, self.W, self.H - 4)
        user32.DrawTextW(hdc, self.hint, -1, ctypes.byref(r2), 0x0000)
        gdi32.SelectObject(hdc, oldf)
        gdi32.DeleteObject(font)
        gdi32.DeleteObject(font2)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_HOTKEY:
            self.on_hotkey()
            return 0
        if msg == WM_APP_STATUS:
            idx = lparam
            with self.lock:
                item = self.queue[idx] if 0 <= idx < len(self.queue) else None
            if item:
                self.state, self.text, self.hint = item
            user32.InvalidateRect(hwnd, None, False)
            return 0
        if msg == 0x000F:  # WM_PAINT
            ps = PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            self._paint(hdc)
            user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == 0x0201:  # WM_LBUTTONDOWN -> 拖动
            user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
            return 0
        if msg == 0x0002:  # WM_DESTROY
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self):
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnregisterHotKey(self.hwnd, 1)
        # 保存卡片位置
        rc = wt.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(rc))
        self.cfg["card_x"], self.cfg["card_y"] = rc.left, rc.top
        save_config(self.cfg)


# ---------------------------------------------------------------- 主逻辑
def main():
    cfg = load_config()
    log("=== 语音快输启动 ===")

    recognizer = Recognizer()
    dev_idx, dev_name = pick_input_device(cfg["mic_device_keyword"])
    log(f"使用麦克风: {dev_name} (index={dev_idx})")

    ctrl = {"state": "idle", "recorder": None, "t0": 0.0, "app": None}

    def beep(freq, dur):
        if cfg.get("beep_on_start", True):
            try:
                winsound.Beep(freq, dur)
            except Exception:
                pass

    def do_finish():
        app = ctrl["app"]
        audio = ctrl["recorder"].stop_and_get() if ctrl["recorder"] else None
        dur_ms = int((time.time() - ctrl["t0"]) * 1000)
        ctrl["recorder"].close()
        ctrl["recorder"] = None
        ctrl["state"] = "busy"
        app.set_status(2, " 识别中…", f"{dur_ms}ms")

        def work():
            try:
                if audio is None or dur_ms < cfg["min_record_ms"]:
                    app.set_status(0, " 语音快输   Ctrl+Alt+V", "录音太短，已丢弃")
                    return
                samples = audio.astype(np.float32)
                if float(np.max(np.abs(samples))) < 0.005:
                    app.set_status(0, " 语音快输   Ctrl+Alt+V", "没听到声音")
                    return
                t1 = time.time()
                text = recognizer.transcribe(samples).strip()
                log(f"识别 {dur_ms}ms 音频耗时 {int((time.time()-t1)*1000)}ms -> {text!r}")
                if not text:
                    app.set_status(0, " 语音快输   Ctrl+Alt+V", "没识别出内容")
                    return
                n = type_text(text)
                if n < len(text):
                    copy_to_clipboard(text)
                    app.set_status(0, " 语音快输   Ctrl+Alt+V", f"输入 {n}/{len(text)} 字，全文已复制")
                else:
                    app.set_status(0, " 语音快输   Ctrl+Alt+V", f"已输入 {len(text)} 字")
            except Exception:
                log("识别/输入出错:\n" + traceback.format_exc())
                app.set_status(0, " 语音快输   Ctrl+Alt+V", "出错，详见运行日志.txt")
            finally:
                ctrl["state"] = "idle"

        threading.Thread(target=work, daemon=True).start()

    def on_hotkey():
        app = ctrl["app"]
        if ctrl["state"] == "idle":
            try:
                r = Recorder(dev_idx)
                r.start()
                ctrl["recorder"] = r
                ctrl["t0"] = time.time()
                ctrl["state"] = "recording"
                beep(900, 70)
                app.set_status(1, " 录音中…  再按 Ctrl+Alt+V 结束", "说完再按一次")
            except Exception as e:
                log(f"无法开始录音: {e}")
                ctrl["state"] = "idle"
                app.set_status(0, " 语音快输   Ctrl+Alt+V", f"麦克风被占用: {e}")
        elif ctrl["state"] == "recording":
            beep(700, 70)
            do_finish()

    app = App(cfg, on_hotkey, None)
    ctrl["app"] = app
    try:
        app.create()
    except RuntimeError as e:
        log(str(e))
        return
    app.set_status(0, " 语音快输   Ctrl+Alt+V", f"麦克风: {dev_name[:26]}")
    app.run()
    log("=== 语音快输退出 ===")


if __name__ == "__main__":
    # 自检模式: python voice_input.py test <16k wav>
    if len(sys.argv) >= 3 and sys.argv[1] == "test":
        r = Recognizer()
        with wave.open(sys.argv[2], "rb") as wf:
            data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        t0 = time.time()
        print("识别结果:", r.transcribe(data))
        print(f"耗时 {int((time.time()-t0)*1000)}ms / 音频 {int(len(data)/16)}ms")
        sys.exit(0)
    main()
