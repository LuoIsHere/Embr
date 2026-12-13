"""Simplified Chinese interface text: English key -> translation.

Keys are the English source text; formatted strings use template keys with {0}, {1}…
(i18n.template_key). Words kept in English (PASS, Flash, chip names, esptool modes…) stay
English inside the translations."""

TEXT: dict[str, str] = {
    # ---- checks (app.checklist, core.flasher.checks) ----
    "Chip / revision / size / security": "芯片 / 版本 / 容量 / 安全",
    "checked after connecting": "连接后检查",
    "the firmware is for {0}, the board is {1}": "固件适用于 {0}，设备是 {1}",
    "No address overlap": "地址无重叠",
    "Entry layout": "条目布局",
    "enable at least one entry for {0}": "请为 {0} 至少勾选一个条目",
    "enable at least one entry": "请至少勾选一个条目",
    "No entries enabled": "没有勾选的条目",
    "File missing": "文件缺失",
    "{0}: not found at the recorded path. Re-locate or remove the entry.": (
        "{0}：在记录的路径下找不到。请重新定位或删除该条目。"
    ),
    "Needs confirmation": "需确认",
    "{0}: content on disk differs from the recorded hash. Review the entries, then confirm.": (
        "{0}：磁盘上的内容与记录的 hash 不一致。请核对条目后确认。"
    ),
    "Files match": "文件一致",
    "1 file: name, path and hash match the records": "1 个文件：名称、路径与 hash 均与记录一致",
    "{0} files: name, path and hash match the records": (
        "{0} 个文件：名称、路径与 hash 均与记录一致"
    ),
    "Build resolved": "构建已解析",
    "Reset policy adjusted to connection": "复位策略已按连接类型调整",
    "Reset policy": "复位策略",
    "{0} has no enabled entries": "{0} 没有勾选的条目",
    "No MCU set for {0}": "未为 {0} 设置 MCU",
    "Enabled entries are for different MCUs: {0}": "勾选的条目适用于不同的 MCU：{0}",
    "{0} cannot be merged now: {1}": "{0} 暂时不能合成：{1}",
    "{0}: not in the firmware's folder {1}": "{0}：不在固件文件夹 {1} 中",
    "Entries of {0} come from its build folder; archive this version or create a fixed firmware to add files": (
        "{0} 的条目来自其构建目录；如需添加文件，请归档此版本或新建固定型固件"
    ),
    "{0} has no address": "{0} 没有地址",
    "{0}: flash size unknown; set it to pad the image": (
        "{0}：flash 容量未知；要填充镜像请先设置容量"
    ),
    "{0} not found": "找不到 {0}",
    "{0} is older than {1}": "{0} 的修改时间早于 {1}",
    "{0} cannot be read ({1})": "无法读取 {0}（{1}）",
    "{0} lacks extra.flash_images or extra.application_offset": (
        "{0} 缺少 extra.flash_images 或 extra.application_offset"
    ),
    "{0} has a malformed flash_images entry": "{0} 中有格式错误的 flash_images 条目",
    "{0} lists missing files: {1}": "{0} 列出的文件不存在：{1}",
    "pio was not found (install PlatformIO or add it to PATH)": (
        "找不到 pio（请安装 PlatformIO 或将其加入 PATH）"
    ),
    "The build output is still being written; flash again in a moment.": (
        "构建产物仍在写入；请稍后再烧录。"
    ),
    "The build output changed moments ago; waiting for it to settle.": (
        "构建产物刚刚有变化，正在等待写入完成。"
    ),
    "{0} is older than the files it is built from. If no build is running, the last build "
    "may have been interrupted or those files changed after it; rebuild the project.": (
        "{0} 比生成它的文件旧。如果当前没有在构建，可能是上次构建被中断，"
        "或这些文件在构建后被改动；请重新构建工程。"
    ),
    "{0} changed since it was shown ({1}); review it and press Flash again.": (
        "{0} 在显示（{1}）之后已变化；请核对后再按 Flash。"
    ),
    "This firmware type cannot be resolved here": "此类型的固件无法在此解析",
    "No build folder": "没有构建目录",
    "{0}: build output not found": "{0}：找不到构建产物",
    "No PlatformIO project and env": "没有 PlatformIO 工程与 env",
    "more than one partition table is enabled": "勾选了多个分区表",
    "{0} is not a partition table": "{0} 不是分区表",
    "{0}: partition '{1}' not found": "{0}：找不到分区“{1}”",
    "{0} ({1} bytes) does not fit partition '{2}' ({3})": ("{0}（{1} 字节）放不进分区“{2}”（{3}）"),
    "{0} and {1} overlap": "{0} 与 {1} 地址重叠",
    "{0} ends at {1}, beyond the flash size": "{0} 结束于 {1}，超出 flash 容量",
    "{0}: flash encryption is enabled in this project; Embr does not support it": (
        "{0}：此工程启用了 flash 加密，Embr 不支持"
    ),
    "{0}: expected a JSON object": "{0}：应为 JSON 对象",
    "flash_files: bad entry for {0}": "flash_files：{0} 的条目无效",
    "flash_files: {0} is not an address": "flash_files：{0} 不是地址",
    "{0} lists no flash files": "{0} 没有列出要烧录的文件",
    "{0} is not a .pio/build/<env> folder of a PlatformIO project": (
        "{0} 不是 PlatformIO 工程的 .pio/build/<env> 文件夹"
    ),
    "{0} has no {1}": "{0} 中没有 {1}",
    "{0} in {1} does not declare [env:{2}]": "{1} 中的 {0} 没有声明 [env:{2}]",
    "pio project config printed no JSON ({0})": "pio project config 没有输出 JSON（{0}）",
    "pio project config printed unexpected JSON": "pio project config 输出的 JSON 格式不符",
    "pio did not answer within {0} s": "pio 在 {0} 秒内没有响应",
    "pio could not be started: {0}": "无法启动 pio：{0}",
    "pio exited with code {0}: {1}": "pio 退出，代码 {0}：{1}",
    "framework package not found: {0} has no {1}": "找不到框架包：{0} 中没有 {1}",
    "{0}: no build output": "{0}：没有构建产物",
    "{0} no longer declares [env:{1}]": "{0} 已不再声明 [env:{1}]",
    "{0}; the build folder was scanned instead": "{0}；已改为扫描构建目录",
    "{0}: a merged image; left out": "{0}：合成镜像，未加入",
    "listed at 0x{0}; the {1} image belongs at 0x{2} (the listed address is used)": (
        "列出的地址为 0x{0}；{1} 镜像应位于 0x{2}（使用列出的地址）"
    ),
    "PlatformIO writes {0} at 0x{1}; placed at the otadata partition (0x{2})": (
        "PlatformIO 将 {0} 写到 0x{1}；此处放在 otadata 分区（0x{2}）"
    ),
    "{0}: not recognized; left out": "{0}：无法判断类型，未加入",
    "{0}: an older app image; {1} is used": "{0}：较旧的 app 镜像，已改用 {1}",
    "{0} left out: the partition table has no otadata partition": (
        "未加入 {0}：分区表中没有 otadata 分区"
    ),
    "{0} was not found in any framework package; a blank otadata is used": (
        "所有框架包中都找不到 {0}；改用空白 otadata"
    ),
    "flash settings differ: bootloader {0}, app {1} (the bootloader's are used)": (
        "flash 参数不一致：bootloader 为 {0}，app 为 {1}（采用 bootloader 的）"
    ),
    "{0}: bad flash_files entry {1}": "{0}：flash_files 条目 {1} 无效",
    "{0}: file missing": "{0}：文件缺失",
    "{0}: cannot be read as {1}": "{0}：无法按 {1} 读取",
    "the build output has no app image": "构建产物中没有 app 镜像",
    "Target chip: {0} -> {1}": "目标芯片：{0} -> {1}",
    "chips differ: the build declares {0}; image headers: {1}": "芯片不一致：构建声明 {0}；镜像头：{1}",
    "chips differ: the build declares {0}": "芯片不一致：构建声明 {0}",
    "chips differ: image headers: {0}": "芯片不一致：镜像头：{0}",
    "ESP-IDF versions differ: the build uses {0}; image headers: {1}": (
        "ESP-IDF 版本不一致：构建使用 {0}；镜像头：{1}"
    ),
    "ESP-IDF versions differ: image headers: {0}": "ESP-IDF 版本不一致：镜像头：{0}",
    "configured target: {0}, build output: {1}. The target was switched; rebuild the project.": (
        "配置的目标芯片：{0}，构建产物：{1}。目标已切换，请重新编译工程。"
    ),
    "The group may need adjusting": "分组可能需要调整",
    "ESP-IDF: {0} -> {1}": "ESP-IDF：{0} -> {1}",
    "Flash: {0} -> {1}": "flash 参数：{0} -> {1}",
    "Reset: {0} -> {1}": "复位：{0} -> {1}",
    "Partition table content changed": "分区表内容已变化",
    "New file: {0}": "新文件：{0}",
    "{0}: chip revision {1} -> {2}": "{0}：芯片版本 {1} -> {2}",
    "{0}: address {1} -> {2} (manual address {3} kept)": (
        "{0}：地址 {1} -> {2}（保留手动地址 {3}）"
    ),
    "{0}: address {1} -> {2}": "{0}：地址 {1} -> {2}",
    "{0}: content changed": "{0}：内容已变化",
    "Removed: {0}": "已移除：{0}",
    "App file renamed: {0} -> {1}": "应用文件已改名：{0} -> {1}",
    "{0}: your changes no longer match a file and are dropped": (
        "{0}：所做的修改已无对应的文件，将被丢弃"
    ),
    "{0}: manual address {1} dropped on confirmation": "{0}：手动地址 {1} 将在确认时丢弃",
    "{0}: manual address {1} kept; check it": "{0}：手动地址 {1} 已保留，请核对",
    "{0} is enabled; Embr does not flash such chips, use esptool / espsecure": (
        "{0} 已启用；Embr 不烧录此类芯片，请使用 esptool / espsecure"
    ),
    "secure download mode, flash encryption and secure boot are off": (
        "安全下载模式、flash 加密与安全启动均未启用"
    ),
    "chip mismatch: the board is {0}, the firmware is for {1}": "芯片不符：设备是 {0}，固件适用于 {1}",
    "chip mismatch: the board is {0}, the firmware is for {1}; images for another chip: {2}": (
        "芯片不符：设备是 {0}，固件适用于 {1}；适用于其他芯片的镜像：{2}"
    ),
    "chip mismatch: the board is {0}; images for another chip: {1}": (
        "芯片不符：设备是 {0}；适用于其他芯片的镜像：{1}"
    ),
    "{0} requires chip revision {1} or higher, chip is {2}": "{0} 要求芯片版本 {1} 或更高，芯片为 {2}",
    "{0} requires chip revision {1} or lower, chip is {2}": "{0} 要求芯片版本 {1} 或更低，芯片为 {2}",
    "{0} requires chip revision {1} to {2}, chip is {3}": "{0} 要求芯片版本 {1} 至 {2}，芯片为 {3}",
    "before={0} -> no-reset: on USB-OTG the chip only appears in ROM download mode, it cannot be reset into it": (
        "before={0} -> no-reset：USB-OTG 下芯片只在 ROM 下载模式中出现，无法通过复位进入"
    ),
    "after=hard-reset -> watchdog-reset: on USB-Serial/JTAG an RTS reset may leave the chip in download mode": (
        "after=hard-reset -> watchdog-reset：USB-Serial/JTAG 下 RTS 复位可能使芯片停留在下载模式"
    ),
    "before=usb-reset -> default-reset: not a USB-Serial/JTAG port": (
        "before=usb-reset -> default-reset：此端口不是 USB-Serial/JTAG"
    ),
    "after=watchdog-reset -> hard-reset: not a native USB port": (
        "after=watchdog-reset -> hard-reset：此端口不是原生 USB"
    ),
    "{0}: board, firmware and images agree": "{0}：设备、固件与镜像一致",
    "chip {0}, all entries in range": "芯片版本 {0} 在所有条目支持的范围内",
    "{0} (revision unknown)": "{0}（芯片版本未知）",
    "flash size could not be detected": "无法检测 flash 容量",
    "firmware declares {0}, board has {1}": "固件声明 {0}，设备为 {1}",
    "board has {0}": "设备 flash 容量为 {0}",
    "partition table ends at {0}, beyond {1}": "分区表结束于 {0}，超出 {1}",
    "{0} ends at {1}, beyond {2}": "{0} 结束于 {1}，超出 {2}",
    "all entries fit in {0}": "全部条目都在 {0} 以内",
    "{0}: file missing ({1})": "{0}：文件缺失（{1}）",
    "{0}: content changed since it was checked": "{0}：核对后内容已变化",
    "1 file: name, path and hash match": "1 个文件：名称、路径与 hash 一致",
    "{0} files: name, path and hash match": "{0} 个文件：名称、路径与 hash 一致",
    "nothing to merge": "没有可合成的条目",
    "{0} at {1} is below the start offset {2}": "{0} 位于 {1}，低于起始偏移 {2}",
    # ---- right panel (ui.connection) ----
    "UART bridge": "UART 桥",
    "serial port": "串口",
    "Click to dismiss": "点击关闭",
    "Connect && identify": "连接并识别",
    "Available after Connect & identify on this port": "在此端口连接并识别后可用",
    "Erase flash…": "擦除 flash…",
    "Read flash…": "读取 flash…",
    "Board log": "设备日志",
    "Flash, erase and read operations on this board (logs/boards/<MAC>.log)": (
        "此设备的烧录、擦除与读取记录（logs/boards/<MAC>.log）"
    ),
    "Port": "端口",
    "Baud": "波特率",
    "Checks": "检查",
    "Erase the whole flash before flashing": "烧录前擦除整片 flash",
    "Erase the whole flash before writing. All data on the flash is cleared, including NVS (Wi-Fi credentials and other stored data). Saved with the firmware.": (
        "写入前擦除整片 flash。flash 上的全部数据都会被清除，包括 NVS（Wi-Fi 凭据和其他已保存的数据）。此设置随固件保存。"
    ),
    "Idle": "空闲",
    "No serial port found": "未找到串口",
    "unavailable": "不可用",
    "not applicable": "不适用",
    "Native USB: baud rate not applicable": "原生 USB：波特率不适用",
    "Not identified yet. After identifying, firmware for other chips is dimmed in the sidebar.": (
        "尚未识别。识别后，侧栏中适用于其他芯片的固件会变灰。"
    ),
    "secure download mode": "安全下载模式",
    "flash encryption": "flash 加密",
    "secure boot": "安全启动",
    "in download mode": "处于下载模式",
    ", ": "、",
    "; ": "；",
    "{0}: {1}. {2}": "{0}：{1}。{2}",
    "reset, running": "已复位，正在运行",
    "Chip": "芯片",
    "Chip revision": "芯片版本",
    "Header flash size": "镜像头 flash 容量",
    "Flash capacity": "flash 容量",
    "Flash": "Flash",
    "Flash size": "flash 容量",
    "{0} (detected)": "{0}（检测值）",
    "Security": "安全",
    "none (SDM / encryption / secure boot off)": "无（SDM / 加密 / 安全启动均未启用）",
    "Link": "连接类型",
    "State": "状态",
    "Identified": "已识别",
    "{0} · port released": "{0} · 端口已释放",
    "Select a firmware in the sidebar to run checks and flash.": (
        "在侧栏中选择固件后即可检查并烧录。"
    ),
    # ---- dialogs ----
    "Cancel": "取消",
    "Import into Embr as a firmware": "作为固件导入 Embr",
    "Close": "关闭",
    "Standalone (no project)": "独立（不属于任何项目）",
    "Place in": "放入",
    "Group": "分组",
    "(ungrouped)": "（未分组）",
    "New firmware": "新建固件",
    "Create": "创建",
    "e.g. S3-main-v1.3 (default: the first file added)": "例如 S3-main-v1.3（默认：第一个加入的文件名）",
    "Name": "名称",
    "Fixed firmware: add entries by hand afterwards. Reset policy is copied from the project defaults; standalone firmware use default-reset / hard-reset.": (
        "固定型固件：之后手动添加条目。复位策略取自项目默认值；独立固件使用 default-reset / hard-reset。"
    ),
    "New project": "新建项目",
    "e.g. 500_roller_hmi": "例如 500_roller_hmi",
    "hardware revision, purpose…": "硬件版本、用途…",
    "Name (unique)": "名称（不可重复）",
    "Notes": "备注",
    "Defaults for new firmware: before=default-reset · after=hard-reset": (
        "新固件的默认值：before=default-reset · after=hard-reset"
    ),
    "Move firmware": "移动固件",
    "Move": "移动",
    "Only the project and the group change; entries, files and records stay as they are. Or drag the firmware in the sidebar.": (
        "只改变所在的项目与分组，条目、文件与记录保持不变。也可以在侧栏中拖动固件。"
    ),
    "Settings": "设置",
    "auto-detect (now: {0})": "自动检测（当前：{0}）",
    "auto-detect (nothing found)": "自动检测（未找到）",
    "Browse…": "浏览…",
    "Framework package": "框架包",
    "PlatformIO framework package (the framework-arduinoespressif32 folder that boot_app0.bin of Arduino firmware comes from). Empty: auto-detect. A firmware can override it on its Parameters tab.": (
        "PlatformIO 框架包（Arduino 固件的 boot_app0.bin 所在的 "
        "framework-arduinoespressif32 文件夹）。留空：自动检测。单个固件可在其参数页另行指定。"
    ),
    "Program folder": "程序文件夹",
    "Data, logs and settings (portable: inside the program folder, not configurable)": (
        "数据、日志与设置（便携：位于程序文件夹内，不可更改）"
    ),
    "About Embr": "关于 Embr",
    "Embr {0} · built-in esptool {1} · GPL-3.0-or-later": (
        "Embr {0} · 内置 esptool {1} · GPL-3.0-or-later"
    ),
    "Build time: {0}": "构建时间：{0}",
    "development build": "开发构建",
    "Repository: {0}": "代码仓库：{0}",
    "Releases: {0}": "发布页面：{0}",
    "Interface font: HarmonyOS Sans (Copyright 2021 Huawei Device Co., Ltd.), used under the HarmonyOS Sans Fonts License Agreement.": (
        "界面字体：HarmonyOS Sans（Copyright 2021 Huawei Device Co., Ltd.），"
        "依据 HarmonyOS Sans Fonts License Agreement 使用。"
    ),
    "Third-party notices: THIRD_PARTY_NOTICES in the program folder.": (
        "第三方声明：见程序文件夹中的 THIRD_PARTY_NOTICES。"
    ),
    "Import ESP-IDF build": "导入 ESP-IDF 构建",
    "Import": "导入",
    "e.g. D:\\work\\my_project\\build": "例如 D:\\work\\my_project\\build",
    "Build folder (contains flasher_args.json)": "构建目录（含 flasher_args.json）",
    "Use the build folder": "改用构建目录",
    "Show that firmware": "转到该固件",
    "The firmware follows the build: entries, chip, flash settings and reset modes are read from it each time. Rebuilds that only change file contents are followed automatically; other changes need confirming.": (
        "固件跟随构建：每次都从构建产物读取条目、芯片、flash 参数与复位策略。"
        "重新编译后只有文件内容变化时自动跟随；其他变化需要确认。"
    ),
    "<b>This is the project folder.</b> Pick its build folder, which contains flasher_args.json: {0}": (
        "<b>此为工程文件夹。</b>请选择含 flasher_args.json 的构建目录：{0}"
    ),
    "<b>'{0}' already follows this build folder.</b> A build folder is followed by one firmware only.": (
        "<b>“{0}”已在跟随此构建目录。</b>一个构建目录只能被一个固件跟随。"
    ),
    "{0} · {1} · ESP-IDF {2} · {3} {4} {5}<br>{6}": "{0} · {1} · ESP-IDF {2} · {3} {4} {5}<br>{6}",
    "Build folder": "构建目录",
    "Import PlatformIO build": "导入 PlatformIO 构建",
    "e.g. D:\\work\\my_project\\.pio\\build\\esp32dev": "例如 D:\\work\\my_project\\.pio\\build\\esp32dev",
    "Env build folder (.pio\\build\\<env>)": "env 构建目录（.pio\\build\\<env>）",
    "Use this env": "改用此 env",
    "Envs (each checked env becomes a firmware named after it)": (
        "env（每个勾选的 env 生成一个以它命名的固件）"
    ),
    "Each firmware follows its env's build output: entries and flash settings are read from the files PlatformIO wrote. Embr never builds; when the board or the files change, it tells you. Rebuilds that only change file contents are followed automatically; other changes need confirming.": (
        "每个固件跟随其 env 的构建产物：条目与 flash 参数读取自 PlatformIO 生成的文件。"
        "Embr 不会编译；board 设置或文件变化时会给出提示。"
        "重新编译后只有文件内容变化时自动跟随；其他变化需要确认。"
    ),
    "<b>This is the project folder.</b> Pick an env build folder under .pio\\build: {0}": (
        "<b>此为工程文件夹。</b>请选择 .pio\\build 下的 env 构建目录：{0}"
    ),
    "Use {0}": "改用 {0}",
    "Reading the PlatformIO project…": "正在读取 PlatformIO 工程…",
    "Project {0}": "工程 {0}",
    "pio project config failed: {0}. Boards are unknown and the board check is skipped.": (
        "pio project config 执行失败：{0}。board 未知，跳过 board 检查。"
    ),
    "{0} · not built": "{0} · 未构建",
    "{0} · already followed by '{1}'": "{0} · 已被“{1}”跟随",
    "Env build folder": "env 构建目录",
    "board unknown": "board 未知",
    "chip unknown": "芯片未知",
    "Archive this version": "归档此版本",
    "Archive": "归档",
    "A new archived firmware is created next to <b>{0}</b>, which stays as it is. Files copied into data/archive/:{1}": (
        "将在 <b>{0}</b> 旁边新建一个归档型固件，原固件保持不变。复制到 data/archive/ 的文件：{1}"
    ),
    "Clean archive": "清理归档",
    "Delete files": "删除文件",
    "The archive holds 1 file ({0} bytes).": "归档区共有 1 个文件（{0} 字节）。",
    "The archive holds {0} files ({1} bytes).": "归档区共有 {0} 个文件（{1} 字节）。",
    "{0} ({1} bytes)": "{0}（{1} 字节）",
    "{0}… {1} bytes, archived {2}": "{0}… {1} 字节，归档于 {2}",
    "1 file is kept because firmware or their versions use it: {0}. Delete the listed firmware or clean their versions to free it.": (
        "1 个文件因被固件或其历史版本使用而保留：{0}。删除所列固件或清理其版本后即可释放。"
    ),
    "{0} files are kept because firmware or their versions use them: {1}. Delete the listed firmware or clean their versions to free them.": (
        "{0} 个文件因被固件或其历史版本使用而保留：{1}。删除所列固件或清理其版本后即可释放。"
    ),
    "{0} (1 file)": "{0}（1 个文件）",
    "{0} ({1} files)": "{0}（{1} 个文件）",
    "<br>…and {0} more": "<br>…另有 {0} 项",
    "<b>Delete 1 file ({0} bytes) that no firmware refers to?</b> This cannot be undone.{1}": (
        "<b>删除 1 个没有固件引用的文件（{0} 字节）？</b>此操作无法撤销。{1}"
    ),
    "<b>Delete {0} files ({1} bytes) that no firmware refers to?</b> This cannot be undone.{2}{3}": (
        "<b>删除 {0} 个没有固件引用的文件（{1} 字节）？</b>此操作无法撤销。{2}{3}"
    ),
    "<b>Nothing to clean:</b> every archived file is in use.": (
        "<b>没有可清理的文件：</b>所有归档文件都在使用中。"
    ),
    "Merge to .bin": "合成为 .bin",
    "Merge": "合成",
    "Start offset (hex)": "起始偏移（十六进制）",
    "Pad to the whole flash size": "填充到整片 flash 容量",
    "Save as": "保存为",
    "Gaps are filled with 0xFF, so every partition inside the written range is overwritten (for example, the NVS partition of the default layout is cleared). A padded image overwrites the whole flash.": (
        "间隙用 0xFF 填充，写入范围内的分区都会被覆盖（例如默认分区布局中的 NVS 分区会被清空）。"
        "填充到整片的镜像会覆盖整片 flash。"
    ),
    "The start offset is not a hex number.": "起始偏移不是十六进制数。",
    "Save merged image": "保存合成镜像",
    "Merged image size: {0} ({1} bytes)": "合成后大小：{0}（{1} 字节）",
    "Binary files (*.bin)": "二进制文件 (*.bin)",
    "Erase flash": "擦除 flash",
    "Erase the whole flash of the {0} on <b>{1}</b> (MAC {2})?": (
        "擦除 <b>{1}</b> 上 {0} 的整片 flash（MAC {2}）？"
    ),
    "Everything is cleared, including NVS (Wi-Fi credentials and other stored data); the firmware on the board will no longer start. A record is kept.": (
        "所有内容都会被清除，包括 NVS（Wi-Fi 凭据和其他已保存的数据）；设备上的固件将无法启动。会保留一条记录。"
    ),
    "Read flash": "读取 flash",
    "Read": "读取",
    "Whole flash ({0})": "整片 flash（{0}）",
    "Whole flash (size not detected)": "整片 flash（未检测到容量）",
    "Start address (hex)": "起始地址（十六进制）",
    "Size (hex)": "大小（十六进制）",
    "When imported, the content is also kept in the archive as a new fixed firmware with one merged entry. A dump includes NVS and may contain Wi-Fi credentials and other secrets.": (
        "导入后，内容还会存入归档区，生成一个含单个 merged 条目的固定型固件。"
        "读出的内容包含 NVS，可能含有 Wi-Fi 凭据等敏感数据。"
    ),
    "Save flash content": "保存 flash 内容",
    "Replace file": "替换文件",
    "<b>{0}</b> already exists in {1}. Replace it?": "<b>{0}</b> 已存在于 {1}。是否替换？",
    "Used by firmware {0}, which will show 'content changed' after the replacement.": "此文件被固件 {0} 使用，替换后会显示“内容已变化”。",
    "Save as is a folder; enter a file name.": "“保存为”是一个文件夹，请填写文件名。",
    "{0} is a folder; enter a file name": "{0} 是一个文件夹，请填写文件名",
    "Replace": "替换",
    # ---- window frame, log, project view, sidebar ----
    "Menu": "菜单",
    "Hide sidebar (Ctrl+B)": "隐藏侧栏（Ctrl+B）",
    "Minimize": "最小化",
    "Maximize": "最大化",
    "Restore": "还原",
    "Copy": "复制",
    "Equivalent command": "等效命令",
    "Copied": "已复制",
    "Show sidebar (Ctrl+B)": "显示侧栏（Ctrl+B）",
    "Pin sidebar": "固定侧栏",
    "Unpin sidebar": "取消固定侧栏",
    "The window is too narrow to pin the sidebar.": "窗口过窄，无法固定侧栏。",
    "Expand": "展开",
    "Log folder": "日志文件夹",
    "Log": "日志",
    "unique across all projects": "在所有项目中唯一",
    "Defaults for new firmware": "新固件的默认值",
    "Groups": "分组",
    "Delete project…": "删除项目…",
    "copied once when a firmware is created here; changing them later does not touch existing firmware": (
        "仅在此处新建固件时复制一次；之后修改不影响已有固件"
    ),
    "no groups yet": "尚无分组",
    "Remove": "移除",
    "Remove group (its firmware becomes ungrouped)": "移除分组（其中的固件改为未分组）",
    "{0} firmware": "{0} 个固件",
    "new group, e.g. Main board": "新分组，例如：主板",
    "Add": "添加",
    "Groups are display folders inside this project. Drag a firmware onto a group in the sidebar to move it there; drop it on the project name to make it ungrouped.": (
        "分组是项目内用于展示的文件夹。在侧栏中将固件拖到分组上即可移入；拖到项目名上则改为未分组。"
    ),
    "Ungrouped": "未分组",
    "{0} firmware in it will stay in the project as <b>Ungrouped</b>. Nothing is deleted.": (
        "其中的 {0} 个固件会留在项目中，改为<b>未分组</b>。不会删除任何内容。"
    ),
    "The group is empty.": "该分组为空。",
    "Remove group": "移除分组",
    "Remove the group <b>{0}</b> from {1}?": "从 {1} 中移除分组 <b>{0}</b>？",
    "Delete project": "删除项目",
    "Delete <b>{0}</b>? By default its {1} firmware become standalone.": (
        "删除 <b>{0}</b>？默认情况下，其中的 {1} 个固件会变为独立固件。"
    ),
    "Archived files are kept (use Clean archive to remove the ones no firmware refers to); flash records are not affected.": (
        "归档文件会保留（可用“清理归档”删除没有固件引用的文件）；烧录记录不受影响。"
    ),
    "Also delete all firmware in this project": "同时删除此项目中的所有固件",
    "Search": "搜索",
    "multi": "多芯片",
    "(no matches)": "（无匹配项）",
    "Manual order": "手动排序",
    "Recently used": "最近使用",
    "Recently flashed": "最近烧录",
    "Date added": "添加时间",
    "Sort: {0}": "排序：{0}",
    "New   firmware · project": "新建   固件 · 项目",
    "New": "新建",
    "fixed, add entries by hand": "固定型，手动添加条目",
    "Import ESP-IDF build…": "导入 ESP-IDF 构建…",
    "follows a build folder": "跟随一个构建目录",
    "Import PlatformIO build…": "导入 PlatformIO 构建…",
    "follows the build folders of PlatformIO envs": "跟随 PlatformIO env 的构建目录",
    "PROJECTS": "项目",
    "(no groups, no firmware)": "（没有分组，也没有固件）",
    "empty": "空",
    "STANDALONE FIRMWARE": "独立固件",
    "(none — drop firmware here to detach it from its project)": (
        "（无——将固件拖到此处即可脱离其项目）"
    ),
    "flashing": "正在烧录",
    "{0}\nNot for the identified board: {1}": "{0}\n不适用于已识别的设备：{1}",
    # ---- main window ----
    "Done": "完成",
    "Refused": "已拒绝",
    "Failed": "失败",
    "Cancelled": "已取消",
    "(identify the board, or add entries with addresses, to see the command)": (
        "（识别设备，或添加带地址的条目后，即可显示命令）"
    ),
    "Flashed and verified. If the board did not restart on its own (usually when download mode was entered by hand), reset it manually.": (
        "已烧录并校验。如果设备没有自行重启（通常是手动进入下载模式的情况），请手动复位。"
    ),
    "Identified. The chip stays in download mode so the next flash can start right away; reset the board to return to its application.": (
        "已识别。芯片停在下载模式，下一次烧录可以立即开始；复位设备即可返回应用程序。"
    ),
    "Connect & identify this board first; Flash becomes available when no check refuses.": (
        "请先连接并识别此设备；没有检查项拒绝时，Flash 即可用。"
    ),
    "Flashing is refused by the checks above: {0}.": "上方的检查项拒绝烧录：{0}。",
    "Connect & identify this board first. USB-OTG: put the board into download mode as described by its vendor before connecting. Cancel is available while waiting.": (
        "请先连接并识别此设备。USB-OTG：连接前按设备厂商的说明让设备进入下载模式；等待时可以取消。"
    ),
    "Connect & identify this board first. USB-Serial/JTAG: automatic reset is tried. If the running firmware does not keep this peripheral, the connect step times out; then put the board into download mode as described by its vendor.": (
        "请先连接并识别此设备。USB-Serial/JTAG：会尝试自动复位；若运行中的固件未保留此外设，"
        "连接会超时，此时请按设备厂商的说明进入下载模式。"
    ),
    "Create a firmware or a project with {0} New in the sidebar.": "用侧栏的 {0} 新建 创建固件或项目。",
    "Show the sidebar (Ctrl+B) to create a firmware or a project.": (
        "显示侧栏（Ctrl+B）后可创建固件或项目。"
    ),
    "Rename firmware": "重命名固件",
    "Unique within the project; a duplicate gets a numeric suffix. Flash records keep the name used at the time.": (
        "在项目内唯一；重名时自动加数字后缀。烧录记录保留当时的名称。"
    ),
    "Unique among standalone firmware; a duplicate gets a numeric suffix. Flash records keep the name used at the time.": (
        "在独立固件中唯一；重名时自动加数字后缀。烧录记录保留当时的名称。"
    ),
    "Rename": "重命名",
    "A name cannot contain {0}": "名称不能包含 {0}",
    "Delete firmware": "删除固件",
    "Delete <b>{0}</b>?": "删除 <b>{0}</b>？",
    "Delete": "删除",
    "(select a firmware to see its command)": "（选择固件后显示其命令）",
    "Connecting…": "正在连接…",
    "{0} is in use by another Embr process (for example the CLI). Try again when it has finished.": (
        "{0} 正被另一个 Embr 进程（例如 CLI）使用，请在其结束后重试。"
    ),
    "Being flashed": "正在烧录",
    "<b>{0}</b> is being flashed on {1} by another Embr process (for example the CLI). Try again when it has finished.": (
        "另一个 Embr 进程（例如 CLI）正在 {1} 上烧录 <b>{0}</b>，请在其结束后重试。"
    ),
    "0x{0} already in flash, skipped": "0x{0} 已在 flash 中，跳过",
    "Reading from 0x{0}": "正在从 0x{0} 读取",
    "Writing 0x{0} {1} ({2}/{3})": "正在写入 0x{0} {1}（{2}/{3}）",
    "Nothing added": "没有添加任何内容",
    "This firmware is being flashed.": "此固件正在烧录。",
    "No files were dropped.": "没有拖入文件。",
    "Already in this firmware, content unchanged: {0}": "已在此固件中，内容未变：{0}",
    "Available when the running job has finished": "当前任务结束后可用",
    "Unexpected error": "意外错误",
    "Open log folder": "打开日志文件夹",
    "An unexpected error occurred; the operation may not have completed.": (
        "发生意外错误，操作可能未完成。"
    ),
    "Details were written to logs/{0}.": "详细信息已写入 logs/{0}。",
    "Not re-located": "未重新定位",
    "Not copied": "未复制",
    "{0} is not in this firmware's folder {1}.": "{0} 不在此固件的文件夹 {1} 内。",
    "Name shown in the sidebar": "在侧栏中显示的名称",
    "{0} file(s) from {1}": "来自 {1} 的 {0} 个文件",
    "{0}: drop a build folder on a project or group": "{0}：请将构建目录拖到项目或分组上",
    "Settings…": "设置…",
    "Clean archive…": "清理归档…",
    "Theme": "主题",
    "Language": "语言",
    "Restart": "重启",
    "OK": "确定",
    "Later": "稍后",
    "The new language is used after Embr restarts.": "重启 Embr 后使用新的语言。",
    "A job is running: the choice is saved; Restart becomes available when it ends.": (
        "有任务正在运行：选择已保存；任务结束后即可重启。"
    ),
    "System": "跟随系统",
    "Light": "浅色",
    "Dark": "深色",
    "<b>{0}</b>: a folder without an ESP-IDF or PlatformIO build in it": (
        "<b>{0}</b>：文件夹中没有 ESP-IDF 或 PlatformIO 构建"
    ),
    "<b>{0}</b>: not found": "<b>{0}</b>：找不到",
    "<b>{0}</b>: a shortcut; drop the file it points to": "<b>{0}</b>：此为快捷方式；请拖入它指向的文件",
    "<b>{0}</b>: not a .bin file. To flash another kind of file, open a firmware and use Add entry, then Attachment, on its Entries tab.": (
        "<b>{0}</b>：不是 .bin 文件。要烧录其他类型的文件，请打开固件，在条目页用“添加条目”中的“附件”。"
    ),
    "<b>{0}</b>: cannot be read ({1})": "<b>{0}</b>：无法读取（{1}）",
    "<b>{0}</b>: empty file (0 bytes)": "<b>{0}</b>：空文件（0 字节）",
    "Drop a build folder on its own.": "请单独拖入构建目录。",
    # ---- workspace ----
    "content changed": "内容已变化",
    "new file": "新文件",
    "file missing": "文件缺失",
    "fixed": "固定型",
    "archived": "归档型",
    "tracks IDF build": "跟随 IDF 构建",
    "tracks PIO build": "跟随 PIO 构建",
    "target switched": "目标已切换",
    "build incomplete": "构建不完整",
    "Standalone": "独立",
    "Firmware actions": "固件操作",
    "Rename…\tF2": "重命名…\tF2",
    "Duplicate": "创建副本",
    "Move to project…": "移到项目…",
    "Archive this version…": "归档此版本…",
    "Delete…": "删除…",
    "needs confirmation": "需确认",
    "build output missing": "构建产物缺失",
    "Build updated {0}": "构建更新于 {0}",
    "Files updated {0}": "文件更新于 {0}",
    "created by a newer Embr": "由更新版本的 Embr 创建",
    "no note — edit on the Parameters tab": "无备注——在参数页编辑",
    "Project": "项目",
    "1 group": "1 个分组",
    "{0} groups": "{0} 个分组",
    "no note — edit below": "无备注——在下方编辑",
    "Address": "地址",
    "MCU": "MCU",
    "Kind": "类型",
    "Address source": "地址来源",
    "Image requires": "镜像要求",
    "Chip revisions the image runs on": "镜像支持的芯片版本范围",
    "Note": "备注",
    "{0} Add entry (or drop bin files here)": "{0} 添加条目（或将 bin 文件拖到此处）",
    "Files…": "文件…",
    "Attachment…": "附件…",
    "Entries come from the build folder": "条目来自构建目录",
    "To add files, archive this version (… menu) or create a fixed firmware": (
        "要添加文件，请归档此版本（… 菜单）或新建固定型固件"
    ),
    "Merge to .bin…": "合成为 .bin…",
    "For {0}; the board is {1}": "适用于 {0}；设备是 {1}",
    "No MCU set; the board is {0}": "未设置 MCU；设备是 {0}",
    "address": "地址",
    "Hex address. Clear the field and confirm to restore the detected address": (
        "十六进制地址。清空并确认即可恢复检测到的地址"
    ),
    "add note": "添加备注",
    "auto ({0})": "自动（{0}）",
    "This file names no chip: choose the MCU it is for. Left empty, it follows the firmware's only chip; with several chips it is not flashed.": (
        "此文件不含芯片信息：请选择它适用的 MCU。留空时跟随固件唯一的芯片；固件有多种芯片时不会烧录它。"
    ),
    "added automatically": "自动添加",
    "placed by partition table": "按分区表放置",
    "address differs": "地址不符",
    "data/archive/{0}.bin, original name {1}": "data/archive/{0}.bin，原文件名 {1}",
    "0xFF bytes, generated when flashing": "0xFF 字节，烧录时生成",
    "not set": "未设置",
    "Add entries": "添加条目",
    "Binary files (*.bin);;All files (*)": "二进制文件 (*.bin);;所有文件 (*)",
    "no address": "没有地址",
    "Add attachment": "添加附件",
    "All files (*)": "所有文件 (*)",
    "Partition: {0}": "分区：{0}",
    "At an address…": "指定地址…",
    "Place attachment": "放置附件",
    "Placement": "放置方式",
    "Hex address": "十六进制地址",
    "Re-locate…": "重新定位…",
    "Archive this file": "归档此文件",
    "Copy to firmware…": "复制到固件…",
    "Show in Explorer": "在资源管理器中显示",
    "Remove entry": "移除条目",
    "Comes from the build output; clear its check box to leave it out": "来自构建产物；取消勾选即可不烧录",
    "Re-locate {0}": "重新定位 {0}",
    "Copy entry": "复制条目",
    "Copy {0} to": "将 {0} 复制到",
    "unique within the project, or among standalone firmware": "在项目内唯一，或在独立固件中唯一",
    "from the entries: MCU column on the Entries tab": "由条目决定：见条目页的 MCU 列",
    "Arduino: boot_app0.bin comes from this package; empty uses the Settings path, else auto-detection": (
        "Arduino：boot_app0.bin 取自此框架包；留空时用设置中的路径，否则自动检测"
    ),
    "Flash mode / freq / size": "flash 模式 / 频率 / 容量",
    "Reset before": "烧录前复位",
    "saved setting; may be adjusted to the connection type, see Checks": (
        "保存的设置；可能按连接类型调整，见“检查”"
    ),
    "Reset after": "烧录后复位",
    "— (standalone firmware)": "—（独立固件）",
    "change via the … menu → Move to project…, or drag in the sidebar": (
        "可通过 … 菜单 → 移到项目…，或在侧栏中拖动来修改"
    ),
    "What this firmware is, which board revision, why it exists…": "固件的用途、对应的硬件版本、保留原因…",
    "shown in grey below the name; saved when the field loses focus": "以灰色显示在名称下方；输入框失去焦点时保存",
    "comma-separated, e.g. release, s3": "用逗号分隔，例如 release, s3",
    "Tags": "标签",
    "Fixed snapshot: files are referenced by content hash; the original paths are no longer needed.": (
        "固定快照：文件按内容 hash 引用，不再需要原路径。"
    ),
    "Entry names are the recorded original file names; notes are editable.": (
        "条目名为记录的原始文件名；备注可以修改。"
    ),
    "Archived from": "归档自",
    "Re-locate folder…": "重新定位文件夹…",
    "Point every file at the same place in another folder": "将每个文件改为指向另一文件夹中的相同位置",
    "fixed firmware: files must be in this folder or below it; entries are recorded by name, path and hash": (
        "固定型固件：文件必须在此文件夹或其子文件夹内；条目按名称、路径与 hash 记录"
    ),
    "Files folder": "文件所在文件夹",
    "Re-locate folder": "重新定位文件夹",
    "Change…": "更改…",
    "not found": "不存在",
    "exists": "存在",
    "last resolved {0}": "上次解析于 {0}",
    "platformio.ini target {0}": "platformio.ini 目标芯片 {0}",
    "sdkconfig target {0}": "sdkconfig 目标芯片 {0}",
    "Settings path: {0}": "设置中的路径：{0}",
    "auto-detected: {0}": "自动检测：{0}",
    "keep = leave the bootloader header as built": "keep = 保留 bootloader 镜像头中构建时的值",
    "Click a record to show its section of that day's log (logs/YYYY-MM-DD.log; CLI records: YYYY-MM-DD.cli.log).": (
        "点击记录可查看当天日志中的对应部分（logs/YYYY-MM-DD.log；CLI 记录为 YYYY-MM-DD.cli.log）。"
    ),
    "No flash records yet.": "尚无烧录记录。",
    "Show 1 earlier record": "显示更早的 1 条记录",
    "Show {0} earlier records": "显示更早的 {0} 条记录",
    "Entries": "条目",
    "Parameters": "参数",
    "Records": "记录",
    "Files missing: {0}. Re-locate them (right-click an entry) or remove the entries; flashing is blocked until then.": (
        "文件缺失：{0}。请重新定位（右键点击条目）或删除这些条目；在此之前不能烧录。"
    ),
    "File contents changed on disk since the last check: {0}. Flashing is blocked until you confirm the list below.": (
        "上次核对后磁盘上的文件内容已变化：{0}。确认下面的列表之前不能烧录。"
    ),
    "Confirm entries": "确认条目",
    "Rebuild the env in PlatformIO": "请在 PlatformIO 中重新编译该 env",
    "Run <code>idf.py build</code>": "请运行 <code>idf.py build</code>",
    "Target switched, rebuild needed: the configuration targets <b>{0}</b>, the build output is still <b>{1}</b>. {2}; flashing, archiving and merging are blocked until then.": (
        "目标已切换，需要重新编译：配置的目标是 <b>{0}</b>，构建产物仍是 <b>{1}</b>。{2}；"
        "在此之前不能烧录、归档或合成。"
    ),
    "Build incomplete: {0}. Wait for the build to finish or rebuild; flashing is blocked.": (
        "构建不完整：{0}。请等待构建结束或重新编译；暂时不能烧录。"
    ),
    "The build output is being written; checking again shortly.": "构建产物正在写入；稍后会再次核对。",
    "{0}. Last resolved {1}; the entries below are that snapshot and cannot be flashed until the directory exists again.": (
        "{0}。上次解析于 {1}；下面的条目是那次的快照，目录恢复之前不能烧录。"
    ),
    "{0}. Never resolved; flashing is blocked until the directory exists again.": (
        "{0}。从未解析；目录恢复之前不能烧录。"
    ),
    "Change directory…": "更改目录…",
    "platformio.ini no longer declares [env:{0}]. It may have been renamed.": (
        "platformio.ini 已不再声明 [env:{0}]，可能已改名。"
    ),
    "Follow env {0}": "改为跟随 env：{0}",
    "<br>The group may need adjusting.": "<br>分组可能需要调整。",
    "The build output changed since it was last confirmed:{0}{1}{2}<br>Flashing is blocked until you confirm.": (
        "构建产物在上次确认后已变化：{0}{1}{2}<br>确认之前不能烧录。"
    ),
    "1 entry, {0} s": "1 个条目，{0} 秒",
    "{0} entries, {1} s": "{0} 个条目，{1} 秒",
    " · {0} already in flash": " · {0} 个已在 flash 中",
    " · after={0}": " · after={0}",
    "partition {0}": "分区 {0}",
    "auto": "自动",
    "manual": "手动",
    # .embr export and import
    "Export…": "导出…",
    "Export project…": "导出项目…",
    "Import .embr package…": "导入 .embr 包…",
    "projects and firmware exported from Embr": "从 Embr 导出的项目与固件",
    "Embr packages (*.embr)": "Embr 包 (*.embr)",
    "Export firmware": "导出固件",
    "Export": "导出",
    "Firmware in this project": "此项目中的固件",
    "Standalone firmware": "独立固件",
    "{0}: check the ones to include in the package. Tracking firmware is exported as fixed firmware with its current entries.": (
        "{0}：勾选要放入包中的固件。跟随型固件按当前条目以固定型固件导出。"
    ),
    "Export project": "导出项目",
    "<b>{0}</b> cannot be exported now; every firmware in it must be exportable:{1}": "<b>{0}</b> 当前无法导出，其中的每个固件都必须可以导出：{1}",
    "Fix these first, or use Export… in a firmware menu to export only some.": "请先处理上述问题，或在固件菜单中使用“导出…”只导出部分固件。",
    "Exports <b>{0}</b> with its groups, its {1} firmware and every file they use into one .embr package. Tracking firmware is exported as fixed firmware with its current entries.": "将 <b>{0}</b> 连同其分组、{1} 个固件及其使用的所有文件导出为一个 .embr 包。跟随型固件按当前条目以固定型固件导出。",
    "Import .embr package": "导入 .embr 包",
    "<b>{0}</b> · exported {1} with Embr {2}, esptool {3}": "<b>{0}</b> · 导出于 {1}，Embr {2}，esptool {3}",
    "Project <b>{0}</b> with {1} firmware": "项目 <b>{0}</b>，含 {1} 个固件",
    "1 file ({0} bytes); it matches the package's list.": "1 个文件（{0} 字节），与包内清单一致。",
    "{0} files ({1} bytes); every file matches the package's list.": "{0} 个文件（{1} 字节），均与包内清单一致。",
    "Everything is created anew as archived firmware; the files go into the archive. Names that already exist get a numeric suffix.": "所有内容均新建为归档型固件，文件放入归档区。名称已存在时自动添加数字后缀。",
    "<b>{0}</b>: data read from a board. The package may hold Wi-Fi credentials and other secrets stored in NVS.": "<b>{0}</b>：含有从设备读出的数据，包中可能含有 NVS 中保存的 Wi-Fi 凭据等敏感信息。",
    "Save package": "保存包",
    "Not imported": "未导入",
    "<b>{0}</b> cannot be imported.": "<b>{0}</b> 无法导入。",
    "Drop a .embr package on its own.": "请单独拖入 .embr 包。",
    "changes need confirmation": "有变化需要确认",
    "the target was switched; rebuild the project": "目标已切换，需重新编译工程",
    "the build is incomplete": "构建不完整",
    "the build output or a file is missing": "构建产物或文件缺失",
    "the build is still being written": "构建产物仍在写入",
    "{0} does not follow a build; it has no versions.": "{0} 未跟随构建，没有版本。",
    "{0}: a backup is already in progress.": "{0}：已有备份正在进行。",
    "{0} changed while it was being backed up; try again when the build has finished.": (
        "{0} 在备份过程中发生了变化，请在构建完成后重试。"
    ),
    # build versions: the Versions tab and Back up this build
    "Versions": "历史版本",
    "Created": "创建时间",
    "Framework": "框架",
    "git describe of the project at backup time": "备份时项目的 git describe",
    "Version written into the firmware (PROJECT_VER)": "固件中写入的版本号（PROJECT_VER）",
    "Origin": "来源",
    "Changes": "变化",
    "Flashed": "烧录次数",
    "Pinned": "锁定",
    "Version name. Clear the field and confirm to restore the default name": (
        "版本名称。清空并确认即可恢复默认名称"
    ),
    "flash settings": "烧录参数",
    "target": "目标芯片",
    "project": "项目",
    "Target": "目标芯片",
    "Chip the version is built for": "该版本构建所针对的芯片",
    "Project: {0}": "项目：{0}",
    "It is built for {0}, the current build for {1}.": "该版本的目标芯片为 {0}，当前构建为 {1}。",
    "Flashed to 1 board:": "已烧录到 1 台设备：",
    "Flashed to {0} boards:": "已烧录到 {0} 台设备：",
    "Back up this build…": "备份此构建…",
    "Backing up…": "正在备份…",
    "No versions yet.": "尚无版本。",
    "1 version · {0} used only by it": "1 个版本 · 独占 {0}",
    "{0} versions · {1} used only by them": "{0} 个版本 · 独占 {1}",
    "Automatic and CLI backups are kept up to the latest {0}; older ones are removed when a new version is created. Versions created by hand, pinned, renamed, with a note or flashed are never removed automatically.": (
        "自动备份和 CLI 备份最多保留最近 {0} 个，创建新版本时删除更早的。"
        "手动创建、已锁定、改过名称、有备注或烧录过的版本不会被自动删除。"
    ),
    "Clean versions…": "清理版本…",
    "Clean versions": "清理版本",
    "Keep the latest {0}": "保留最近 {0} 个",
    "Older than {0}": "早于 {0}",
    "Marks": "标记",
    "renamed": "改过名称",
    "note": "有备注",
    "flashed": "烧录过",
    "No versions match.": "没有符合条件的版本。",
    "1 version, {0} freed": "1 个版本，可回收 {0}",
    "{0} versions, {1} freed": "{0} 个版本，可回收 {1}",
    "1 pinned version is kept; unpin it first to remove it.": (
        "1 个已锁定的版本不会删除，取消锁定后才能删除。"
    ),
    "{0} pinned versions are kept; unpin them first to remove them.": (
        "{0} 个已锁定的版本不会删除，取消锁定后才能删除。"
    ),
    "Remove versions": "删除版本",
    "Remove 1 version": "删除 1 个版本",
    "Remove {0} versions": "删除 {0} 个版本",
    "Automatic backups kept per firmware": "每个固件保留的自动备份数",
    "Back up this build": "备份此构建",
    "Back up": "备份",
    "The current build of <b>{0}</b> is copied into data/archive/ and added to its versions.": (
        "<b>{0}</b> 的当前构建将复制到 data/archive/，并加入其历史版本。"
    ),
    "Already backed up": "已有相同版本",
    "The current build matches version #{0} ({1}).": "当前构建与版本 #{0}（{1}）一致。",
    "Not backed up": "未备份",
    "A file this backup reuses was removed by another Embr process. Back up again.": (
        "此次备份复用的文件已被另一个 Embr 进程删除，请重新备份。"
    ),
    "Save as firmware…": "另存为固件…",
    "Pin": "锁定",
    "Unpin": "取消锁定",
    "Save as firmware": "另存为固件",
    "Save ELF as…": "ELF 另存为…",
    "Auto": "自动",
    "Back up every new build Embr checks. Builds made while Embr is closed are missed; a post-build hook (embr-cli snapshot) misses none.": (
        "备份 Embr 检查到的每个新构建。Embr 未运行期间的构建不会被备份；"
        "使用构建后钩子（embr-cli snapshot）可以不漏。"
    ),
    "Automatic backup is on": "已开启自动备份",
    "Save ELF as": "ELF 另存为",
    "The ELF file is kept with this version.": "此版本保存了 ELF 文件。",
    "Keep the ELF file with each version": "每个版本同时保存 ELF 文件",
    "For decoding crash backtraces; adds the ELF size (often several MB) to each version.": (
        "用于解析崩溃回溯；每个版本会多占一个 ELF 的大小（通常几 MB）。"
    ),
    "A new archived firmware is created next to <b>{0}</b> with the files of this version. A duplicate name gets a numeric suffix.": (
        "将在 <b>{0}</b> 旁新建一个归档型固件，使用此版本的文件。名称重复时自动加数字后缀。"
    ),
    "Save": "保存",
    "Delete version": "删除版本",
    "Delete version <b>#{0} {1}</b>?": "删除版本 <b>#{0} {1}</b>？",
    "Archive files used only by this version are deleted, freeing {0}.": (
        "将删除仅由此版本使用的归档文件，释放 {0}。"
    ),
    "Its files are still used by other versions or firmware; no space is freed.": (
        "其文件仍被其他版本或固件使用，不会释放空间。"
    ),
    "Its 1 version is deleted too.": "其 1 个历史版本也将一并删除。",
    "Its {0} versions are deleted too.": "其 {0} 个历史版本也将一并删除。",
    "View this version": "查看此版本",
    "Viewing version #{0} <b>{1}</b> (read-only)": "正在查看版本 #{0} <b>{1}</b>（只读）",
    "Back to current build": "返回当前构建",
    "{0} is not an Embr package ({1})": "{0} 不是 Embr 包（{1}）",
    "{0} appears more than once in the package": "{0} 在包中重复出现",
    "{0} is missing from the package": "包中缺少 {0}",
    "{0}: missing or invalid format_version": "{0}：format_version 缺失或无效",
    "package format {0} is newer than this Embr supports; update Embr": "包格式版本 {0} 高于此版本 Embr 所支持的版本，请升级 Embr",
    "package format {0} is not supported": "不支持包格式版本 {0}",
    "{0}: missing {1}": "{0}：缺少 {1}",
    "{0}: invalid {1}": "{0}：{1} 无效",
    "{0}: a project cannot belong to a project": "{0}：项目不能属于另一个项目",
    "{0}: invalid sha256 in files": "{0}：files 中的 sha256 无效",
    "{0}: invalid size for {1}": "{0}：{1} 的大小无效",
    "{0}: a project is listed twice": "{0}：项目重复列出",
    "{0}: a firmware is listed twice": "{0}：固件重复列出",
    "{0}: a file is listed twice": "{0}：文件重复列出",
    "{0}: invalid item in {1}": "{0}：{1} 中有无效条目",
    "{0}: invalid project_id in {1}": "{0}：{1} 中的 project_id 无效",
    "{0}: its document is missing from the package": "{0}：包中缺少其文件",
    "{0} was created by a newer Embr ({1})": "{0} 由更新版本的 Embr 创建（{1}）",
    "{0}: id does not match the manifest": "{0}：id 与清单不一致",
    "{0}: invalid value ({1})": "{0}：取值无效（{1}）",
    "{0}: its project does not match the manifest": "{0}：所属项目与清单不一致",
    "{0}: its project is not in the package": "{0}：所属项目不在包中",
    "{0}: a tracking firmware cannot come from a package": "{0}：包中不能含有跟随型固件",
    "{0}: {1} refers to a file not in the package": "{0}：{1} 引用的文件不在包中",
    "{0}: {1} does not match its file": "{0}：{1} 与其文件不一致",
    "{0}: missing from the package": "{0}：包中缺少此文件",
    "{0}: size does not match the manifest": "{0}：大小与清单不一致",
    "{0}: cannot be read from the package ({1})": "{0}：无法从包中读取（{1}）",
    "{0}: content does not match the manifest": "{0}：内容与清单不一致",
    # damaged data and startup messages
    "These project or firmware files cannot be read and are left out; everything else works as usual. The files themselves are not changed:{0}": "以下项目或固件文件无法读取，已暂不加载，其余内容照常使用。这些文件本身未作任何改动：{0}",
    "A copy of each is kept in {0}.": "每个文件已复制一份保存在 {0}。",
    "Files that cannot be read": "无法读取的文件",
    "Embr keeps its data, logs and settings next to Embr.exe, but this folder is not writable:\n\n{root}\n\nMove the Embr folder to a writable location (for example under your Documents, not Program Files) and start it again.": "Embr 的数据、日志与设置保存在 Embr.exe 所在的文件夹中，但此文件夹不可写：\n\n{root}\n\n请将 Embr 文件夹移到可写的位置（例如“文档”下，不要放在 Program Files 中）后重新启动。",
    "Embr is already running from this folder:\n\n{root}\n\nSwitch to the open window. Two copies in different folders do not conflict.": "Embr 已从此文件夹运行：\n\n{root}\n\n请切换到已打开的窗口。位于不同文件夹的两份 Embr 互不冲突。",
    "The data in this folder was written by a newer version of Embr and cannot be opened by Embr {version}:\n\n{detail}\n\nUse the newer Embr, or a copy of Embr in another folder.": "此文件夹中的数据由更新版本的 Embr 写入，Embr {version} 无法打开：\n\n{detail}\n\n请使用更新版本的 Embr，或使用位于其他文件夹的 Embr。",
    "Embr cannot use these folders:\n\n{lines}\n\nRename and continue: what is in the way is renamed (nothing is deleted) and new folders are created. Exit: nothing is changed.": "Embr 无法使用以下文件夹：\n\n{lines}\n\n改名后继续：将占用的文件或文件夹改名保留（不删除任何内容），并新建所需的文件夹。退出：不作任何改动。",
    "{path}: a file has this name": "{path}：已有同名文件",
    "{path}: cannot be read ({detail})": "{path}：无法读取（{detail}）",
    "{path} could not be renamed ({detail}). Nothing else was changed.": "{path} 无法改名（{detail}）。未作其他改动。",
    "The records database cannot be read:\n\n{detail}\n\nBack up and start anew: the damaged file is copied to a place you choose, then Embr starts with an empty records database (flash records and the names of archived files stay in the copy; the archived files themselves are kept). Exit: nothing is changed.": "记录数据库无法读取：\n\n{detail}\n\n备份后新建：将损坏的文件复制到指定位置，然后以空的记录数据库启动 Embr（烧录记录与归档文件的名称记录保留在副本中，归档文件本身不受影响）。退出：不作任何改动。",
    "The database could not be copied to {target} ({detail}). Nothing was changed.": "数据库无法复制到 {target}（{detail}）。未作任何改动。",
    "The damaged database was copied to {target} but could not be removed ({detail}). Close any program using it and try again.": "损坏的数据库已复制到 {target}，但无法删除（{detail}）。请关闭正在使用它的程序后重试。",
    "Rename and continue": "改名后继续",
    "Back up and start anew": "备份后新建",
    "Exit": "退出",
    "Back up the damaged database": "备份损坏的数据库",
    "not UTF-8 text": "不是 UTF-8 文本",
    "not valid TOML ({0})": "不是有效的 TOML（{0}）",
    "empty, or not an Embr project or firmware file": "文件为空，或不是 Embr 的项目或固件文件",
    # check list: build item (release tests)
    "{0} · updated {1}": "{0} · 更新于 {1}",
    "updated {0}": "更新于 {0}",
    "Build changed: confirm entries": "构建已变化：请确认条目",
    "Target switched: rebuild": "目标已切换：请重新编译",
    "Build incomplete": "构建不完整",
    "Build output missing": "构建产物缺失",
    "Build in progress": "正在构建",
    "Read only": "只读",
    "<b>{0}</b> was created by a newer version of Embr and is read-only here.": "<b>{0}</b> 由更新版本的 Embr 创建，在此版本中只读。",
    "This project was created by a newer version of Embr and is read-only here.": "此项目由更新版本的 Embr 创建，在此版本中只读。",
    "Quick flash": "快速烧录",
    "Saved with each firmware; select a firmware first": "按固件分别保存；请先选择固件",
    "From the build: flasher_args.json": "来自构建：flasher_args.json",
    "From the build: bootloader image header": "来自构建：bootloader 镜像头",
    "keep: the header could not be read; the image is flashed as built": "keep：无法读取镜像头，镜像按构建原样烧录",
    "Skip Connect & identify and flash directly. The chip is still identified and checked during the flash; writing is refused if the chip does not match or a security feature is on.": (
        "跳过“连接并识别”，直接烧录。烧录时仍会识别并检查芯片；芯片不符或已启用安全功能时拒绝写入。"
    ),
    "This firmware is for several chips or has no chip selected, so the board must be identified first.": (
        "此固件适用于多种芯片或尚未选择芯片，需要先“连接并识别”设备。"
    ),
    "Quick flash over USB-OTG: put the board into download mode as described by its vendor before flashing. Cancel is available while waiting.": (
        "快速烧录（USB-OTG）：烧录前按设备厂商的说明让设备进入下载模式；等待时可以取消。"
    ),
    "Quick flash over USB-Serial/JTAG: automatic reset is tried. If the running firmware does not keep this peripheral, the connect step times out; then put the board into download mode as described by its vendor.": (
        "快速烧录（USB-Serial/JTAG）：会尝试自动复位；若运行中的固件未保留此外设，"
        "连接会超时，此时请按设备厂商的说明进入下载模式。"
    ),
    "Quick flash with erase on: the whole flash of the board on {0} is erased without a prior Connect & identify.": (
        "快速烧录且已勾选擦除：将擦除 {0} 上设备的整片 flash，事先不经过“连接并识别”。"
    ),
    # quick start guide
    "Quick start guide": "快速入门",
    "Skip": "跳过",
    "Back": "上一页",
    "Next": "下一页",
    "Get started": "开始使用",
    "Welcome to Embr": "欢迎使用 Embr",
    "Embr manages and flashes firmware for Espressif chips. Organize builds, check devices and keep versions, all in one window.": (
        "Embr 用于管理和烧录 Espressif 芯片的固件。整理构建产物、检查设备、保存版本，都在一个窗口里完成。"
    ),
    "Add firmware": "添加固件",
    "Drop an ESP-IDF build folder or a PlatformIO environment into the window. A tracking firmware picks up every new build by itself.": (
        "把 ESP-IDF 构建文件夹或 PlatformIO 环境拖入窗口即可添加。跟踪模式下，每次重新构建后 Embr 会自动识别新的产物。"
    ),
    "Projects and groups": "项目与分组",
    "Organize firmware by project and group in the sidebar. A row ends with its source and chip; the icon at the far right shows its state: needs confirmation, file missing or build incomplete.": (
        "在侧栏中按项目和分组整理固件。行尾显示来源和芯片，最右侧的图标标示状态：需确认、文件缺失或构建不完整。"
    ),
    "Flash a device": "烧录设备",
    "Pick a port to identify the device. Before writing, Embr checks the chip, its revision, the security settings and the flash size, and refuses on a mismatch.": (
        "选择端口后即可识别设备。烧录前会检查芯片型号、芯片版本、安全设置和 Flash 大小，不匹配时不会写入。"
    ),
    "Keep versions": "版本备份",
    "Save the current build as a numbered version, by hand or automatically, with its git commit. Pin versions, add notes, and flash any of them again.": (
        "将当前构建保存为编号版本，可手动或自动备份，并记录 git commit。版本可固定、添加备注，需要时随时刷回。"
    ),
    "Records and device history": "记录与设备历史",
    "Every flash, erase and read leaves a record. See the history by port or by device.": (
        "每次烧录、擦除和读取都会留下记录，可按端口或设备查看历史。"
    ),
    "Command line and AI assistants": "命令行与 AI 助手",
    "embr-cli offers the window's operations. Send this to an AI assistant to install the bundled skill.": (
        "embr-cli 提供与窗口相同的操作。把下面这段话发给 AI 助手，它会安装附带的 skill。"
    ),
    "Move from an earlier version": "从旧版本迁移",
    "Embr keeps its data in its own folder. Close every Embr window, copy data, logs and settings.ini from the earlier folder into this one, then open this version once to upgrade them.": (
        "Embr 是便携版，数据保存在程序文件夹中。关闭所有 Embr 窗口后，把旧文件夹中的 data、logs 和 settings.ini 复制到新文件夹，再打开一次新版本完成升级。"
    ),
    "Install the Embr skill by following {0}.": "请按照 {0} 安装 Embr 的 skill。",
    "Install the Embr skill by following {0}, and move the data of my earlier Embr folder here.": (
        "请按照 {0} 安装 Embr 的 skill，并把我旧版 Embr 文件夹里的数据迁移过来。"
    ),
}
