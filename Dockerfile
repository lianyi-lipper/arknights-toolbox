FROM python:3.12-slim-bookworm AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends chromium xvfb xauth fonts-wqy-zenhei && apt-get clean
RUN useradd -M -u 21203 -U -s /usr/sbin/nologin arkfetch
RUN python -m pip install --no-cache-dir httpx==0.28.1 requests==2.33.1 cryptography==46.0.7 dataclasses-json==0.6.7 playwright==1.60.0 && python -m pip check
ENV CHROMIUM_PATH=/usr/bin/chromium
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 TZ=Asia/Shanghai HOME=/tmp
WORKDIR /app
COPY --chown=21203:21203 job.py /app/
COPY --chown=21203:21203 daily_tasks/fetch/get_daily_info.py /app/daily_tasks/fetch/
COPY --chown=21203:21203 gacha_tasks/analyze/gacha_stats.py /app/gacha_tasks/analyze/
COPY --chown=21203:21203 gacha_tasks/fetch/get_gacha_records.py gacha_tasks/fetch/record_store.py gacha_tasks/fetch/test_record_store.py /app/gacha_tasks/fetch/
COPY --chown=21203:21203 skland/__init__.py /app/skland/
COPY --chown=21203:21203 skland/api/SecuritySm.py skland/api/__init__.py skland/api/auth.py skland/api/client.py skland/api/game.py /app/skland/api/
COPY --chown=21203:21203 skland/api/v1/__init__.py skland/api/v1/auth.py skland/api/v1/client.py skland/api/v1/game.py /app/skland/api/v1/
COPY --chown=21203:21203 skland/model/__init__.py skland/model/attendance.py skland/model/data.py skland/model/exception.py skland/model/player.py /app/skland/model/
COPY container_entry.py /usr/local/lib/container_entry.py
COPY deploy/.env.example deploy/README.md deploy/compose.yaml deploy/preflight deploy/arknights-toolbox.service deploy/arknights-toolbox.timer /deploy/
LABEL io.lianyi.deployment="1"
USER 21203:21203
ENTRYPOINT ["python", "-IB", "/usr/local/lib/container_entry.py"]
