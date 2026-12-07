# 代码规范检验平台（`qc`）完整操作手册

本平台支持克隆至任意目录并通过 `./install.sh` 注册全局命令 `qc`（软链位于 `~/.local/bin/qc`），支持对本机**任意路径**下的 **C / C++ / LVGL UI**、**PetaLinux Linux 驱动** 及 **混合工程** 进行静态规范检验、自动格式化、Valgrind 动态内存检测与 Git 提交卡口拦截。

---

## 一、 全局命令总览

```bash
qc <子命令> [参数]
```

| 子命令 | 别名 | 作用 |
| :--- | :--- | :--- |
| `qc doctor` | — | 检查平台及本机依赖工具链安装状态 |
| `qc init` | — | 为任意路径工程生成 `.quality.yaml` 并安装 Git 提交卡口钩子 |
| `qc uninit` | `qc remove` | 安全移除工程中的 `qc` 托管钩子、配置及可选报告目录 |
| `qc check` | — | 执行代码质量检验（默认增量，支持全量/暂存区/指定路径/动态检测） |
| `qc fix` | — | 使用 `clang-format` 一键自动格式化 C/C++ 代码 |
| `qc memcheck` | — | 使用 `valgrind` 对 x86 用户态可执行程序/单元测试进行动态内存检测 |
| `qc check-commit-msg` | — | 校验 Git 提交信息是否符合 Conventional Commits 规范（由钩子自动调用） |

---

## 二、 各子命令详细用法与参数

### 1. 环境自检：`qc doctor`
```bash
qc doctor
```
- 列出 `git`、`python3`、`perl`、`clang-format`、`clang-tidy`、`cppcheck`、`valgrind`、`checkpatch.pl` 及可选工具（`sparse`、`shellcheck`、`bear`）的状态。
- 若存在未安装的可选工具，会输出对应的 `sudo apt install` 一键安装命令。

---

### 2. 工程接入：`qc init`
```bash
qc init [-p <工程路径>] [--profile <类型>] [--no-hooks] [--force]
```
| 参数 | 说明 |
| :--- | :--- |
| `-p, --project <路径>` | 目标工程路径（默认当前目录 `.`），支持本机任意路径 |
| `--profile <类型>` | 指定规范类型：`lvgl-ui` / `petalinux-driver` / `mixed` / `general`（不填则自动探测） |
| `--no-hooks` | 仅生成 `.quality.yaml`，不安装 `.git/hooks/` 钩子 |
| `--force` | 强制覆盖已存在的 `.quality.yaml` |

**示例**：
```bash
# 接入 LVGL / C / C++ UI 工程
qc init -p /path/to/your_lvgl_ui_project --profile lvgl-ui

# 接入 PetaLinux 驱动工程
qc init -p /path/to/your_petalinux_bsp --profile petalinux-driver

# 接入同时含 UI 和驱动的混合工程
qc init -p /path/to/your_mixed_project --profile mixed
```

---

### 3. 工程卸载：`qc uninit` / `qc remove`
```bash
qc uninit [-p <工程路径>] [--keep-config] [--purge-reports]
```
| 参数 | 说明 |
| :--- | :--- |
| `-p, --project <路径>` | 目标工程路径（默认当前目录 `.`） |
| `--keep-config` | 仅移除 Git Hook，保留 `.quality.yaml` 以便手动运行 `qc check` |
| `--purge-reports` | 同时删除工程下的 `.quality-reports/` 历史报告目录 |

> **安全机制**：仅删除带有 `# Managed by Quality Platform (qc)` 标识的钩子，不会误删工程原有的自定义 Git Hook。

---

### 4. 代码检验：`qc check`
```bash
qc check [文件或目录...] [-p <工程路径>] [--staged | --all] [--profile <类型>] [--dynamic] [--strict] [--no-report]
```
| 参数 | 说明 |
| :--- | :--- |
| `targets`（位置参数） | 可选，指定单个或多个文件/子目录（如 `qc check src drivers`） |
| `-p, --project <路径>` | 指定目标工程路径（默认当前目录 `.`） |
| `--staged` | 仅检查 Git 暂存区（`git add`）中的文件 |
| `--all` | 强制全量检查整个工程（跳过 `exclude` 目录） |
| `--profile <类型>` | 临时覆盖配置中的 Profile |
| `--dynamic` | 静态检验完成后，顺带执行 `.quality.yaml` 中配置的 Valgrind 目标 |
| `--strict` | 临时启用严格模式：**Warning 也阻断**（默认仅 Error 阻断） |
| `--no-report` | 仅终端输出，不生成 HTML/JSON 报告文件 |

