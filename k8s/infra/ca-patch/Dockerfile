ARG BASE
FROM ${BASE}
ARG RUN_USER
USER root
COPY ca-patch.sh blacklist.txt /tmp/ca-patch/
RUN sh /tmp/ca-patch/ca-patch.sh && rm -rf /tmp/ca-patch
USER ${RUN_USER}
