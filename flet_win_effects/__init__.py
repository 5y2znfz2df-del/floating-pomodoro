"""flet_win_effects —— 给 Flet 的 Windows 窗口加原生特效。

只做四件事，全部通过 ctypes 直接调 Win32 / DWM 接口：

* **亚克力模糊**（Acrylic）—— ``SetWindowCompositionAttribute`` + ``ACCENT_ENABLE_ACRYLICBLURBEHIND``
* **无边框**—— 摘掉 ``WS_CAPTION`` / ``WS_THICKFRAME`` 样式
* **圆角**—— ``DwmSetWindowAttribute(DWMWA_WINDOW_CORNER_PREFERENCE)``
* **窗口几何读取**—— 拿 ``(left, top, width, height)``，给逐帧动画用

依赖：只用标准库（``ctypes`` / ``sys`` / ``time``）。**不依赖 flet**，也不依赖任何第三方包，
所以在非 Flet 的 Python 程序里同样能用。

设计原则：**尽力而为**。非 Windows、系统版本不支持、句柄拿不到、调用失败时，
每个函数都静默返回 ``False``（或 ``None``），不抛异常、不中断调用方。
这样调用方可以无脑调用，特效没挂上也只是一扇普通的窗口。

已验证：Windows 11（10.0.28000）。Windows 10 1803+ 按微软文档支持亚克力，但本项目未实测。
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

__all__ = [
    "IS_WINDOWS",
    "find_window",
    "window_rect",
    "make_frameless",
    "enable_acrylic",
    "disable_acrylic",
    "enable_acrylic_state",
    "enable_rounded_corners",
    "set_backdrop",
    "set_border_color",
    "set_caption_color",
    "apply_frosted_glass",
    "apply_liquid_glass",   # 旧名别名，已弃用，等同 apply_frosted_glass
    "set_click_through",
    "is_click_through",
    "disable_ime",
    "apply_glass",
]

IS_WINDOWS = sys.platform == "win32"
"""当前进程是否跑在 Windows 上。所有函数内部都会先看这个开关。"""

# SetWindowCompositionAttribute 的 AccentState
ACCENT_DISABLED = 0
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4

WCA_ACCENT_POLICY = 19

# DwmSetWindowAttribute 的两个属性编号
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35

DWMWCP_ROUND = 2

# DWMWA_SYSTEMBACKDROP_TYPE 的取值
DWMWA_SYSTEMBACKDROP_TYPE_DEFAULT = 0     # 不设置
DWMWA_SYSTEMBACKDROP_TYPE_MAINWINDOW = 5  # MainWindow（Win11 24H2+ 的新式背景）
DWMWA_SYSTEMBACKDROP_TYPE_MICA = 2
DWMWA_SYSTEMBACKDROP_TYPE_ACRYLIC = 3
DWMWA_SYSTEMBACKDROP_TYPE_MICA_ALT = 4


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", wintypes.DWORD),
        ("AccentFlags", wintypes.DWORD),
        ("GradientColor", wintypes.DWORD),
        ("AnimationId", wintypes.DWORD),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attrib", wintypes.DWORD),
        ("pvData", ctypes.c_void_p),
        ("cbData", ctypes.c_size_t),
    ]


def find_window(title: str, timeout: float = 6.0) -> int | None:
    """按窗口标题精确匹配，返回 HWND。

    参数:
        title: 窗口标题，必须完全一致（区分大小写）。
        timeout: 最长等待秒数。窗口刚创建时可能还没出现，所以内部每 250ms 重试一次。

    返回:
        找到返回 ``int`` 句柄；超时或非 Windows 返回 ``None``。

    失败行为:
        不抛异常。非 Windows 直接返回 ``None``。

    已验证:
        Windows 11（10.0.28000）—— 对 Flet 的无边框窗口可正常命中。
    """
    if not IS_WINDOWS:
        return None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found: list[int] = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value == title and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
            return False
        return True

    deadline = time.time() + timeout
    while time.time() < deadline:
        found.clear()
        user32.EnumWindows(WNDENUMPROC(_callback), 0)
        if found:
            return found[0]
        time.sleep(0.25)
    return None


def window_rect(title: str) -> tuple[int, int, int, int] | None:
    """读取窗口的 ``(left, top, width, height)``。

    用来做逐帧窗口动画：先记下原位，动画结束后再搬回去。

    参数:
        title: 窗口标题。

    返回:
        四元组；窗口不存在或读取失败返回 ``None``。

    失败行为:
        不抛异常，只返回 ``None``。

    注意:
        坐标是「逻辑像素」——本库没有声明 DPI 感知，系统会把物理坐标换算成逻辑坐标，
        这和 Flet 的 ``page.window`` 坐标系是一致的，可以直接互相赋值。

    已验证:
        Windows 11（10.0.28000）+ 150% 缩放，与 Flet 坐标系对齐。
    """
    hwnd = find_window(title, timeout=1.0)
    if not hwnd:
        return None
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        rect = wintypes.RECT()
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return None
        return (
            rect.left,
            rect.top,
            rect.right - rect.left,
            rect.bottom - rect.top,
        )
    except Exception:
        return None


def make_frameless(hwnd: int) -> bool:
    """摘掉窗口的标题栏和可调整边框。

    Flet 的 ``window.frameless = True`` 在部分环境里不会真正生效（窗口仍然带着
    ``WS_CAPTION``）。一旦页面背景设为透明，系统的「最小化 / 最大化 / 关闭」
    三个按钮就会直接露在内容上方。这里从 Win32 层再摘一次。

    参数:
        hwnd: 窗口句柄（``find_window`` 的返回值）。

    返回:
        成功或本来就没有边框时返回 ``True``；失败返回 ``False``。

    失败行为:
        静默返回 ``False``，窗口保持原样（带标题栏）。

    已验证:
        Windows 11（10.0.28000）—— 对 Flet 0.28 窗口生效，``WS_CAPTION`` 被清除。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)

        GWL_STYLE = -16
        WS_CAPTION = 0x00C00000
        WS_THICKFRAME = 0x00040000
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020

        style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE)
        new_style = style & ~WS_CAPTION & ~WS_THICKFRAME
        if new_style == style:
            return True
        user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE, new_style)
        user32.SetWindowPos(
            wintypes.HWND(hwnd), None, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False


def set_click_through(hwnd: int, enabled: bool = True) -> bool:
    """开启 / 关闭整窗鼠标穿透。

    开启后所有鼠标事件直接落到下面的窗口，本窗口既不接收点击也不接收悬停。
    做「悬浮挂件不挡操作」时用这个。

    参数:
        hwnd: 窗口句柄。
        enabled: ``True`` 开启穿透，``False`` 关闭。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``，窗口保持原状。

    注意:
        穿透是**整窗**生效，没有「部分穿透」。如果只想让主体穿透、留一条可拖动的边，
        需要在调用方自己做「指针进入边缘 → 临时关闭穿透」的处理（见 README 的方案）。

        实现上会同时置 ``WS_EX_LAYERED``——只加 ``WS_EX_TRANSPARENT`` 时，
        多数情况下命中测试不会被跳过；关闭时只摘 ``WS_EX_TRANSPARENT``，
        保留 ``WS_EX_LAYERED``（alpha 已设为 255，视觉无影响），避免反复切换导致重绘。

    已验证:
        Windows 11（10.0.28000）+ Flet 0.28 的 ANGLE 渲染窗口：
        穿透后 ``WindowFromPoint`` 返回下层窗口，Flutter 画面未变黑。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)

        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        LWA_ALPHA = 0x00000002
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020

        style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        if enabled:
            new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            new_style = style & ~WS_EX_TRANSPARENT

        if new_style != style:
            user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, new_style)
            if enabled:
                # 加了 WS_EX_LAYERED 必须给个 alpha，否则窗口可能整块不画
                user32.SetLayeredWindowAttributes(wintypes.HWND(hwnd), 0, 255, LWA_ALPHA)
            user32.SetWindowPos(
                wintypes.HWND(hwnd), None, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        return True
    except Exception:
        return False


def is_click_through(hwnd: int) -> bool:
    """查询窗口当前是否处于穿透状态。

    参数:
        hwnd: 窗口句柄。

    返回:
        带 ``WS_EX_TRANSPARENT`` 返回 ``True``，否则 ``False``；读不到样式也返回 ``False``。

    失败行为:
        静默返回 ``False``。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        WS_EX_TRANSPARENT = 0x00000020
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), -20)
        return bool(style & WS_EX_TRANSPARENT)
    except Exception:
        return False


