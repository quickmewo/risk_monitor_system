# 本地开发指南

## 环境要求

| 依赖 | 版本 | 检查命令 |
|------|------|---------|
| Python | 3.11+ | `python3 --version` |
| Node.js | 18+ | `node --version` |
| npm | 任意 | `npm --version` |

---

## 快速启动（两个终端）

### 终端 1：后端

```bash
cd /Users/ann/Documents/DF/rm_monitor/backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

- `--reload`：后端代码修改后自动重启
- API 地址：`http://localhost:8000`
- 健康检查：`http://localhost:8000/api/v1/clickhouse/probe/health`

### 终端 2：前端

```bash
cd /Users/ann/Documents/DF/rm_monitor/frontend
npm run dev:lan
```

- `--host 0.0.0.0`：允许局域网设备访问
- 前端地址：`http://localhost:5173`

---

## 局域网访问

### 查看本机局域网 IP

```bash
ipconfig getifaddr en0
```

> 如果 en0 返回空，再试：
> ```bash
> ipconfig getifaddr en1
> ```

### 访问地址

```
http://<局域网IP>:5173
```

例如 IP 为 `192.168.1.100`，则局域网设备访问：`http://192.168.1.100:5173`

---

## 端口占用检查

如果端口被占用：

```bash
# 查看 8000 端口
lsof -i :8000

# 查看 5173 端口
lsof -i :5173
```

找到 PID 后可以用 `kill -9 <PID>` 关闭。

---

## 热更新说明

| 层级 | 触发方式 | 效果 |
|------|---------|------|
| 前端代码（.vue/.ts） | 保存文件 | Vite HMR 自动更新，无需手动刷新 |
| 前端路由/布局 | 保存文件 | 页面自动刷新 |
| 后端代码（.py） | 保存文件 | uvicorn 自动 reload |
| 配置文件（vite.config.ts） | 需要手动重启前端 | `Ctrl+C` 后重新 `npm run dev:lan` |
| main.py / router | 需要手动重启后端 | uvicorn `--reload` 会自动检测 |

---

## API 请求流向（开发时）

```
浏览器  ──▶  Vite dev server (localhost:5173)
              ├── 静态资源 → 直接返回
              └── /api/* → proxy 转发 → http://127.0.0.1:8000
                                                      │
                                              FastAPI (uvicorn)
                                                      │
                                              ClickHouse / SQLite
```

前端 `src/api/client.ts` 的 baseURL 为 `/api/v1`（相对路径），开发环境由 Vite proxy 转发，生产环境（build 后）由 Nginx/Vercel 托管层转发。

**不需要在前端 baseURL 中写死 localhost 或 IP**。

---

## 页面入口

| 页面 | URL |
|------|-----|
| 预警中心 | http://localhost:5173/alerts |
| 监控查询 | http://localhost:5173/query |
| 规则配置 | http://localhost:5173/rules |

---

## 常见问题排查

### 1. 页面打不开

**排查顺序**：
1. 端口占用：`lsof -i :5173`
2. 前端是否启动：终端有 `Network: http://0.0.0.0:5173` 输出
3. 后端是否启动：`curl http://localhost:8000/api/v1/clickhouse/probe/health`
4. Mac 防火墙：在 System Settings → Privacy & Security → Firewall 确认允许

### 2. 页面正常但 API 请求失败

1. 打开浏览器 DevTools → Network
2. 查看失败的请求路径：
   - 如果路径是 `/api/v1/...` 且状态 404：后端未启动
   - 如果路径是 `http://localhost:8000/api/v1/...` 且 CORS 错误：检查后端 `allow_origin_regex` 配置
   - 如果路径是 `http://192.168.x.x:5173/api/v1/...`（绝对路径）：检查 `src/api/client.ts` 是否被硬编码

### 3. 修改代码后没有热更新

- 前端：确认 `npm run dev:lan`（不是 `npm run build`）
- 后端：确认 uvicorn 命令有 `--reload`
- 配置文件（vite.config.ts、main.py）：需要手动重启对应服务

### 4. 局域网设备访问不到

1. 确认手机/其他设备和电脑在同一 Wi-Fi
2. 确认前端启动命令用的是 `npm run dev:lan`（不是 `npm run dev`）
3. 确认 `vite.config.ts` 中 `server.host` 为 `"0.0.0.0"`
4. Mac 防火墙：在 System Settings → Privacy & Security → Firewall → Firewall Options → 确认 Node/Vite/uvicorn 允许

### 5. ClickHouse 数据拉不到

- `health` 返回 `{"connected": false}`：ClickHouse 服务未启动或网络不通
- `framework-metric-preview` 返回 `calculation_status: "unavailable"`：CH 中该日期/维度无数据

---

## 后端 API 文档

FastAPI 自动生成交互式文档：

```
http://localhost:8000/docs
```

---

## 测试旧链路（开发过程中验证）

```bash
# 健康检查
curl 'http://localhost:8000/api/v1/clickhouse/probe/health'

# 指标计算（feature/missing_rate）
curl 'http://localhost:8000/api/v1/clickhouse/probe/framework-metric-preview?country=ID&object_type=feature&object_code=credit_score&metric_code=missing_rate&stat_date=2026-05-07&granularity=1d'

# 预警中心
curl 'http://localhost:8000/api/v1/alerts/center?country=ID&source=clickhouse'
```