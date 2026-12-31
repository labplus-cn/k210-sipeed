# Labplus K210 固件

本工程为 Labplus 多款 K210 设备构建 MaixPy 固件。板型配置决定 LCD、摄像头、MicroPython 功能开关和 SPIFFS 分区，并通过 `CONFIG_BUILTIN_PY_DIR` 选择要固化进固件的 Python 模块。

## 板型选择

| 板型 | `make.py -b` 参数 | 配置文件 | 默认 LCD | SPIFFS 起始地址 / 容量 |
| --- | --- | --- | --- | --- |
| Owl | `owl` | [配置](config_board_labplus_owl.mk) | 320 × 240 | `0xF00000` / 1 MiB |
| Owl Gansu | `owl_gansu` | [配置](config_board_labplus_owl_gansu.mk) | 320 × 240 | `0xF00000` / 1 MiB |
| Owl XCard（X-Card 配套 K210 摄像头） | `owl_xcard` | [配置](config_board_labplus_owl_xcard.mk) | 320 × 240 | `0xF00000` / 1 MiB |
| Owl Dog（XGO 机器狗主控摄像头） | `owl_dog` | [配置](config_board_labplus_owl_dog.mk) | 320 × 240 | `0xF00000` / 1 MiB |
| Owl 2024 | `owl_2024` | [配置](config_board_labplus_owl_2024.mk) | 240 × 240 | `0xF00000` / 1 MiB |
| Owl 2024 Box（南京实验箱） | `owl_box` | [配置](config_board_labplus_owl_2024_box.mk) | 320 × 240 | `0xF00000` / 1 MiB |
| Classroom Kit（人工智能交互实验箱） | `classroom_kit` | [配置](config_board_labplus_classroom_kit.mk) | 320 × 240 | `0xD00000` / 3 MiB |
| 1956 | `1956` | [配置](config_board_labplus_1956.mk) | 240 × 320 | `0xD00000` / 3 MiB |
| Amigo | `amigo` | [配置](config_board_labplus_amigo.mk) | 480 × 320 | `0xD00000` / 3 MiB |

### 设备版本与串口显示

进入 MicroPython 串口 REPL 后，欢迎语会显示下表中的板型名称，后接 `with kendryte-k210`。`os.uname().machine` 也使用同一名称。显示值来自编译时选择的板型配置。

| 设备版本 | 构建参数 | 串口显示的板型名称 |
| --- | --- | --- |
| 2.0 摄像头 | `-b owl` | `labplus_owl (2.0摄像头)` |
| 3.1 摄像头 | `-b owl_2024` | `labplus_owl_2024 (3.1摄像头)` |
| 甘肃 v1 摄像头 | `-b owl_gansu` | `labplus_owl_gansu (甘肃v1摄像头)` |
| X-Card 配套 K210 摄像头 | `-b owl_xcard` | `labplus_owl_xcard` |
| XGO 机器狗主控摄像头 | `-b owl_dog` | `labplus_owl_dog` |
| 南京实验箱 | `-b owl_box` | `labplus_owl_2024_box` |
| 人工智能交互实验箱 | `-b classroom_kit` | `labplus_classroom_kit` |

XCard 版型的硬件配置、启动引脚及屏幕设置基于甘肃版，功能代码参考 3.1 摄像头（`owl_2024`），使用独立的 `builtin_py/labplus_owl_xcard` 和 `build/owl_xcard/` 目录。RGB 灯命令当前会报告不支持。功能代码使用 3.1 版的模型地址，默认打包时以 3.1 的模型镜像为基础清除宋体字库；甘肃版模型分区不可直接视为兼容。

XCard 按键功能已对调：按照原启动代码中 S1 对应 IO12、S2 对应 IO13 的标记，原 S1／A 的功能改由 IO13 触发，原 S2／B 的功能改由 IO12 触发。工厂状态、自学习、颜色、人脸录入及录像的按键初始化均使用这一映射；开机进入下载模式也改为检测 IO13。实际按键丝印与 IO 的对应关系需要在设备上确认。

XCard 摄像头屏幕提示按实机按键名称显示：S1 用于颜色、人脸和自学习分类图片录入及开始录像，S2 用于自学习训练集图片录入。

进入烧录模式时，摄像头屏幕显示“进入烧录模式”和 `In download mode.`；中文字库无法加载时仍显示英文提示。

### CNN 手写数字识别

3.1 和 XCard 均支持 CNN 手写数字模式 `17`。XCard 只保留 CNN 版本，旧模式 `2` 不再提供；3.1 固件仍保留模式 `2`。XCard 的模式 17 从摄像头 Flash `0x610000` 加载 `uint8_mnist_cnn_model.kmodel`，不从 SD 卡加载。打包时将此前用于 CNN 识别的 KModel v4 模型写入该地址；固件按原有 112×112 灰度输入和 Softmax 流程识别。需要重新编译并烧录配套固件和模型，效果仍需实机验证。乐动掌控 2.0 的示例及参数说明位于 ESP32-S3 项目的 `examples/xcard_ledong_v2/`。

摄像头提取中央 `144×144` 区域：XCard 和 3.1 的 CNN 模式均缩放至 `112×112`。默认对比度阈值为 100、Softmax 参考分数阈值为 0.98；XCard 连续 3 帧通过、3.1 连续 5 帧通过后返回数字。主控 `id` 为 `None` 表示当前未确认，`max_score` 为 0～1 的参考分数；按现有异步接口，识别请求后读取的是最近一次已收到的结果。阈值可在板型的 `cnn_mnist.py` 调整。复杂背景或阴影仍可能持续误识别，阈值需结合现场验证；缺少模型或模型加载失败会导致初始化失败。