**默认检查范围规则**：
- 有未提交改动/新增文件时：**仅检查这些改动文件（增量）**；
- 工作区完全干净时：**自动全量扫描**；
- `git commit` 触发时：**仅检查本次 `git add` 的暂存区文件**。

---

### 5. 自动格式化：`qc fix`
```bash
qc fix [文件或目录...] [-p <工程路径>] [--staged | --all] [--profile <类型>]
```
- 按对应 Profile 的 `.clang-format` 规则（若工程根目录自带 `.clang-format` 则优先使用工程自定义规则）就地格式化 C/C++ 文件。
- **示例**：
  ```bash
  qc fix                       # 格式化当前工程改动过的 C/C++ 文件
  qc fix --all                 # 全量格式化整个工程的 C/C++ 文件
  qc fix src/ui_main.cpp       # 格式化指定文件
  ```

---

### 6. Valgrind 动态内存检测：`qc memcheck`
```bash
qc memcheck [-p <工程路径>] [--cmd "<可执行命令>"] [--timeout <秒>] [--suppressions <文件>] [--strict] [--no-report]
```
| 参数 | 说明 |
| :--- | :--- |
| `-p, --project <路径>` | 目标工程路径（默认当前目录 `.`） |
| `--cmd "<命令>"` | 直接指定要检测的可执行程序及参数（如 `--cmd "./build/ui_tests --smoke"`）；不填则读取 `.quality.yaml` 中的 `valgrind.targets` |
| `--timeout <秒>` | 超时时间（默认 60 秒，防止 GUI 主循环死等） |
| `--suppressions <文件>` | 指定 `.supp` 抑制文件（屏蔽 SDL/X11 等底层库无关告警） |
| `--strict` | Warning（如 `StillReachable`）也判定为失败 |

> **注意**：Valgrind 仅适用于 **x86 宿主机编译的用户态 C/C++/LVGL 可执行程序或单元测试**（编译时请带 `-g`）；Linux 内核驱动与 ARM 交叉编译产物不适用 Valgrind。

---

## 三、 `.quality.yaml` 配置文件详解

位于工程根目录，由 `qc init` 自动生成，可按工程实际结构灵活调整：

```yaml
project_name: my_embedded_project
profile: lvgl-ui                  # lvgl-ui | petalinux-driver | mixed | general
fail_on: error                    # error（默认仅 Error 阻断）| warning（零警告阻断）
format_severity: warning          # clang-format 格式不符级别：warning | error

# 排除目录（glob 语法，强烈建议把第三方库和构建目录加入）
exclude:
  - ".git/**"
  - ".quality-reports/**"
  - "build/**"
  - "out/**"
  - "images/**"
  - "components/yocto/**"
  - "third_party/**"
  - "thirdparty/**"               # 若工程第三方目录无下划线，请务必保留此项
  - "**/lvgl/**"
  - "**/lv_drivers/**"

# 仅 profile: mixed 时生效，按子路径自动路由不同国际规范
path_profiles:
  - pattern: "project-spec/meta-user/recipes-modules/**"
    profile: petalinux-driver
  - pattern: "drivers/**"
    profile: petalinux-driver
  - pattern: "ui/**"
    profile: lvgl-ui
  - pattern: "src/**"
    profile: lvgl-ui

# 工程卫生检查
hygiene:
  max_file_size_mb: 5             # 禁止提交大于 5MB 的文件（Error）
  check_crlf: true                # 检测 Windows CRLF 换行符（Warning）
  check_secrets: true             # 检测硬编码私钥/密码/Token（Error）
  check_conflict_markers: true    # 检测 Git 合并冲突标记 <<<<<<<（Error）

# C/C++/LVGL 静态分析选项
cpp:
  compile_commands_dir: "build"   # 自动查找 compile_commands.json 的目录
  extra_include_dirs: []          # 可选：手动补充头文件路径

# PetaLinux 驱动扩展选项
petalinux:
  kernel_dir: ""                  # 填写 PetaLinux kernel-build-artifacts 路径后启用 sparse
  arch: "arm64"
  cross_compile: "aarch64-linux-gnu-"
  checkpatch_extra_args: []       # 可选：追加 checkpatch.pl 参数（如 ["--ignore=LONG_LINE"]）

# Valgrind 动态检测选项
valgrind:
  enabled: false
  run_on_commit: false            # 轻量单元测试可设为 true，提交时自动跑 Valgrind
  targets:
    - cmd: "./build/ui_unit_tests"
      timeout: 60
  suppressions: ""                # 可选：项目自定义 .supp 文件路径
  treat_still_reachable_as: warning

report_dir: ".quality-reports"    # HTML/JSON 报告存放目录
```

