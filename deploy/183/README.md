# 183 部署说明（纯云 API，不在 183 跑模型）

当前已部署实例：
- 访问地址：`http://183.36.30.83:38899`
- 服务器目录：`/home/ubuntu/meeting-minutes/`
  - `app/`：源码（含 `Dockerfile.183`、`Dockerfile.183.dockerignore`）
  - `docker-compose.yml`、`.env`（密钥权限 600，勿提交 Git）
  - `data/instance/`：SQLite 数据库；`data/uploads/`：本地存储/上传缓冲（切 S3 后持久音频存 OSS）
- 容器名：`meeting-minutes-app`；独立网段：`10.250.77.0/24`（避开 183 已占满的 Docker 默认地址池）；限制 CPU 4 核、内存 4GB。

## 首次构建为什么用 Dockerfile.183

1. 183 拉不动 Docker Hub（registry-1 超时），但本地已有缓存的 `python:3.12-slim` 可直接用。
2. 183 直连 `mirrors.aliyun.com` 很慢（约 150 KB/s），实测中科大 `mirrors.ustc.edu.cn` 更快，apt 与 pip 均配为 USTC。
3. 前端 `static/vendor`、`static/css/tailwind.css` 与 Linux 版 `esbuild` 二进制在本机 Windows 预生成（`bash deploy/183/prepare_assets.sh`），不依赖 183 访问 GitHub/npmjs。
4. 183 默认没有多余 Docker IP 地址池可分配，compose 显式指定了 `10.250.77.0/24`。

## 日常改代码同步到 183（本机 Git Bash 执行）

`183:/home/ubuntu/meeting-minutes/app` 已是 git 工作区（跟踪 `origin/dev-183`，repo-local 已配 `http.proxy=http://127.0.0.1:7890`）：

```bash
cd /e/dev/ASR/speakr
git push origin dev-183
ssh ubuntu@183.36.30.83 'cd /home/ubuntu/meeting-minutes/app && git pull --ff-only origin dev-183'
```

- 开发容器（当前默认，`Dockerfile.183-dev` + `./app:/app` 挂载）：Python 保存后 gunicorn `--reload` 自动重载，无需重启容器；前端改 `static/js` 源码模块刷新浏览器即可（`SPEAKR_JS_BUNDLE=false`）。若改了模板里的 Tailwind class，仍需重跑 `bash deploy/183/prepare_assets.sh` 更新 `static/css/tailwind.css`。
- 生产镜像（`Dockerfile.183`）若重建基础依赖或 `static/dist`：在 183 `/home/ubuntu/meeting-minutes/app` 执行 `docker build -f Dockerfile.183 -t meeting-minutes:local .`（后台 `nohup` 跑并写 `build.log`）。

## 开发容器（devbox，热更新 + SSH 公钥登录）

- 当前容器名仍为 `meeting-minutes-app`，Web 仍为 `http://183.36.30.83:38899`；镜像为 `meeting-minutes:dev`（基于 `meeting-minutes:local` 薄层加装 `openssh-server git sudo` 与 `requirements-dev.txt`）。
- 容器内同时跑两个进程：
  - `sshd`（容器内 22，映射到宿主 `0.0.0.0:23225`）：**仅允许公钥登录**（`PasswordAuthentication no`、`PermitRootLogin no`、`AllowUsers dev`）。用户 `dev` 的 uid/gid = `1000:1000`，与宿主 `ubuntu` 一致，容器里写的代码、git 文件、SQLite 数据在宿主机上都归 `ubuntu` 所有。`dev` 有免密 `sudo` 便于在容器里装调试工具。
  - `gunicorn --reload --workers 1 --worker-class gthread --threads 8`（以 `dev` 身份运行）。
- SSH host key 与 `authorized_keys` 持久化在宿主：
  - `/home/ubuntu/meeting-minutes/devbox_ssh/host_keys/`（重建容器不变，SSH 客户端不会报 host key changed）
  - `/home/ubuntu/meeting-minutes/devbox_ssh/home_ssh/authorized_keys`（宿主 `ubuntu` 可直接编辑，追加一行公钥即授权一人）
- 本机登录（Git Bash / PowerShell）：

```bash
ssh -p 23225 dev@183.36.30.83
# 登录后代码就在 /app（git 工作区），测试：
cd /app && python -m pytest tests/ -x -q
```

- 给协作者（如孙宇）加权限：让对方发来 `.pub` 公钥内容，在 183 上追加一行到 `/home/ubuntu/meeting-minutes/devbox_ssh/home_ssh/authorized_keys` 即可（`echo 'ssh-ed25519 AAAA... 说明' >> .../authorized_keys`），立即生效无需重启。VS Code / Cursor 可用 Remote-SSH 连接 `dev@183.36.30.83:23225`。
- 容器内 `git commit` 直接可用；`git push / git fetch` 需要访问 GitHub，容器网段到不了宿主的 `127.0.0.1:7890` 代理，因此 **push/pull 在 183 宿主机 `/home/ubuntu/meeting-minutes/app` 目录下执行**（那里已配好代理）。
- 切回生产模式（不带 sshd、跑 3 workers、用打包后的 `static/dist`）：

```bash
ssh ubuntu@183.36.30.83 'cd /home/ubuntu/meeting-minutes && cp docker-compose.prod.yml.bak docker-compose.yml && docker compose up -d'
```

## 切换到阿里云 OSS 与百炼（拿到密钥后）

编辑 183 上 `/home/ubuntu/meeting-minutes/.env`：
- `FILE_STORAGE_BACKEND=s3`，填 `S3_BUCKET_NAME`、`S3_ENDPOINT_URL=https://oss-cn-beijing.aliyuncs.com`、`S3_REGION=cn-beijing`、`S3_ACCESS_KEY_ID`、`S3_SECRET_ACCESS_KEY`，`S3_INTRANET_ENDPOINT_URL` 留空。
- 填 `ASR_API_KEY`（百炼 Key）与 `TEXT_MODEL_API_KEY`（百炼 Key）。
- 在 183 执行 `cd /home/ubuntu/meeting-minutes && docker compose up -d` 重建容器生效。

注意：浏览器对非 localhost 的 HTTP 页面默认禁用麦克风录音（`http://183.36.30.83:38899` 下导入文件和回放正常；现场麦克风录音如需使用，配 HTTPS 域名访问或 SSH 本地转发后用 `http://localhost` 打开）。