3.1 摄像头屏幕为 `240×240`；CNN 模式的 `224×224` 为摄像头采集画面大小，识别框坐标相对于该画面，显示时使用 LCD 的默认居中方式。

XCard CNN 模式使用 `320×240` 全屏画面，中央 `144×144` 区域用于识别并缩放到 `112×112` 模型输入；识别框位于全屏画面中央。

### 模式初始化确认与固件配套

3.1 摄像头和甘肃 v1 摄像头的模式初始化增加了串口确认。主控 `smartcamera_new.py` 的 `switcher_mode()` 和各模式的 `*_init()` 在摄像头确认模型加载成功后才返回；模式初始化确认最多等待约 54 秒，超时抛出 `RuntimeError`。模式退出和复位确认各最多等待约 18 秒，复位后的通信握手最多等待约 54 秒，避免无响应时无限等待。主控会串行化物理 UART 写入，并在切换开始时作废旧模式对象的 UART 句柄，避免旧识别请求进入新模式。失败后可检查供电、接线和模型文件，再重新初始化。

3.1 和甘肃 v1 固件上电后直接进入 UART 监听。主控完成基础握手后，使用保留模式号 `0` 查询摄像头是否支持模式确认协议。约 3 秒内没有收到匹配回复时，主控进入旧协议兼容方式，`mode_confirmation_supported` 为 `False`；该情况也可能由串口丢包导致，需要核对日志和接线。

支持模式确认协议的固件在主控初始化命令后回复结果，主控只接受编号匹配的确认。旧固件兼容方式发送旧模式初始化命令后无法确认摄像头是否加载成功，`mode_init_confirmed` 为 `False`；应通过实际识别结果检查，CNN 数字模式需要配套新版固件。旧固件的具体模式、握手和切换能力依版本而异。确认协议使用 `01 01 FC` 查询和 `01 01 FD` 回复；摄像头在初始化失败、退出模式失败或识别处理抛出异常时可通过 `01 FB` 变长帧回传错误文本。

2024 和 XCard 的新版摄像头固件将变长返回帧类型改为 `0x03`，末字节为前面所有帧字节之和的低 8 位。需配套更新 ESP32S3 的 `common/smartcamera_new.py` 和 `common/lib/k210_ai/public.py`；旧主控不能解析新版变长帧。新版主控仍接收旧摄像头的 `0x02` 变长帧，但旧帧没有内容校验。2024 摄像头超过单帧长度的二维码结果通过 `08 04` 分片传输，主控按顺序重组，支持最多 4096 字节 UTF-8 内容；丢片、乱序或校验失败不会返回不完整内容。2024 和 XCard 这两个版型的图像处理未检测到直线时发送空结果，主控清除上一帧数据。甘肃 v1 保持原版摄像头协议和行为，不支持上述分片及无直线空结果回传。

2024 和 XCard 的识别、录入及命令处理异常通过 `01 FB` 错误帧回传主控；正常未识别仍按各模式的空结果返回。主控会打印 `[K210 error mode 模式号] 错误信息`，并将信息保存到 `camera.last_error`、异步摄像头错误的模式号保存到 `camera.last_error_mode`；当前模式发生异常时立即清除旧识别结果。不同模式的迟到错误不会清除当前模式结果。错误消息最多保留 180 字节，同一模式连续出现相同错误时最多每秒上报一次；不同错误可及时上报。

运行时结果通过定时器异步接收，因此错误不会自动在用户的 `recognize()` 调用处抛出。程序可按需读取并清除错误状态：

```python
if camera.last_error is not None:
    print('摄像头错误:', camera.last_error_mode, camera.last_error)
    camera.last_error = None
    camera.last_error_mode = None
```

新主控仍可接收旧版摄像头发出的 `0x02` 错误帧，但无法回传旧固件内部已经吞掉的异常；甘肃 v1 固件保持旧行为。初始化和模式切换等同步操作仍按原方式抛出异常；该功能不保证串口丢包时每条错误都能送达。

工厂模式 `factory_init()` 会等待摄像头的首个工厂状态帧，最多约 3 秒。`tf_status` 为 `1` 表示摄像头报告 SD 卡检测通过，`0` 表示检测未通过，`None` 表示尚未收到状态；超时时 `last_error` 为 `factory status timed out`。摄像头当前在进入工厂模式时检测一次 SD 卡并尝试写入 `/sd/_sd.txt`，该值不是热插拔实时状态。

XCard 版 K210 摄像头与乐动掌控 2.0 主控驱动更新为配套版本后，连接成功即可通过 `camera.sn_read()` 读取摄像头 Flash 中的 SN，不需要切换至工厂模式。返回值为字符串，未写入 SN 时为空字符串 `''`；等待应答超时会抛出异常。摄像头正在采集、训练等耗时操作时可能无法及时处理请求，建议在操作完成后重试。其他工厂测试接口仍需进入工厂模式。

摄像头 MAC 可通过 `camera.mac_read()` 在正常模式读取。K210 从 `machine.unique_id()` 获取芯片 UID，经 SHA-256 派生本地管理单播地址。无需创建或读取 MAC 文件。UID 读取失败或无效时返回错误。派生规则为对 `b'xcard-k210-mac-v1\x00' + UID` 计算 SHA-256，取前 6 字节并设置本地管理、单播位。

