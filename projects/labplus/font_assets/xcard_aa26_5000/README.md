# XCard 26×26 灰度字库

使用所提供的常用五千汉字表，保留原字库和功能提示字符。默认打包使用此字库，绘制时使用 scale=1，保持原来的 26×26 字格。

## 字符与空间

- [原始字表](common_5000.txt) 来自 [常用五千汉字（简体）](https://github.com/lijutsang/5000-commonly-used-chinese-characters/blob/main/%E5%B8%B8%E7%94%A8%E4%BA%94%E5%8D%83%E6%B1%89%E5%AD%97%EF%BC%88%E7%AE%80%E4%BD%93%EF%BC%89.txt)，实际含 4,845 个不同字符。
- 与原 2,500 字表合并后为 4,855 个字符，另加入提示、标签、姓名及可打印 ASCII。
- 共 4,952 个字形，1,693,600 字节，Flash 范围 [0xA50000, 0xBED7A0)，距 0xC50000 尚余 403,552 字节。
- 索引按需加载，占 19,808 字节，比原字库增加 9,420 字节。字形按需从 Flash 读取。

## 文件

- xcard_aa26_5000.bin 为 26×26、4 位灰度 XGF1 字库。
- common_2500.txt 保留原字表，phrases.txt 保存功能提示与标签。
- characters.txt 列出实际字符，build.json 记录大小与校验值。
- preview.png 为深浅背景文字预览，OFL.txt 为字体许可。

## 重新生成与验证

使用 Python 3、Pillow 和 Noto Sans SC 可变字体。字体本体未随资源复制。

    py -3 generate.py --font "C:\Windows\Fonts\NotoSansSC-VF.ttf"
    py -3 test_font.py -v

新增提示时先更新 phrases.txt，再生成字库。字形来自 Noto Sans SC，分发时保留 OFL.txt。未知姓名等字符不保证全部覆盖。

## 格式与接入

XGF1 头部为 16 字节，随后每个字符占 4 字节索引，按 Unicode 码点排序。每字形占 338 字节，每像素 4 位覆盖率。主程序绘制层从 0xA50000 按需读取，白字黑描边通过 RGB565 混合显示。打包前校验字库大小和 SHA-256。原单色字库路径仍保留。
