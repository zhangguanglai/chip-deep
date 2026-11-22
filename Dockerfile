FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

# APT 源：默认 deb.debian.org（境外 CI），国内 VM 构建时 --build-arg APT_MIRROR=mirrors.aliyun.com
ARG APT_MIRROR=deb.debian.org
# cron：定时调度；tzdata：时区；ca-certificates：HTTPS（Tushare/飞书）
RUN sed -i "s|deb.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list 2>/dev/null; \
    sed -i "s|deb.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources 2>/dev/null; \
    apt-get update && apt-get install -y --no-install-recommends \
        cron tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && cp /usr/share/zoneinfo/Asia/Shanghai /etc/localtime \
    && echo "Asia/Shanghai" > /etc/timezone

WORKDIR /app

# 先装依赖（利用层缓存：requirements 不变则不重装）
# PIP_INDEX_URL / PIP_TRUSTED_HOST 可在 build 时通过 --build-arg 覆盖（国内 VM 传阿里云镜像）；
# 默认值指向官方 PyPI，不影响境外 CI 构建。
COPY requirements.txt /app/requirements.txt
ARG PIP_INDEX_URL=https://pypi.org/simple
ARG PIP_TRUSTED_HOST=pypi.org
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} --trusted-host ${PIP_TRUSTED_HOST} -r requirements.txt

COPY . /app

RUN chmod +x /app/scripts/*.sh \
    && mkdir -p /app/logs /app/backups /app/data

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