### 识别结果有效期、自学习阈值和图像翻转

新版 ESP32S3 主控驱动默认在最后一次收到当前模式的完整识别结果约 3 秒后清空该结果，避免串口断开或摄像头停止返回时一直使用旧值。识别接口仍为异步调用，收到新结果后自动恢复；`id` 等字段失效后为 `None`，人脸数量、物体数量和常见分数清零。图像处理列表及 LAB 数据也会清空，工厂状态不属于识别结果。此处理同样适用于旧版摄像头固件。

新版主控和 XCard 的串口接收在不完整帧等待期间连续 1 秒没有新数据，或从开始等待起超过 3 秒时，会丢弃当前缓冲并进入短暂隔离；类型或校验错误也会触发隔离。隔离期间的数据会被丢弃，串口静默 100 毫秒或隔离满 1 秒后恢复接收。正常帧分片间隔超过等待上限、或恰好在隔离期到达时也可能被丢弃；该处理不能恢复已经丢失的内容。旧协议缺少帧转义，迟到超过隔离期的残留字节仍有被误认作新帧的可能。主控仍兼容旧摄像头使用的 `0x02` 变长帧。

```python
camera.result_timeout_ms = 5000  # 改为 5 秒；设为 None 可关闭自动失效
```

自学习初始化的 `_threshold` 是特征距离上限，距离越小匹配越严格，支持 `0～25.5`、步长 `0.1`；历史默认值为 `6`。3.1 和 XCard 摄像头固件更新后，在摄像头端按该阈值判断；使用旧主控时仍使用摄像头默认值 `6`。旧版摄像头（包括保持旧版的甘肃 v1）忽略新增阈值参数，摄像头端仍限制为 `6`，新版主控可对收到的结果进一步过滤，但无法放宽到大于 `6`。旧协议上报的距离精度为 `0.1`，边界处存在量化误差。

#### XCard 摄像头作品数据

XCard 摄像头支持离线作品和自由创作分别保存人脸特征、颜色记录和自学习二分类器。二维码模式不在 XCard 摄像头功能范围内。主控在每次初始化相应录入功能时，在 8 字节初始化数据的第 6 字节放置 `0xC7`，第 7 字节放置作品类型：`1` 为离线作品，`2` 为自由创作；字节序号从 1 开始。未携带标记的旧初始化命令继续使用原有数据。此选择仅对本次初始化生效，主控切换功能后需再次传入。

数据检测和在线编程使用类型 `2`，离线作品使用类型 `1`。主控可通过 `01 01 F9`、数据 `[2, nonce]` 查询该版作品数据与人脸三态协议；新版响应数据为 `[2, 1, nonce, 1]`，末尾 `1` 表示支持人脸数据来源选择和来源回传。未收到匹配响应时不得假设摄像头识别了作品类型。人脸状态、已识别 ID 和来源须连续 3 帧一致后回传；不稳定期间暂不发送新结果，主控应设置结果过期时间。

每种作品类型的每项功能使用一套已录入数据。再次录入或训练会更新当前作品的数据；另一作品的数据使用独立文件。一套数据可包含该功能支持的多条记录，例如两个人脸或多种颜色。自学习分类器保留上一有效版本用于恢复。

| 功能 | 离线作品 | 自由创作 |
| --- | --- | --- |
| 人脸特征 | `/flash/xcard_face_offline.txt` | `/flash/xcard_face_creative.txt` |
| 颜色数据 | `/flash/xcard_color_offline.txt`（内置阈值，只读） | `/flash/xcard_color_creative.txt`（用户录入） |
| 自学习分类器 | `/flash/xcard_slc_offline.classifier` 及其保存槽 | `/flash/xcard_slc_creative.classifier` 及其保存槽 |

人脸使用一份全局只读内置库 `/flash/xcard_face_builtin.txt`，供两个工作区共享。默认 XCard 文件系统打包该库，当前包含两条人脸特征记录。源文件位于 `spiffs/owl_xcard/xcard_face_builtin.txt`。人脸初始化帧的第 8 个数据字段（从 1 开始）选择数据来源：`0` 用户库、`1` 内置库，每次只能选择一个。选择用户库时，录入只更新当前工作区用户库；选择内置库时拒绝录入。内置库文件缺失时按空库处理。识别结果仍使用三态首字段，已标注状态的第 4 个结果字段返回命中来源（`0` 用户、`1` 内置）；其它状态为 `0xFF`。

默认 XCard 文件系统包含用户提供的两条离线颜色阈值，打包后位于 `/flash/xcard_color_offline.txt`。暂按第 1 条蓝色、第 2 条绿色显示，名称与实物的对应关系和不同光照下的识别效果需实机确认。离线数据只读，文件缺失或为空时颜色模式初始化失败。自由创作和数据检测共用在线用户颜色文件，重新录入只覆盖该文件。使用自定义文件系统或已有 SPIFFS 镜像时，须自行确认其中包含内置文件。

烧录完整 SPIFFS 镜像会替换整个文件系统分区，可能清除已有在线颜色、人脸和自学习数据。烧录前应备份需要保留的数据，烧录后核对或恢复。运行时工作区文件隔离并不改变整分区烧录的影响。

在线人脸和颜色在一轮数据采集完成后才提交，提交前保留旧数据。固件先写入并回读 `.new`，用 `.bak` 保留旧文件，完成后清理备份；重启时存在 `.bak` 则优先使用备份。离线人脸录入仍沿用开始时清空旧数据的行为，离线内置颜色只读。写入、重启及断电恢复仍需实机验证，底层文件系统或 Flash 损坏可能影响数据。