def disable_ime(hwnd: int) -> bool:
    """把输入法从窗口上摘掉。

    纯展示型悬浮窗没有输入框，但窗口拿到焦点后按字母键仍会弹出输入法候选框
    （尤其用 P 这类单键快捷键时很碍事）。这个调用把 IME 上下文解除关联。

    参数:
        hwnd: 窗口句柄。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``，输入法保持原样。

    注意:
        解除后该窗口再也无法输入中文。只适合纯展示窗口；有输入框的应用别用。

    已验证:
        Windows 11（10.0.28000）+ 微软拼音：调用后按字母不再弹候选框。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        imm32 = ctypes.WinDLL("imm32")
        imm32.ImmAssociateContext(wintypes.HWND(hwnd), None)
        return True
    except Exception:
        return False


def enable_acrylic(
    hwnd: int,
    tint: tuple[int, int, int] = (18, 18, 20),
    alpha: int = 168,
) -> bool:
    """给窗口挂上亚克力（Acrylic）毛玻璃。

    参数:
        hwnd: 窗口句柄。
        tint: 底色 RGB 元组，``(18, 18, 20)`` 是接近黑色的深灰。
        alpha: 0–255，越大越不透明。实测 130–170 之间观感最好；
            太高会盖住后面的桌面，太低文字会看不清。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``。Windows 10 1803 以下、远程桌面会话、被组策略禁用时都可能失败，
        此时窗口保持不透明，功能不受影响。

    已验证:
        Windows 11（10.0.28000）—— 截图确认能透出并模糊化背后的桌面。
        Windows 10 未实测。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_attr = user32.SetWindowCompositionAttribute
        set_attr.argtypes = [wintypes.HWND, ctypes.POINTER(_WINDOWCOMPOSITIONATTRIBDATA)]
        set_attr.restype = wintypes.BOOL

        r, g, b = tint
        # GradientColor 是 AABBGGRR 顺序，不是常见的 RRGGBB
        gradient = (alpha << 24) | (b << 16) | (g << 8) | r
        policy = _ACCENT_POLICY(ACCENT_ENABLE_ACRYLICBLURBEHIND, 2, gradient, 0)
        data = _WINDOWCOMPOSITIONATTRIBDATA(
            WCA_ACCENT_POLICY,
            ctypes.cast(ctypes.byref(policy), ctypes.c_void_p),
            ctypes.sizeof(policy),
        )
        return bool(set_attr(hwnd, ctypes.byref(data)))
    except Exception:
        return False


