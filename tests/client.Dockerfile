FROM alpine:latest
RUN apk add --no-cache curl nginx python3 py3-pip uv
COPY nginx.conf client.sh /test/
USER 10001:10001
ENV HOME=/tmp
ENTRYPOINT ["sh", "/test/client.sh"]