该功能包含新的冻结模块 `xcard_record_store.py`，需要使用重新编译的 XCard K210 固件；仅更新文件系统镜像不会启用。工程配置已跟踪该模块，供增量构建重新检查冻结文件列表。

### 人脸和颜色数据导出到 SD 卡测试

录入数据默认保存在 Flash。需要在电脑上查看或备份时，可将 `examples/xcard_face_export.py` 复制到 K210 的 `/flash` 或已挂载的 `/sd` 根目录。停止摄像头应用后，在 K210 的 Python 交互终端执行：

```python
import xcard_face_export
print(xcard_face_export.export_face('offline'))   # 离线作品
print(xcard_face_export.export_face('creative'))  # 自由创作 / 在线编程
# 如已部署内置库，可选导出
print(xcard_face_export.export_face('builtin'))
# 导出离线颜色数据（内置只读库）
print(xcard_face_export.export_color('offline'))
# 导出自由创作 / 在线编程颜色数据
print(xcard_face_export.export_color('creative'))
```

导出文件位于 `/sd/xcard_face_*.txt` 和 `/sd/xcard_color_*.txt`。颜色离线库来自 `/flash/xcard_color_offline.txt`，在线用户库来自 `/flash/xcard_color_creative.txt`，若存在恢复备份则导出 `.bak` 的有效记录。请使用最新导出工具。同名文件已存在时自动添加数字后缀。工具只读取 Flash，不会改动原库；若提示 SD 未挂载或源文件不存在，请先检查 SD 卡和对应库是否已部署或录入。导出的人脸特征按敏感数据妥善保管。此工具不负责从照片生成特征，也不会自动将 SD 文件导入识别库。

自学习初始化命令的 8 字节数据格式为：

```text
[类别数, 样本数, 摄像头参数, 距离门限×10, 0xA5, 0xC7, 作品类型, 0]
```

类别数必须为 `2`；`0xA5` 保持原门限参数标记。作品数据模式接受 `20/30/40` 张训练样本图；两张类别图在此数量之外另采。底层如何将训练样本分配到两类及训练效果仍需真机验证。初始化时已有分类器文件会自动加载；文件不存在则等待采集和训练。重新采集时创建新的运行时分类器，原文件保留至训练结束后写入；训练成功并保存后发送短帧 `cmd=0x06, cmd_type=0x04, cmd_data=[1]`，错误通过现有运行错误报文报告。切换或退出识别模式时，释放分类器和基础模型的运行资源，保留已保存文件。

启用作品类型后，旧的保存和加载命令均指向当前作品数据，不使用命令中的其他路径。旧模式的自定义分类器路径不能使用作品数据的保留文件名。自学习分类器每个工作区最多使用 16 个数据槽及对应校验信息，优先复用可验证的非活动版本，保留无法确认的残留文件。校验成功后提交，兼容旧单文件及双槽数据。新旧版本共享 SPIFFS 分区，Flash 故障、文件系统损坏或断电导致的底层擦写损坏仍可能影响多份数据。设备上的断电恢复、保存时内存与空间占用均需实测。

乐动掌控 2.0 可作为 XCard 主控测试板，验证摄像头接口和作品数据切换。六项功能的独立 Python 示例及说明位于 ESP32-S3 项目的 `examples/xcard_ledong_v2/`：20 类物体、人脸、CNN 数字、颜色、果蔬分类接口和自学习二分类。示例采用板端 `xcard_camera` 接口，要求配套的掌控板驱动和 XCard K210 固件。

`sensor_config()` 的 `_vflip` 和 `_hmirror` 分别表示垂直翻转和水平镜像；新版主控按摄像头原有协议顺序发送，兼容旧版摄像头。末尾参数为 `_freq, _dual_buff`，新版主控也识别旧版 K210 积木生成的反向顺序。XCard 在色块追踪初始化时应用缓存的配置，包括传感器时钟 `_freq`；设置后需初始化或重新初始化追踪模式。XCard 当前固件没有启用双缓冲，要求 `_dual_buff` 为 `0` 或 `False`，否则摄像头会异步报告控制错误并保留旧配置。其他识别模式使用各自的摄像头配置，不保证应用该接口的参数；例如 CNN 模式保持固定画面尺寸和方向。

## 从源码构建

按[仓库构建文档](../../build.md)初始化 Git 子模块，安装 Python 3、CMake、GNU Make 和 Kendryte RISC-V 交叉工具链。板型配置默认使用 `/opt/kendryte-toolchain/bin` 下的 `riscv64-unknown-elf-` 工具链，路径以实际安装位置为准。

### 迁移前检查编译环境

在实际编译固件的 Linux 机器上，可运行采集脚本，将环境信息保存到带时间戳的 `build/build-environment-*.txt`。

```sh
cd projects/labplus
sh collect_build_environment.sh
```

也可以通过第一个参数指定报告路径，例如 `sh collect_build_environment.sh /tmp/k210-build-environment.txt`。报告包含项目路径、工具版本、Python 包、Git 工作区和子模块状态。报告不会覆盖已有文件。

在实际编译固件的 Linux 终端中进入仓库根目录，记录系统、工具链、Python 依赖和源码状态。