def disable_acrylic(hwnd: int) -> bool:
    """取消窗口上的毛玻璃，恢复成普通不透明窗口。

    参数:
        hwnd: 窗口句柄。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``。
    """
    return enable_acrylic_state(hwnd, ACCENT_DISABLED)


def enable_acrylic_state(hwnd: int, state: int) -> bool:
    """直接设置 AccentState，用于切换或关闭特效。

    一般不需要直接调用：切到亚克力用 :func:`enable_acrylic`，关掉用 :func:`disable_acrylic`。

    参数:
        hwnd: 窗口句柄。
        state: ``ACCENT_DISABLED``(0) 关闭、``ACCENT_ENABLE_BLURBEHIND``(3) 普通模糊、
            ``ACCENT_ENABLE_ACRYLICBLURBEHIND``(4) 亚克力。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        policy = _ACCENT_POLICY(state, 0, 0, 0)
        data = _WINDOWCOMPOSITIONATTRIBDATA(
            WCA_ACCENT_POLICY,
            ctypes.cast(ctypes.byref(policy), ctypes.c_void_p),
            ctypes.sizeof(policy),
        )
        return bool(user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data)))
    except Exception:
        return False


def enable_rounded_corners(hwnd: int) -> bool:
    """把窗口本身裁成圆角（Windows 11 特性）。

    参数:
        hwnd: 窗口句柄。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``。Windows 10 上没有这个 DWM 属性，会直接失败并保持直角，
        此时可以改用 Flet 容器自己的 ``border_radius``（但外圈透明区域会是方的）。

    已验证:
        Windows 11（10.0.28000）—— 与亚克力叠加后窗口四角正常裁切。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        dwm = ctypes.WinDLL("dwmapi")
        pref = ctypes.c_int(DWMWCP_ROUND)
        hr = dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(pref),
            ctypes.sizeof(pref),
        )
        return hr == 0
    except Exception:
        return False


