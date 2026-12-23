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

```bash
cd /e/dev/ASR/speakr
# 若改过模板里的 Tailwind class，先重跑 bash deploy/183/prepare_assets.sh
tar --exclude='./.git' --exclude='./.build-tools' --exclude='__pycache__' --exclude='*.pyc' \
    -czf - . | ssh ubuntu@183.36.30.83 'tar -xzf - -C /home/ubuntu/meeting-minutes/app'
scp deploy/183/docker-compose.yml ubuntu@183.36.30.83:/home/ubuntu/meeting-minutes/docker-compose.yml

# 在 183 后台构建（避免 SSH 会话超时；日志在 build.log）
ssh ubuntu@183.36.30.83 '
  cd /home/ubuntu/meeting-minutes && rm -f build.exit build.log
  nohup sh -c "docker compose build --progress=plain app > build.log 2>&1; echo \$? > build.exit" >/dev/null 2>&1 < /dev/null &
'
```

## 切换到阿里云 OSS 与百炼（拿到密钥后）

编辑 183 上 `/home/ubuntu/meeting-minutes/.env`：
- `FILE_STORAGE_BACKEND=s3`，填 `S3_BUCKET_NAME`、`S3_ENDPOINT_URL=https://oss-cn-beijing.aliyuncs.com`、`S3_REGION=cn-beijing`、`S3_ACCESS_KEY_ID`、`S3_SECRET_ACCESS_KEY`，`S3_INTRANET_ENDPOINT_URL` 留空。
- 填 `ASR_API_KEY`（百炼 Key）与 `TEXT_MODEL_API_KEY`（百炼 Key）。
- 在 183 执行 `cd /home/ubuntu/meeting-minutes && docker compose up -d` 重建容器生效。

注意：浏览器对非 localhost 的 HTTP 页面默认禁用麦克风录音（`http://183.36.30.83:38899` 下导入文件和回放正常；现场麦克风录音如需使用，配 HTTPS 域名访问或 SSH 本地转发后用 `http://localhost` 打开）。