```sh
cat /etc/os-release
uname -m
python3 --version
cmake --version
make --version
gcc --version
g++ --version
command -v riscv64-unknown-elf-gcc
riscv64-unknown-elf-gcc --version
python3 -m pip freeze
git rev-parse HEAD
git status --short
git submodule status --recursive
```

如果交叉编译器未加入 `PATH`，检查板型配置中指定的默认位置。

```sh
ls -l /opt/kendryte-toolchain/bin/riscv64-unknown-elf-gcc
/opt/kendryte-toolchain/bin/riscv64-unknown-elf-gcc --version
```

在目标 Mac 的终端检查系统版本和 CPU 架构。

```sh
uname -m
sw_vers
```

这些信息用于确认编译器可执行文件的架构和需要迁移的子模块。工具链目录可能在板型配置或本地 `.config.mk` 中被覆盖。

### 按板型编译

从仓库根目录进入 Labplus 工程。

```sh
cd projects/labplus
```

在该目录运行对应的一条命令。

| 板型 | 编译命令 |
| --- | --- |
| Owl（2.0 摄像头） | `python3 make.py -b owl build` |
| Owl 2024（3.1 摄像头） | `python3 make.py -b owl_2024 build` |
| Owl Gansu（甘肃 v1 摄像头） | `python3 make.py -b owl_gansu build` |
| Owl XCard（X-Card 配套 K210 摄像头） | `python3 make.py -b owl_xcard build` |
| Owl 2024 Box（南京实验箱） | `python3 make.py -b owl_box build` |
| Owl Dog（XGO 机器狗主控摄像头） | `python3 make.py -b owl_dog build` |
| Classroom Kit（人工智能交互实验箱） | `python3 make.py -b classroom_kit build` |
| 1956 | `python3 make.py -b 1956 build` |
| Amigo | `python3 make.py -b amigo build` |

也可以通过通用入口选择配置，例如 `python3 project.py build --config_file config_board_labplus_1956.mk`。

### 切换板型或重新生成配置

各板型使用独立的 `build/<板型>/` 目录。例如 3.1 摄像头的固件位于 `build/owl_2024/labplus.bin`，甘肃版位于 `build/owl_gansu/labplus.bin`。切换板型可直接编译，修改某个板型的配置后可清理该板型再重新编译。

```sh
python3 make.py -b owl_gansu clean
python3 make.py -b owl_gansu build
```

`clean` 删除所选板型的构建目录及其中的固件。

## 一条命令打包三分区固件

编译得到 `build/owl_2024/labplus.bin` 后，在 `projects/labplus` 目录运行以下 PowerShell 命令，为 3.1 摄像头生成 `build/owl_2024/labplus_owl_2024_package-YYYY-MM-DD.kfpkg`。日期使用打包当天的本地日期，同一天重复打包会覆盖同名文件。

```powershell
py -3 .\pack_firmware.py -b owl_2024
```

在 Linux 或 WSL 中执行同样的打包操作。

```sh
python3 pack_firmware.py -b owl_2024
```

Owl 系列脚本按板型配置将 [`spiffs/fs`](spiffs/fs/) 中的文件生成 SPIFFS 镜像，保存到对应的 `build/<板型>/maixpy_spiffs.img`，并和主程序、模型一起写入 KFlash 烧录包。`release/filesystem/<板型>/` 是旧版发布清单使用的板型资源源目录。人工智能实验箱默认直接使用归档的 [`release/source_packages/maixpy_classroom/fs.img`](release/source_packages/maixpy_classroom/fs.img)，不从源目录重新生成。单独生成镜像可在 Linux 中运行以下命令。

```sh
python3 make.py -b owl_2024 mkfs
```

### 文件系统目录与镜像

目录中的图片和资源文件是 SPIFFS 镜像的输入，真正烧录到 K210 Flash 的是生成后的 `fs.img`。人工智能实验箱的对应关系如下：

| 类型 | 路径 | 用途 |
| --- | --- | --- |
| 实验箱源目录 | [`release/filesystem/classroom_kit`](release/filesystem/classroom_kit/) | 需要重新生成镜像时使用 |
| 通用 Owl 源目录 | [`spiffs/fs`](spiffs/fs/) | Owl、Owl 2024、甘肃等板型的通用打包输入 |
| 实验箱实际镜像 | [`release/source_packages/maixpy_classroom/fs.img`](release/source_packages/maixpy_classroom/fs.img) | 默认直接放入实验箱 KFPKG，地址 `0xD00000`，大小 3 MiB |

实验箱需要从源目录重新生成镜像时，显式传入 `--fs-dir`：

```sh
python3 pack_firmware.py -b classroom_kit --fs-dir release/filesystem/classroom_kit
```

| Flash 地址 | 输入 |
| --- | --- |
| `0x000000` | 主程序，默认 `build/<板型>/labplus.bin` |
| `0x300000` | 3.1 默认使用 [模型分区镜像](k210_model/labplus_owl_2024_models_0x300000.bin) |
| `0xF00000` | 由 SPIFFS 源文件目录生成的 1 MiB 镜像 |

默认从 `tools/spiffs/mkspiffs` 源码临时编译镜像工具，Windows 通过 WSL 执行，环境需具备 Python 3、make、GCC、G++ 和已初始化的嵌套 SPIFFS 子模块。也可用 `--mkspiffs` 指定采用 MaixPy SPIFFS 格式的现成可执行文件。脚本接受 `--firmware`、`--fs-dir` 和 `--output`，已有 SPIFFS 镜像时可用 `--spiffs` 指定。

