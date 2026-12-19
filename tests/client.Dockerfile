FROM alpine:3.24.2@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6
RUN apk add --no-cache curl nginx python3 py3-pip uv
COPY nginx.conf client.sh /test/
USER 10001:10001
ENV HOME=/tmp
ENTRYPOINT ["sh", "/test/client.sh"]
