# XCard 摄像头开机 Logo

默认使用 [xcard_boot.jpg](../../spiffs/owl_xcard/xcard_boot.jpg)，尺寸为 320×240，采用非渐进 JPEG。图片来自提供的开机图像。

LCD 初始化后立即显示 Logo。摄像头传感器初始化可能改变屏幕内容，因此初始化后再次显示同一张图。显示完成后释放图片对象并执行垃圾回收。后续识别画面可正常更新屏幕。

固件读取 /flash/gansu.jpg。文件缺失或显示失败时显示蓝底文字。工厂 LCD 测试结束时也恢复 Logo。

默认打包会将 xcard_boot.jpg 写为 XCard 文件系统镜像中的 gansu.jpg，沿用原有静态开机图片路径。镜像不包含旧的 xboot0.jpg 至 xboot11.jpg。显式使用 --fs-dir 或 --spiffs 时按指定内容处理。仅生成文件系统镜像可运行 python3 pack_firmware.py -b owl_xcard --filesystem-only，默认输出 build/owl_xcard/maixpy_spiffs.img，烧录地址为 0xF00000。

完整刷写文件系统会替换设备上的用户数据，操作前请备份。也可通过设备文件传输将图片以 gansu.jpg 为名复制到 /flash/。若设备仍运行旧版多帧固件，请先备份并移除 /flash/xboot0.jpg，避免继续播放旧动画。固件代码更新可随下次编译生效。

模拟测试可运行 py -3 -m unittest discover -s projects/labplus/tests -p 'test_xcard_boot_logo.py' 和同目录下的 test_xcard_boot_pack.py。实际显示、启动耗时及串口连接仍需实机确认。