3.1 模型镜像由原来的 `0x300000_20241018.bin` 重命名而来。3.1、XCard 和甘肃 v1 默认使用下表中的模型镜像，其他 Owl 板型通过 `--models` 显式指定；也可使用该参数覆盖默认值。脚本检查分区重叠和 SPIFFS 镜像大小，主程序和模型镜像需与所选板型对应。打包命令生成文件，实际烧录由 KFlash 完成。

| 板型 | 项目内的组合模型镜像 |
| --- | --- |
| Owl（2.0） | [owl/0x300000.bin](k210_model/owl/0x300000.bin) |
| Owl 2024（3.1） | [labplus_owl_2024_models_0x300000.bin](k210_model/labplus_owl_2024_models_0x300000.bin) |
| Owl XCard | 以 [3.1 组合镜像](k210_model/labplus_owl_2024_models_0x300000.bin) 为基础，打包时清除宋体字库并写入 [CNN 数字模型](k210_model/uint8_mnist_cnn_model.kmodel) |
| Owl Gansu（甘肃 v1） | [owl_gansu/0x300000-c50000.bin](k210_model/owl_gansu/0x300000-c50000.bin) |

3.1 摄像头的 16 MiB Flash 地址、模型和字库的实际占用见 [3.1 摄像头 Flash 布局](k210_model/owl_2024_flash_layout.md)。

XCard 固件编译完成后，在工程目录打包：

```sh
python3 pack_firmware.py -b owl_xcard
```

默认使用 `build/owl_xcard/labplus.bin`，输出 `build/owl_xcard/labplus_owl_xcard_package-YYYY-MM-DD.kfpkg`。Linux 或 WSL 下可添加 `--build` 先编译固件。默认打包将 `uint8_mnist_cnn_model.kmodel` 写入 K210 Flash `0x610000`，并校验打包后的模型内容。

默认生成的 XCard SPIFFS 镜像还包含[单张开机 Logo](spiffs/owl_xcard/xcard_boot.jpg)和内置人脸库。显式指定 `--fs-dir` 或 `--spiffs` 时按指定资源生成或使用镜像，不自动添加这些资源。刷写完整文件系统镜像会替换摄像头已有文件，包含人脸、颜色和分类器数据，应先备份。

仅生成 XCard 文件系统镜像可运行 `python3 pack_firmware.py -b owl_xcard --filesystem-only`。默认输出 `build/owl_xcard/maixpy_spiffs.img`，烧录地址为 `0xF00000`。默认打包保留 XCard 使用的 `gansu.jpg` 和单张开机 Logo，排除其他板型使用的图片。指定 `--fs-dir` 时按指定目录原样生成，也可用 `--output` 指定镜像路径。

`0xC50000` 当前沿用原路标模型 `qingjiao3.kmodel`，仅作果蔬接口联调占位，正式果蔬模型后续替换；现阶段输出不能用于果蔬类别或好坏判断。替换时应核对模型输入、输出、类别与 Flash 边界，并同步调整打包脚本对原模型的校验。

XCard 不使用画布和宋体字库。默认打包在模型镜像临时副本中清空宋体区域 `[0x645000, 0x845000)`，再从 `0x610000` 写入 CNN 模型，实际占用 `[0x610000, 0x6964EC)`，其中一部分覆盖原宋体区域；保留 `0xC50000` 的原路标占位模型。3.1 原始镜像和其他版型不受影响。剩余宋体区域仍属于连续烧录的模型镜像。显式使用 `--models` 时不自动替换，必须提供在 `0x610000` 含配套 CNN 的镜像，脚本会校验。

### XCard K210 摄像头 16 MiB Flash 模型空间

`owl_xcard` 使用 16 MiB Flash，默认模型输入是 3.1 组合镜像 `labplus_owl_2024_models_0x300000.bin`。XCard 打包时清空宋体字库并在 `0x610000` 写入 CNN 模型，保留 `0xC50000` 的原路标占位模型；模型和字库仍以一个连续镜像从 `0x300000` 烧录，下表中的各地址是镜像内部固定偏移，不是相互独立的烧录分区。

| Flash 范围（左闭右开） | 空间 | 内容 |
| --- | ---: | --- |
| `[0x000000, 0x300000)` | 3 MiB | 主程序区域；实际固件长度随构建变化，打包脚本限制其不超过模型起始地址 |
| `[0x300000, 0xE2F8C8)` | 默认 11,729,096 字节 | 3.1 组合模型/字库镜像；XCard 默认包替换 `0x610000` 模型、清空剩余宋体区，并保留 `0xC50000` 原路标占位模型 |
| `[0xE2F8C8, 0xF00000)` | 853,816 字节 | 组合镜像末尾至 SPIFFS 起始地址的间隔；不属于当前组合镜像文件 |
| `[0xF00000, 0x1000000)` | 1 MiB | K210 摄像头本机 SPIFFS，挂载为 `/flash`；实际可用文件空间小于分区容量 |

组合镜像中当前可核对的固定资源如下。模型大小来自镜像资源清单；表中标出了 XCard 保留、清空或调用的资源：

