# 人工智能交互实验箱 K210 烧录包备份

此目录备份人工智能交互实验箱（`classroom_kit`）的原始 `maixpy_classroom.kfpkg`、包内 `flash-list.json` 和直接复用的 `fs.img`。包源自 `mPython-vue/labplus-link/burn/maixpy_classroom.kfpkg`。

对应项目板型配置为 [`config_board_labplus_classroom_kit.mk`](../../../config_board_labplus_classroom_kit.mk)，构建参数为 `python3 make.py -b classroom_kit build`。KFPKG 是给 K210 模块烧录的固件包，与 ESP32 主控固件分开。

## Flash 地址表

| K210 Flash 地址 | 文件 | 大小 | 项目内文件 / 说明 |
| --- | --- | ---: | --- |
| `0x000000` | `labplus.bin` | 1,527,615 B | K210 固件；烧录清单启用 SHA-256 前缀封装 |
| `0x300000` | `facedetect.kmodel` | 388,776 B | [`release/models/facedetect.kmodel`](../../models/facedetect.kmodel)，人脸检测 |
| `0x400000` | `Noto_Sans_CJK_SC_Light16.bin` | 1,902,314 B | [`release/Noto_Sans_CJK_SC_Light16.bin`](../../Noto_Sans_CJK_SC_Light16.bin)，字库，不是模型 |
| `0x600000` | `mnist.kmodel` | 208,072 B | [`release/models/mnist.kmodel`](../../models/mnist.kmodel)，手写数字识别 |
| `0x640000` | `20class.kmodel` | 1,351,592 B | [`release/models/20class.kmodel`](../../models/20class.kmodel)，20 类物体检测 |
| `0xD00000` | `fs.img` | 3,145,728 B | [`fs.img`](fs.img)，文件系统镜像，占用至 `0x1000000` |

偏移来自本目录的原始 [`flash-list.json`](flash-list.json)。三个模型是分别烧录的 Flash 文件，不包含在 `fs.img` 中。项目中的模型文件与包内对应文件已做 SHA-256 比对，内容一致。包清单没有单独列出语音识别模型。

配置文件 [`labplus_classroom_kit_manifest.json`](../../labplus_classroom_kit_manifest.json) 也记录了字库、模型和文件系统地址；其中 SPIFFS 起始地址 `0xD00000`、容量 3 MiB 与 [`config_board_labplus_classroom_kit.mk`](../../../config_board_labplus_classroom_kit.mk) 一致。

## 文件校验

原始 KFPKG 大小为 3,188,368 B，SHA-256：

```text
91ca341b46a2293f1ba2d1b943318783c6ca96cce8baa31e6893beff9a953740
```

模型 SHA-256：

```text
facedetect.kmodel  e3c6669f96761e697de71f8f33116747025bc185c5238f7760e4bddc0be23a03
mnist.kmodel       5ddbc5b623d5e41f0332bea0661885231483cfd8e97983ac3b5c338341a97020
20class.kmodel     2f17fe55978cb3eeae185f930aa0244d59b9cc4ae23117203f86361fd6bc79eb
```