def set_backdrop(hwnd: int, kind: int = 3) -> bool:
    """设置系统背景材质（Windows 11 22H2+ 的 DWM_SYSTEMBACKDROP_TYPE）。

    参数:
        hwnd: 窗口句柄。
        kind: ``2`` = Mica，``3`` = Acrylic，``4`` = Mica Alt。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``。

    注意:
        早期版本这里写着「会和 frameless 冲突、把标题栏画回来」。
        在 Windows 11 22H1+ 上重新实测（26H1 / build 28000）：
        **先摘掉 ``WS_CAPTION`` 再设 backdrop，标题栏不会被画回来**，
        两者的先后顺序是关键 —— 摘边框在前，设材质在后。
        想要更完整的磨砂效果，用 :func:`apply_frosted_glass`。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        dwm = ctypes.WinDLL("dwmapi")
        value = ctypes.c_int(kind)
        hr = dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_SYSTEMBACKDROP_TYPE,
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
        return hr == 0
    except Exception:
        return False


def set_border_color(hwnd: int, color: int = 0x30FFFFFF) -> bool:
    """设置窗口边框颜色（Windows 11 20H1+ 的 DWMWA_BORDER_COLOR）。

    这是磨砂玻璃边缘那道**镜面高光**的来源：DWM 会在窗口轮廓画一圈 1px 的
    描边，颜色由你给。给一个半透明白色（``0x30FFFFFF``）就是玻璃的受光边，
    给 ``0x00000000`` 可以完全去掉描边。

    参数:
        hwnd: 窗口句柄。
        color: ``COLORREF`` 格式的整数，``0x00BBGGRR``（注意是 BGR，不是 RGB）。
            常用值：``0x30FFFFFF`` 半透明白、``0x00000000`` 透明、``0xFFFFFFFF`` 全白。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``。Windows 10 上没有这个属性，会直接失败。

    已验证:
        Windows 11（26H1 / 28000）—— 与 backdrop 一起用，边缘出现细高光。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        dwm = ctypes.WinDLL("dwmapi")
        value = wintypes.DWORD(color & 0xFFFFFFFF)
        hr = dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_BORDER_COLOR,
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
        return hr == 0
    except Exception:
        return False


