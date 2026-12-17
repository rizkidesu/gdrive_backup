FROM rclone/rclone:1.69.1 AS rclone-bin

FROM alpine:3.21 AS runtime

RUN apk add --no-cache \
    bash \
    python3 \
    supercronic \
    tar \
    gzip \
    tzdata \
    ca-certificates \
    coreutils \
    findutils \
    util-linux-misc

COPY --from=rclone-bin /usr/local/bin/rclone /usr/local/bin/rclone

RUN addgroup -g 1000 backup \
    && adduser -D -u 1000 -G backup -h /home/backup backup \
    && mkdir -p /app/web /config /projects \
    && chown -R backup:backup /app /config /projects

COPY --chown=backup:backup backup-projects.sh entrypoint.sh /app/
COPY --chown=backup:backup web /app/web
RUN chmod 0755 /app/backup-projects.sh /app/entrypoint.sh

ENV RCLONE_CONFIG=/config/rclone.conf \
    HOME=/home/backup \
    PROJECTS_DIR=/projects

USER backup

EXPOSE 8085 53682

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["daemon"]
