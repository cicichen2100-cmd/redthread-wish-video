# Noto Sans SC 字体说明

本 Skill 内置简体中文无衬线静态字体（SIL Open Font License 1.1）：

- `assets/fonts/notosanssc/NotoSansSC-Bold.ttf`（字重 700）：用于上方剪影中央主标题（默认 `希望2027的我`）。
- `assets/fonts/notosanssc/NotoSansSC-Light.ttf`（字重 300）：用于环绕主标题逐个出现的 91 个中文祝福词。
- `assets/fonts/notosanssc/OFL.txt`：完整开源许可证，分发或复制 Skill 包时必须一同保留。

## 约束

- 复制、安装或上传 Skill 时必须保留完整 `assets/fonts/notosanssc/` 目录，不要求用户或沙箱临时下载字体。
- 渲染前通过 `scripts/check_font_glyphs.py` 检查主标题与全部词条的 Unicode cmap 字形覆盖；缺字时报错停止，不混用系统字体，不用生图模型绘制文字。
- 使用静态 TTF 文件，确保在 Linux 沙箱及不同 Pillow 9.1+ 版本上呈现一致字重与字形。