def set_caption_color(hwnd: int, color: int = 0x00000000) -> bool:
    """设置标题栏颜色（DWMWA_CAPTION_COLOR）。

    做无边框窗口时基本用不到；但如果哪天想让原生标题栏透明又想保留按钮，
    可以用它。配合 :func:`set_border_color` 一起做"只留一圈玻璃边"的自绘标题栏。

    参数:
        hwnd: 窗口句柄。
        color: ``COLORREF`` 格式整数，``0x00BBGGRR``。

    返回:
        成功返回 ``True``，失败返回 ``False``。

    失败行为:
        静默返回 ``False``。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        dwm = ctypes.WinDLL("dwmapi")
        value = wintypes.DWORD(color & 0xFFFFFFFF)
        hr = dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_CAPTION_COLOR,
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
        return hr == 0
    except Exception:
        return False


def apply_frosted_glass(
    title: str,
    tint: tuple[int, int, int] = (18, 18, 20),
    alpha: int = 132,
    backdrop: int = DWMWA_SYSTEMBACKDROP_TYPE_DEFAULT,
    border_color: int = 0x40FFFFFF,
) -> dict:
    """磨砂玻璃（frosted glass）：无边框 + 圆角 + 背景模糊 + 边缘高光。

    效果是「半透明 + 背景被模糊」，也就是 macOS 菜单栏那种**磨砂**质感。

    注意它**不是**折射型的「液态玻璃」—— 那种要逐像素扭曲背景（Snell 定律），
    在 Flutter 上做不到：引擎虽支持 ``FragmentShader`` / ``RuntimeShader``，
    但 Flet 的 Python API 从不暴露它们（0.28 和 1.0.x 都查过），
    DWM 材质层对 Flutter 窗口也只是"透"不"糊"。
    所以这里只做磨砂，不做折射。

    和 :func:`apply_glass` 的区别：这里走的是 **Windows 11 22H1+ 的
    ``DWMWA_SYSTEMBACKDROP_TYPE``**（Mica / Acrylic / Mica Alt），
    由 DWM 合成器自己画材质，配合一圈半透明描边，边缘会有真实的
    受光高光 —— 比单纯盖一层半透明色板更接近 macOS 的磨砂质感。

    参数:
        title: 窗口标题，必须与 ``page.title`` 完全一致。
        tint: 备用亚克力的底色（DWM backdrop 不可用时走老路）。
        alpha: 备用亚克力的不透明度 0–255。
        backdrop: ``2``=Mica、``3``=Acrylic、``4``=Mica Alt，
            ``5``=MainWindow（Win11 24H2+ 的新式背景）。
        border_color: 边缘高光颜色，``0x00BBGGRR``。

    返回:
        结果字典::

            {"hwnd": 123, "frameless": True, "backdrop": True,
             "border": True, "rounded": True, "acrylic": True}

        ``backdrop`` 是 DWM 系统材质是否挂上；``acrylic`` 是老式亚克力兜底是否挂上。
        两者至少有一个为 ``True`` 就有玻璃效果。

    失败行为:
        不抛异常。Win10 上 ``backdrop``/``border`` 会是 ``False``，
        自动退回 ``enable_acrylic``，观感略差但不会没有玻璃。

    已验证:
        Windows 11（26H1 / 28000）—— backdrop / border / rounded 全部成功，
        且 **不会**把原生标题栏画回来（与 frameless 兼容）。
    """
    hwnd = find_window(title)
    result = {
        "hwnd": hwnd,
        "frameless": False,
        "backdrop": False,
        "border": False,
        "rounded": False,
        "acrylic": False,
    }
    if not hwnd:
        return result

    result["frameless"] = make_frameless(hwnd)
    result["rounded"] = enable_rounded_corners(hwnd)

    # 先试 DWM 系统材质（Win11 22H1+），这是最像苹果的一层
    if backdrop:
        result["backdrop"] = set_backdrop(hwnd, backdrop)
    if result["backdrop"]:
        result["border"] = set_border_color(hwnd, border_color)
        # 材质层已经够"玻璃"了，不需要再叠老式亚克力
        if not result["border"]:
            # 描边失败就退回老路，至少保证有模糊
            result["acrylic"] = enable_acrylic(hwnd, tint, alpha)
    else:
        result["acrylic"] = enable_acrylic(hwnd, tint, alpha)
        result["border"] = set_border_color(hwnd, border_color)
    return result


def apply_glass(
    title: str,
    tint: tuple[int, int, int] = (18, 18, 20),
    alpha: int = 168,
) -> dict:
    """一站式：按标题找到窗口，然后去边框 + 亚克力 + 圆角。

    这是最常用的入口，一行就能把特效挂上。

    参数:
        title: 窗口标题，必须和 ``page.title`` 完全一致。
        tint: 玻璃底色 RGB。
        alpha: 0–255 不透明度。

    返回:
        一个结果字典，方便打日志判断哪一步成功::

            {"hwnd": 123456, "frameless": True, "acrylic": True, "rounded": True}

        找不到窗口时 ``hwnd`` 为 ``None``，其余全部 ``False``。

    失败行为:
        不抛异常。任何一步失败都只是把对应字段置为 ``False``，窗口照常可用。

    用法::

        info = flet_win_effects.apply_glass("My App")
        print(info)   # 这行放启动日志里，提 issue 时贴出来最有用

    已验证:
        Windows 11（10.0.28000）+ Flet 0.28.3，无边框透明窗口上三个步骤全部成功。
    """
    hwnd = find_window(title)
    result = {"hwnd": hwnd, "frameless": False, "acrylic": False, "rounded": False}
    if not hwnd:
        return result
    result["frameless"] = make_frameless(hwnd)
    result["acrylic"] = enable_acrylic(hwnd, tint, alpha)
    result["rounded"] = enable_rounded_corners(hwnd)
    return result


# --------------------------------------------------------------------------- #
# 兼容别名
# --------------------------------------------------------------------------- #
# apply_liquid_glass 这个名字是早期起的，但它做出来的是**磨砂**（背景模糊），
# 不是折射型的液态玻璃，容易误导，所以正式改名为 apply_frosted_glass。
# 别名保留着，老代码不会报错。
apply_liquid_glass = apply_frosted_glass
