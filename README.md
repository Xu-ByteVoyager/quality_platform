# Code Quality Platform (`qc`)

面向 **C / C++ / LVGL UI** 与 **PetaLinux Linux 驱动** 的跨路径、国际规范化代码检验平台。

## 核心特性

- **跨路径任意工程支持**：通过全局 `qc` 命令与绝对路径 Git Hook，支持检验本机任意目录下的代码工程（不必位于 `workspace` 内）。
- **按领域规范隔离（Profile）**：
  - `lvgl-ui`：对齐 C++ Core Guidelines / CERT / Google-LLVM 风格（`clang-format` + `clang-tidy` + `cppcheck`），自动排除 `lvgl/`、`third_party/`、`build/`。
  - `petalinux-driver`：对齐 Linux Kernel Coding Style（官方 `checkpatch.pl` + `cppcheck` 内核模式 + 可选 `sparse`），适配 PetaLinux `recipes-modules` 目录结构。
  - `mixed`：单仓库同时包含 UI 与驱动时，按子目录自动路由不同规范。
- **动态内存安全检测**：集成 `valgrind`（Memcheck XML 解析），支持一键 `qc memcheck` 或按项目开启 `run_on_commit`。
- **分级提交卡口**：默认 **Error 阻断提交，Warning 仅提示**；`clang-format` 格式不符默认为 Warning，支持 `qc fix` 一键修复。
- **可视化报告**：每次检验自动生成终端汇总 + HTML/JSON 报告（`.quality-reports/latest.html`）。

---

## 快速上手

### 0. 安装（首次克隆后执行一次）
```bash
git clone https://github.com/<你的用户名>/quality_platform.git
cd quality_platform
./install.sh
source ~/.bashrc
```

### 1. 检查环境工具链
```bash
qc doctor
```
如需补齐可选工具（`sparse`、`shellcheck`、`bear`），执行：
```bash
sudo apt update && sudo apt install -y sparse shellcheck bear
```

### 2. 为任意路径的工程接入平台
```bash
# 方式 A：在目标工程目录内初始化
cd /任意路径/my_lvgl_ui
qc init --profile lvgl-ui

# 方式 B：远程指定路径初始化 PetaLinux 驱动工程
qc init -p /任意路径/my_petalinux_proj --profile petalinux-driver

# 方式 C：混合工程（同时含 UI 和驱动）
qc init -p /任意路径/my_product --profile mixed
```
`qc init` 会自动生成 `.quality.yaml` 并安装 `pre-commit` 与 `commit-msg`（Conventional Commits）钩子。

### 2.1 移除 / 解除接入
```bash
# 移除 Git Hook 和 .quality.yaml（默认保留历史报告）
qc uninit -p /任意路径/my_project

# 仅移除 Git Hook，保留 .quality.yaml 以便手动执行 qc check
qc uninit -p /任意路径/my_project --keep-config

# 彻底清理（含 .quality-reports/ 报告目录）
qc uninit -p /任意路径/my_project --purge-reports
```
> `qc remove` 是 `qc uninit` 的别名；卸载时会自动检测钩子签名，**不会误删工程原有的自定义 Git Hook**。

### 3. 日常开发与提交前检验
```bash
# 检验当前工程变更文件（增量）
qc check

# 跨路径全量检验指定工程
qc check -p /任意路径/my_project --all

# 一键自动格式化 C/C++ 代码
qc fix -p /任意路径/my_project

# 运行 Valgrind 动态内存检测（针对 x86 用户态 C/C++/LVGL 可执行程序/单测）
qc memcheck -p /任意路径/my_lvgl_ui --cmd "./build/ui_unit_tests"

# 静态 + 动态全套检验
qc check -p /任意路径/my_lvgl_ui --dynamic

# 临时按零警告（严格模式）检验
qc check -p /任意路径/my_project --strict
```

### 4. 提交规范（Conventional Commits）
示例：
- `feat(ui): add LVGL dashboard temperature gauge`
- `fix(driver): release irq and dma buffer on probe failure`
- `refactor(ui): simplify screen navigation state machine`
