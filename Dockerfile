# "Hammasi bittada" bot obrazi. Oracle serverida (ARM) ham, oddiy kompyuterda ham yig'iladi.
FROM python:3.12-slim

# FFmpeg: video va ovoz bilan ishlash uchun.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Deno: yt-dlp YouTube'ning JavaScript topshiriqlarini shu bilan yechadi (rasmiy Deno obrazidan olinadi).
COPY --from=denoland/deno:bin-2.9.8 /deno /usr/local/bin/deno

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Saytlar tez-tez o'zgaradi, shuning uchun yt-dlp va gallery-dl har yig'ishda eng yangisiga yangilanadi.
# scripts/update.sh TOOLS_DATE ga bugungi sanani beradi: shunda faqat shu qadam qayta bajariladi.
ARG TOOLS_DATE=first
RUN echo "yt-dlp va gallery-dl yangilanmoqda: ${TOOLS_DATE}" \
    && pip install --upgrade "yt-dlp[default,curl-cffi]" gallery-dl

COPY bot ./bot

# Bot root huquqisiz ishlaydi. data/ va logs/ serverdagi papkalarga ulanadi (docker-compose.yml).
RUN useradd --uid 1000 --create-home bot \
    && mkdir -p data logs tmp \
    && chown -R bot:bot /app
USER bot

CMD ["python", "-m", "bot.main"]