---

## 四、 规范分级与卡口判定规则

### 1. 严重度与提交卡口行为
| 级别 | 典型触发项 | 默认行为 (`fail_on: error`) |
| :--- | :--- | :--- |
| **ERROR** | 空指针解引用、内存泄漏/越界、`clang-tidy` 严重缺陷、`cppcheck` error、`checkpatch.pl` ERROR、`sparse` error、Valgrind 非法读写/`DefinitelyLost`、Git 冲突标记、硬编码密钥、超大文件 | **阻断提交**（退出码 `1`） |
| **WARNING** | `clang-format` 格式不符、`clang-tidy` 风格/现代化建议、`cppcheck` warning/style/performance、`checkpatch.pl` WARNING/CHECK、`shellcheck` warning、CRLF 换行符、Valgrind `StillReachable` | **终端高亮提示并写入报告，放行提交**（退出码 `0`） |

### 2. Git 提交信息规范（Conventional Commits）
`commit-msg` 钩子自动校验提交标题格式：
```text
<type>(<可选scope>): <简明描述>
```
- **支持的 `type`**：`feat`、`fix`、`driver`、`ui`、`refactor`、`perf`、`docs`、`style`、`test`、`build`、`ci`、`chore`、`revert`
- **正确示例**：
  - `feat(ui): add LVGL voltage waveform page`
  - `fix(driver): release irq on probe failure`
  - `refactor(comm): simplify SCPI parser state machine`

---

## 五、 典型日常开发工作流

### 场景 A：LVGL / C / C++ UI 工程（CMake）
```bash
# 1. 首次编译时导出 compile_commands.json（让 clang-tidy 精准识别所有头文件）
cd build && cmake -DCMAKE_EXPORT_COMPILE_COMMANDS=ON .. && make -j$(nproc) && cd ..

# 2. 开发完成，提交前先一键格式化 + 静态检验
qc fix
qc check

# 3. 若有 x86 单元测试，跑一次 Valgrind 动态内存检测
qc memcheck --cmd "./build/unit_tests"

# 4. 正常提交（自动触发 pre-commit + commit-msg 卡口）
git add <修改文件>
git commit -m "feat(ui): implement current range selector"
```

### 场景 B：PetaLinux Linux 驱动工程
```bash
# 1. 接入驱动工程
qc init -p /你的路径/my_petalinux_proj --profile petalinux-driver

# 2. 编写驱动后，检验驱动源码（自动运行 checkpatch.pl + cppcheck 内核模式）
qc check -p /你的路径/my_petalinux_proj

# 3. 正常提交（checkpatch ERROR 自动阻断，WARNING 提示放行）
git commit -m "fix(driver): fix spinlock unlock path in isr"
```

### 场景 C：查看可视化报告
每次检验后，在工程 `.quality-reports/` 目录下会自动生成：
- `latest.html`（最新一次检验的可视化 HTML 报告，支持按 Error/Warning 筛选，可直接用浏览器打开）
- `quality_report_<时间戳>.html` / `.json`（历史归档）

---

## 六、 常见问题与技巧（FAQ）

1. **紧急情况下需要临时跳过 Git Hook 提交怎么办？**
   - 使用 Git 原生参数：`git commit --no-verify -m "chore: wip"`（仅建议临时草稿分支使用，合并主干前仍应执行 `qc check`）。
2. **某个项目想用自己专属的格式化或静态检查规则？**
   - 直接在**该工程根目录**放一份自定义的 `.clang-format` 或 `.clang-tidy`，`qc` 会**自动优先使用工程自带配置**，未提供时才回退使用平台默认配置。
3. **如何为非 CMake 的 Makefile 工程生成 `compile_commands.json`？**
   - 安装 `bear`（`sudo apt install -y bear`）后，在工程根目录执行 `bear make clean all` 即可生成 `compile_commands.json`。
4. **如何全局升级或自定义平台默认规则？**
   - 平台规则文件集中在仓库的 `profiles/` 目录：
     - `profiles/lvgl-ui/.clang-format`、`.clang-tidy`、`cppcheck-suppressions.txt`
     - `profiles/petalinux-driver/.clang-format`、`checkpatch.conf`、`cppcheck-suppressions.txt`
   - 修改后立即对所有未自定义配置的工程全局生效。
