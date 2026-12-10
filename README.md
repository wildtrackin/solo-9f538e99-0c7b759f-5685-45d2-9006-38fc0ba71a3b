# 异或馈线立方体工作台（XorFeeder）

## 问题模型

通道编号 `0..M-1`（M∈[4,24]），每通道三态：自由 `F`、钳零 `0`、钳一 `1`。
单元编号 `0..N-1`（N∈[4,48]），每单元接 1..M 个互异通道；单元“馈线”定义为
其所接通道值的异或。单次置 1 上限 P∈[1,4]。

一个“立方体”指定 1..N 个互异单元各自的目标值 0/1，与通道钳位共同构成
GF(2) 线性方程组：

* 钳位：`x_c = v`
* 单元：`xor(x_c for c in unit[u]) = target[u]`

判定（w = 可行赋值中置 1 通道总数，含被钳一的通道）：

| 判定 | 条件 |
|------|------|
| `enabled` 启用 | 存在 w≤P 的可行解；取 **w 最小**，再取置 1 号升序 **字典序最小** 者 |
| `over_limit` 超限 | 系统有解，但所有可行解置 1 数均 > P |
| `contradiction` 矛盾 | 无任何可行解（约束线性组合推出 0=1） |

## 库管理规则

* 重配网络（M/N/P/通道态/接线）需整体合法，成功后**清空立方体库**；
* 新立方体需唯一名，**仅启用判定入库**，库上限 8 条；
* 未配网、越界、重名、满库一律**拒收并保持原态**；
* 修改通道态或 P **不清库**，对库存立方体重新判定；
* 状态落盘到 `data/state.json`，重启可读；证明文件在 `proofs/`。

## Coq 核验（无额外公理、无未完成证明占位）

* `app/coq/ProofLib.v`：可复用证明库（仅依赖 Coq 标准库），
  含位向量异或、点乘可加性（结构归纳+布尔穷举）与矛盾通用引理
  `xor_span_unsat_sound`；
* 每个立方体由 `app/proofgen.py` 生成独立定理：
  * 启用：`enabled_cert`（可行 + w≤P + 更轻无解 + 同重量字典序最小），
    `vm_compute; reflexivity` 闭合；含 w=0 边界（自然数 0-1 归约特判）；
  * 超限：`over_limit_cert`（枚举所有重量≤P 赋值均不可行）+ 高斯消元特解
    满足全部约束（证明系统有解而非矛盾）；
  * 矛盾：约束 GF(2) 线性组合得零掩码、右端 1；
* 求解器只枚举重量 ≤P 的候选（P≤4，M≤24，上界 ΣC(24,k), k≤4 ≈ 1.3 万），
  不向高重量枚举，最坏毫秒级，稳定满足 3 秒预算；
* 重判时多条立方体合并为单个 `.v` 一次 `coqc` 核验，再 `Print Assumptions`
  确认 `Closed under the global context`（零公理）；
* 无 `coqc` 二进制时回退严格静态扫描，并在 UI/API 显式标注 `static-only`，
  不伪造通过。实测运行期容器级峰值 RSS ≈ 290 MiB（上限 384 MiB）。

## 运行（Docker Compose，推荐）

```bash
docker compose up --build
# 浏览器打开 http://localhost:8080
```

镜像基于 `debian:bookworm-slim`，通过 apt 安装 `coq`（8.16），Python 仅用
标准库；compose 强制 `mem_limit: 384m`。

## 本地直接运行（无需 Docker）

```bash
python3 run_server.py            # 默认 0.0.0.0:8080
XF_PORT=9000 python3 run_server.py
```

若 PATH 中存在 `coqc` 则自动启用真实核验，否则为静态核验模式。

## 测试

```bash
python3 -I tests/smoke_sample.py   # 求解器：题给四场景 + 随机暴力对照 + w=0/多解边界
python3 -I tests/test_lex_order.py # 题目字典序方向一致性（含 Coq lex 语义对照）
python3 -I tests/e2e_api.py        # 全 HTTP 端到端（默认 mktemp 私有目录，结束清理）
python3 -I tests/e2e_api.py --out DIR --port 18080  # 保留输出目录
```

## 目录结构

```
app/
  solver.py        GF(2) 高斯-若尔当消元 + 最小重量/字典序枚举（纯标准库）
  proofgen.py      由求解结果生成 Coq 证明（位向量表示）
  coqrunner.py     coqc 批量核验（合并单文件 + 零公理检查）
  store.py         网络/通道/P/立方体库的持久化状态与拒收规则
  webapp.py        标准库 HTTP 服务与 REST API
  coq/ProofLib.v   Coq 证明库（无额外公理）
  static/          单页工作台（原生 HTML/CSS/JS，无外部依赖）
run_server.py      启动入口（预编译 ProofLib 后起服务）
tests/             冒烟与端到端测试
Dockerfile, docker-compose.yml
```

## REST API 摘要

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/health` | 健康检查、coqc 可用性 |
| GET | `/api/state` | 网络与立方体库快照 |
| POST | `/api/reconfigure` | 重配网络（清库） |
| POST | `/api/channel` | 改单通道态（留库重判） |
| POST | `/api/p` | 改 P（留库重判） |
| POST | `/api/cubes` | 提交立方体（唯一名；仅启用入库） |
| GET | `/api/cubes/<name>` | 单条详情 |
| GET | `/api/cubes/<name>/proof` | 生成的 Coq 证明文本 |

立方体提交支持三种负载写法：`{"pairs":[[u,t],...]}`、
`{"selected":[u],"targets":[t]}`、或长度 N 的紧凑 `{"targets":[null,1,...]}`。
