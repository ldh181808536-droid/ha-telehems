# 赫马 TeleHEMS 自定义集成 (ha-telehems)

将 **赫马 TeleHEMS** 智能遥控/电器设备与智能场景接入 Home Assistant（通过官方云端接口轮询与控制，无需模拟器或抓包后台运行）。

## 功能
- **开关（switch）**：按设备提供开关实体（支持红外/遥控类设备 `ControlElectricalAndRemoteSwitch` 开关指令）。设备断电/离线时开关仍保持可操作，不整卡变“不可用”。
- **运行详情（sensor）**：显示 App 同款详情文本（如 `加热26℃ 0.9W`），附带详情原文与网络状态属性。
- **功率（sensor）**：自动从 `detail` 文本中解析瞬时功率（W），无功率数据且关机时为 0。
- **在线状态（binary_sensor）**：反映 `netWorkState`（云端可达性），仅作状态展示。
- **场景按钮（button）**：自动同步赫马首页中的智能场景（`sceneMode`），点击即执行。
- **配置流程**：填写赫马 App 手机号（11 位数字自动拼 `+86#`）与登录密码即可；支持在集成“选项”中调整状态轮询间隔（默认 15 秒，最短 10 秒）。

## 安装（Marketplace / HACS）
1. 打开 Home Assistant 集成商店（Marketplace / HACS），添加自定义存储库：
   - 仓库：`https://github.com/ldh181808536-droid/ha-telehems`
   - 类别：`Integration`
2. 下载 **赫马 TeleHEMS**，重启 Home Assistant。
3. 设置 → 设备与服务 → 添加集成 → 搜索 **赫马 TeleHEMS**，输入赫马账号密码完成配置。