| Flash 范围（左闭右开） | 大小（字节） | 资源和固件用途 |
| --- | ---: | --- |
| `[0x300000, 0x35EEA8)` | 388,776 | 人脸检测模型，`face_recognization.py` |
| `[0x380000, 0x3BD2C8)` | 250,568 | 人脸关键点模型，`face_recognization.py` |
| `[0x3D0000, 0x4290B8)` | 364,728 | 人脸特征提取模型，`face_recognization.py` |
| `[0x450000, 0x599FA8)` | 1,351,592 | 20 类 YOLO 模型，`yolo_detect.py`；标签为通用 VOC 类别，不能据此认定为需求中的果蔬模型 |
| `[0x610000, 0x6964EC)` | 550,124 | KModel v4 CNN 手写数字模型；XCard 模式 17 使用 112×112 灰度输入，默认打包写入 |
| `[0x6964EC, 0x845000)` | 1,764,116 | 原宋体区域剩余空间；XCard 默认打包时清空，仍属于连续模型镜像 |
| `[0x850000, 0xA1ACBC)` | 1,879,228 | 自学习分类器的基础特征模型，`self_learning_classifier.py` 从 `0x850000` 加载；另有 865,212 字节轻量模型文件，但默认组合镜像未证明使用它 |
| `[0xA50000, 0xBB1070)` | 1,446,000 | XCard 24×24 灰度字库，默认打包写入；后续保留空间至 `0xC50000` |
| `[0xC50000, 0xE2F8C8)` | 1,964,232 | 原路标模型 `qingjiao3.kmodel`，XCard 模式 11 当前用于果蔬接口联调的占位模型；正式果蔬模型后续替换 |

按逻辑划分，人脸识别共三项资源：共享内置模型组、离线作品标注数据、在线编程/自由创作标注数据。内置模型组由人脸检测、关键点和特征提取三个固定 Flash 区域组成。离线作品调用内置模型组并读取自己的标注数据；在线编程读取另一套标注数据。重新录入只清除当前 `workspace` 的标注数据，不会改写内置模型或另一工作区的数据。

XCard 默认使用 [24×24 灰度字库](font_assets/xcard_aa24_5000/README.md)，包含所提供字表的 4,845 个字符、原 2500 字表补充字符、提示字符及可打印 ASCII。打包写入 0xA50000。默认 `Draw_CJK_String(..., scale=1)` 按原始字格绘制，比旧 16×16 字库放大 2 倍后的字格小。白字黑描边通过 RGB565 灰度混合显示。旧单色字库镜像仍可使用原绘制路径。

同屏查看三种字号效果，可运行 [XCard K210 字号对比示例](examples/display/xcard_cjk_scale_compare.py)。

空间核对注意事项：

- XCard 手写数字使用 CNN 模式 17，从 K210 Flash 地址 `0x610000` 加载模型；旧模式 2 已停用。XCard 打包将 112×112 KModel v4 CNN 模型写入该地址，固件对模型输出计算 Softmax；3.1 默认包仍保留其模式 2 资源。
- 颜色识别使用 LAB 阈值，不占 KPU 模型地址。人脸功能由三个独立 KPU 模型组成；产品所说的“五个模型”不能直接按地址表中的行数对应。
- 人脸特征、颜色记录和自学习训练后保存的分类器数据写入摄像头本机 `/flash`。它们与 `[0x300000, 0xF00000)` 的静态模型镜像分开，但共享 1 MiB SPIFFS 文件空间。
- XCard 模式 11 通过 `KPU_KMODEL` 调用 `0xC50000` 的占位模型：当前模型输入为 `192×192×3`，摄像头采集窗口须为 `192×192`；驱动校验模型地址为 `0xC50000` 后执行分类推理并回传类别编号和分数。该接口不加载外置模型，也不使用模式 16 的 YOLO anchors。正式果蔬模型替换后须同步更新输入尺寸。
- `0x450000` 的通用 20 类 YOLO 仍由模式 3 加载。XCard 不提供旧 MNIST 模式 2，CNN 模式 17 读取 Flash `0x610000` 的 KModel v4 CNN 模型。颜色识别使用 LAB 阈值，不占 KPU 模型地址；人脸功能由三个独立 KPU 模型组成，不能按模型文件行数直接对应产品所说的“五个模型”。
- XCard 驱动保留果蔬接口联调用的 KPU 模式 11；已移除旧路标模式 10、自定义 YOLO 模式 16 和录像模式 20，以及对应模块和录像函数。上述已移除模式的旧命令会收到“不支持”错误。
- 以上是工程默认包的布局，不代表某台已烧录摄像头的当前内容。更改模型文件或地址前需重新检查镜像字节、所有固件加载地址及 16 MiB 分区边界。

XCard 不支持主控的 `canvas_init()`、`canvas_clear()` 和 `canvas_txt()`，`switcher_mode(1, ...)` 也使用画布初始化。更新摄像头固件及主控 `common/smartcamera_new.py` 后，主控会在退出当前识别模式前查询画布支持情况；XCard 返回不支持时抛出错误并保留当前模式。画布清除和文字命令异步发送，摄像头会回传控制错误，不会因此清空当前识别结果。若查询未获回复且正在识别，主控会保留当前模式并提示无法确认；不支持查询的旧版摄像头需要先复位到空闲状态，再使用原画布初始化流程。旧主控先发送模式退出命令，需更新主控驱动才能保护当前识别模式。

`owl_gansu/0x300000.bin` 包含 SPIFFS 地址范围，三分区打包时默认使用上表中的 `0x300000-c50000.bin`。在工程目录执行甘肃版打包命令：

```powershell
py -3 .\pack_firmware.py -b owl_gansu
```

Linux 使用 `python3 pack_firmware.py -b owl_gansu`。如需编译后打包，可在 Linux 或 WSL 中添加 `--build`；也可通过 `--models`、`--spiffs` 或 `--fs-dir` 指定其他输入。

