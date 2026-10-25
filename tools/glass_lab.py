"""磨砂玻璃实验室 v2：高光跟随鼠标，文字不再被遮挡。

    python tools/glass_lab.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import flet as ft

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flet_win_effects as fx  # noqa: E402

TITLE = "glass-lab"


def glass_card(size=190, blur=22, hx=0.5, hy=0.3) -> ft.Container:
    """玻璃卡片。

    图层（从下到上）：
      blur 背景 → 折射径向渐变(SCREEN) → 色散(SCREEN) → 高光带(SCREEN) → 内容
    """
    # 折射：中心稀、边缘密，模拟边缘把背景压缩折射进来。用 SCREEN 叠加，不压暗
    refraction = ft.Container(
        expand=True,
        border_radius=ft.border_radius.all(16),
        blend_mode=ft.BlendMode.SCREEN,
        gradient=ft.RadialGradient(
            center=ft.alignment.center,
            radius=1.0,
            colors=["#00FFFFFF", "#08FFFFFF", "#14FFFFFF"],
            stops=[0.0, 0.74, 1.0],
        ),
    )

    # 色散：边缘一圈青蓝色（冷光折射）
    dispersion = ft.Container(
        expand=True,
        border_radius=ft.border_radius.all(16),
        blend_mode=ft.BlendMode.SCREEN,
        gradient=ft.RadialGradient(
            center=ft.alignment.center,
            radius=1.0,
            colors=["#0000E5FF", "#0C00E5FF", "#1F00C8FF"],
            stops=[0.84, 0.95, 1.0],
        ),
    )

    # 受光方向：上亮下暗，给玻璃一个「光源在左上」的立体感
    lighting = ft.Container(
        expand=True,
        border_radius=ft.border_radius.all(16),
        gradient=ft.LinearGradient(
            begin=ft.alignment.top_center,
            end=ft.alignment.bottom_center,
            colors=["#1FFFFFFF", "#00FFFFFF", "#14000000"],
            stops=[0.0, 0.45, 1.0],
        ),
    )

    # 高光带：跟着鼠标走的斜向亮带
    specular = ft.Container(
        expand=True,
        border_radius=ft.border_radius.all(16),
        blend_mode=ft.BlendMode.SCREEN,
        gradient=ft.LinearGradient(
            begin=ft.alignment.top_left,
            end=ft.alignment.bottom_right,
            colors=["#00FFFFFF", "#40FFFFFF", "#00FFFFFF"],
            stops=[0.0, hx, 1.0],
        ),
    )

    return ft.Container(
        content=ft.Stack(
            controls=[
                lighting,
                refraction,
                dispersion,
                specular,
                # 内容放最上层，不被折射层盖住
                ft.Container(
                    content=ft.Text("25:00", size=30, color="#FFFFFF"),
                    expand=True,
                    alignment=ft.alignment.center,
                ),
            ],
            expand=True,
        ),
        width=size,
        height=size,
        border_radius=ft.border_radius.all(16),
        bgcolor="#0DFFFFFF",     # 几乎透明：玻璃不该有底色，透出来的就是背后的桌面
        blur=blur,
        shadow=ft.BoxShadow(
            blur_radius=36,
            spread_radius=-12,
            color="#59000000",
            offset=ft.Offset(0, 12),
        ),
        border=ft.border.all(1, "#A6FFFFFF"),
    )


def main(page: ft.Page) -> None:
    page.title = TITLE
    page.padding = 0
    page.bgcolor = ft.Colors.TRANSPARENT
    page.window.width = 440
    page.window.height = 250
    page.window.frameless = True
    page.window.always_on_top = True

    state = {"hx": 0.35}

    def lab(t):
        return ft.Text(t, size=11, color="#FFFFFF")

    card = glass_card(hx=state["hx"])

    page.add(
        ft.Container(
            content=ft.Row(
                [
                    ft.Column(
                        [lab("磨砂玻璃"), ft.Container(height=6), card], spacing=0
                    )
                ],
                spacing=16,
            ),
            padding=ft.padding.all(14),
            expand=True,
            on_hover=lambda e: print("hover", e.data, flush=True),
        )
    )

    async def go() -> None:
        await asyncio.sleep(1.2)
        info = fx.apply_frosted_glass(
            TITLE, tint=(18, 18, 20), alpha=132,
            backdrop=fx.DWMWA_SYSTEMBACKDROP_TYPE_ACRYLIC,
            border_color=0x40FFFFFF,
        )
        print("glass =", info, flush=True)

    page.run_task(go)


ft.app(main)
