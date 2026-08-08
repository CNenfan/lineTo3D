# 线稿转 3D（PNG → Blender）

把一个 PNG 线稿变成 Blender 的 3D 文件。默认会把线条围成的图形变成
一块有厚度的实体平面（比如数字 0 会变成圆环实体，和 SVG 填充后挤出的效果类似）；
也可以选择"线条加点"模式：黑色线条变成细管、上面布满小圆球，像 Blender
编辑模式里"顶点把线条包裹起来"的效果。

支持两种线稿：

- 透明底：背景完全透明，线条带有透明度信息
- 白底：背景是白色，线条是深色

默认会自动识别背景类型，也可以手动指定。

## 需要准备

- Python 3.9 或更高版本
- 两个 Python 库：`pip install -r requirements.txt`（图形界面用的是 Python 自带的 tkinter，无需额外安装）
- Blender 3.0 或更高版本（用于生成 .blend 文件）

## 使用方法

### 图形界面（推荐）

```bash
python lineart_gui.py
```

界面上依次操作：

1. 选择线稿图片（会自动显示预览）
2. 选择输出文件（默认和图片同名）
3. 选择生成模式：实体平面（默认）/ 线条加点
4. 调整参数（背景类型、厚度、点间距、颜色等），一般用默认值即可；
   需要渲染预览时勾选“生成摄像机 / 生成灯光”
5. 确认 Blender 程序位置（装好后会自动找到）
6. 点“开始转换”，完成后点“用 Blender 打开结果”

### 使用打包好的 exe（可选）

打包好的 `线稿转3D.exe` 不需要安装 Python，直接双击即可使用；
它仍需要电脑上装有 Blender（用于生成 .blend 文件）。

### 命令行

先做一张测试图（可选）：

```bash
python examples/make_sample.py
```

然后转换（把 `线稿.png` 换成你自己的文件）：

```bash
python lineart_to_blender.py 线稿.png
```

常用例子：

```bash
# 指定输出文件名
python lineart_to_blender.py 线稿.png -o 我的模型.blend

# 白底线稿、点更密一点
python lineart_to_blender.py 线稿.png --background white --spacing 3

# 点更大一点、线更粗一点
python lineart_to_blender.py 线稿.png --point-size 0.008 --line-thickness 0.002

# 模型后面放一块显示原线稿的平面，方便对照
python lineart_to_blender.py 线稿.png --with-image
```

如果自动找不到 Blender，可以用 `--blender-path` 指定它的位置：

```bash
python lineart_to_blender.py 线稿.png --blender-path "C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"
```

## 常用参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--background` | `auto` | 线稿背景：`auto` / `transparent` / `white` |
| `--threshold` | `0.5` | 线条判定阈值（0~1）。白底看颜色深浅，浅色线条可以调大 |
| `--spacing` | `4` | 线条上每几个像素放一个点，越小点越密 |
| `--max-size` | `1800` | 图片太长会先缩小，防止处理太慢 |
| `--world-size` | `2.0` | 模型在 Blender 里的大小（米） |
| `--point-size` | `0.006` | 点（小球）的半径 |
| `--line-thickness` | `0.0015` | 黑色线条的粗细 |
| `--line-color` | `000000` | 线条颜色（十六进制） |
| `--point-color` | `FF8800` | 点的颜色（十六进制，默认是 Blender 编辑模式那种橙色） |
| `--background-color` | `1A1A1A` | 场景背景颜色（十六进制） |
| `--mode` | `solid` | 生成方式：`solid` 实体平面 / `lines` 线条加点 |
| `--thickness` | `0.02` | 实体模式的厚度（米），`0` 表示纯平面 |
| `--min-area` | `10` | 实体模式下忽略面积小于该值（像素）的小噪点 |
| `--with-image` | 关 | 在模型后面放一块显示原线稿的平面 |
| `--with-camera` | 关 | 在场景里生成一台朝向模型的摄像机 |
| `--with-light` | 关 | 在场景里生成一盏太阳光 |
| `--blender-path` | 自动 | Blender 可执行文件的位置 |
| `--debug` | 关 | 保留中间图片和点数据，方便检查 |

## 生成的文件里有什么

打开生成的 .blend 文件后，场景里有：

- `SolidShape`（实体平面模式）：由线条围成的图形填充成的实体，带厚度；
  数字 0 会是一个圆环，内孔自动挖掉
- `LineArt` / `Point`（线条加点模式）：线条网格和小圆球
- 默认不生成相机和灯光；勾选“生成摄像机 / 生成灯光”（或加 `--with-camera` / `--with-light`）后，
  相机和灯光会摆好，直接按 `F12` 可以渲染预览

## 作者与协议

- GitHub：[CNenfan](https://github.com/CNenfan)（@cnenfan）
- Bilibili：[https://space.bilibili.com/694371913](https://space.bilibili.com/694371913)

> 警告：AI 参与了本软件绝大多数脚本的编写。
> 本软件遵循 **GPL 协议**（GPL-3.0）。使用、修改、分发请遵守 GPL 条款；
> 完整许可文本见 <https://www.gnu.org/licenses/gpl-3.0.html>。

## 常见问题

**提示找不到 Blender**
安装 Blender 后用 `--blender-path` 指定位置，或在系统环境变量里加 `BLENDER_EXE`。

**某些区域填充反了（透明变实体、笔迹被镂空）？**
实体模式现在改用逐像素边界追踪，细线条、斜线、笔画交叉的复杂线稿也能保证
轮廓与线稿完全一致，不会再出现填充反转。

**线条没提出来 / 提出来不完整**
- 白底浅色线条：把 `--threshold` 调大，比如 `0.7`
- 透明底图片：确认背景确实是透明的，否则加 `--background transparent`
- 用 `--debug` 看一下生成的 `.mask.png` 和 `.skeleton.png` 中间图

**生成的模型可以直接 3D 打印吗？**
实体平面模式会自动清理零面积退化面、拆开非流形边，输出的是规范的
流形网格（水密、无边界、无非流形边），可以直接导出 STL 打印。

**为什么 pip 安装 bpy / mathutils 会报错？**
`bpy` 和 `mathutils` 都内置在 Blender 里，不能也不需要单独用 pip 安装。
只要装好 Blender 本体，程序会自动调用它，那些 pip 报错可以忽略。

**想回到以前"线条上加点"的效果？**
把模式改成"线条加点"（命令行加 `--mode lines`）。

**点太密或太稀**
调 `--spacing`（越小越密）和 `--point-size`（点的大小）。

**图片很大很慢**
`--max-size` 默认 1800，可以调小，比如 `--max-size 1000`。