### 甘肃 v1 原始固件包与模型

项目备份的 [甘肃摄像头20250825.kfpkg](k210_model/owl_gansu/甘肃摄像头20250825.kfpkg) 与原始包的 SHA-256 一致：`f0b236e57acd4f4871838be6d58884e8f01eab7affe7f94d67d13f4c4c15d8b6`。原包的烧录清单包含三个分区：

| Flash 地址 | 包内文件 | 大小 |
| --- | --- | ---: |
| `0x000000` | `labplus.bin` | 1,645,443 字节；清单设置 `sha256Prefix=true` |
| `0x300000` | `0x300000-c50000.bin` | 11,729,096 字节；模型与字库合并镜像 |
| `0xF00000` | `maixpy_spiffs.img` | 1,048,576 字节；SPIFFS 文件系统镜像 |

根据合并镜像与项目文件的字节比对，以下资源位于对应 Flash 地址；它们是合并镜像中的内容，原包清单并未将它们列为独立烧录项。

| Flash 地址 | 已核对的资源 |
| --- | --- |
| `0x300000` | 人脸检测模型 |
| `0x380000` | 人脸关键点模型 |
| `0x3D0000` | 人脸特征提取模型 |
| `0x450000` | `3_2.kmodel` |
| `0x650000` | `3_3.kmodel` |
| `0x850000` | 自学习模型 `sipeed_learn_model` |
| `0xA50000` | Noto 中文字库 |
| `0xC50000` | 路标模型 `qingjiao3` |

甘肃 v1 默认不使用 MNIST，原包没有配套打包该模型。虽然 [mnist.py](builtin_py/labplus_owl_gansu/mnist.py) 中保留了从 `0x610000` 加载模型的代码，但原包该地址的内容不是项目中的 MNIST 模型，不应作为可用的甘肃版 MNIST 功能。原包 `0x645000` 处也不匹配项目中的 `songti.Dzk` 字库；[画布文字接口](builtin_py/labplus_owl_gansu/labplus.py) 使用该地址时需要单独核对资源及 Flash 地址冲突。

### 人工智能交互实验箱一键编译打包

在 Linux 或 WSL 中进入 `projects/labplus`，使用一条命令编译 `classroom_kit` 固件、生成文件系统镜像并打包 KFPKG：

```sh
python3 pack_firmware.py -b classroom_kit --build
```

脚本先执行 `make.py -b classroom_kit build`，默认直接使用归档的 [`fs.img`](release/source_packages/maixpy_classroom/fs.img)，并按 [实验箱烧录清单](release/labplus_classroom_kit_manifest.json) 输出 `build/classroom_kit/labplus_classroom_kit_package-YYYY-MM-DD.kfpkg`。包内包含主程序、字库、三个独立模型和文件系统，地址与[原始 KFPKG 备份](release/source_packages/maixpy_classroom/README.md)一致。省略 `--build` 时，脚本使用已有的 `build/classroom_kit/labplus.bin` 直接打包。需要从文件目录重新生成镜像时，显式传入 `--fs-dir release/filesystem/classroom_kit`。

## 启动与代码位置

- [main/src/main.cpp](main/src/main.cpp) 调用 MaixPy 的 `maixpy_main()`。[MaixPy 启动代码](../../components/micropython/port/src/maixpy_main.c) 初始化硬件和 MicroPython，挂载 Flash、尝试挂载 SD 卡，再执行固化的 `_boot.py`。
- [builtin_py/](builtin_py/) 保存各板型的启动脚本和外设封装。以标准 Owl 为例，[`_boot.py`](builtin_py/labplus_owl/_boot.py) 导入 [`labplus.py`](builtin_py/labplus_owl/labplus.py)，启动 `AICamera` 并进入 UART 监听。相机、KPU 模型、颜色、二维码、语音和显示功能从这里接入。
- 当前 MaixPy 启动实现只有在固化 `_boot.py` 返回非零且未进入 IDE 调试模式时才尝试执行文件系统的 `boot.py`。处于友好 REPL 模式时还会尝试执行 `main.py`。
- [examples/](examples/) 包含相机、视觉、显示、音频和板级测试示例。[release/](release/) 保存烧录清单、SPIFFS 输入资源、模型和字库。

## 当前发布限制

- 旧版 `make.py pack` 的清单映射只有 1956、Owl、Classroom Kit，并且引用的 `tools/kfpkg/make_kfpkg.py` 在当前仓库中缺失。三分区打包使用 `pack_firmware.py`。
- 标准 Owl 的 [烧录清单](release/labplus_owl_manifest.json) 与固件读取地址有差异。下表记录当前源码中的两个值，制作可用烧录包前需核对对应板型的完整 Flash 布局。

| 资源 | 标准 Owl 清单地址 | 标准 Owl 固件地址 |
| --- | --- | --- |
| SPIFFS | `0xD00000` | [`0xF00000`](config_board_labplus_owl.mk#L135) |
| 中文字库 | `0x400000` | [`0xA50000`](builtin_py/labplus_owl/display.py#L39) |
| MNIST | `0x600000` | [`0x610000`](builtin_py/labplus_owl/mnist.py#L16) |

`make.py flash` 固定使用 Linux 串口 `/dev/ttyCH343USB0`，写入所选板型目录下的 `labplus.bin`。模型、字库和 SPIFFS 镜像需要按板型布局单独写入，或由核对过的烧录包统一写入。
