# syntax=docker/dockerfile:1.7
FROM apache/hive:3.1.3

USER root

ARG MAVEN=https://repo1.maven.org/maven2
ARG POSTGRESQL_JDBC_VERSION=42.7.4
ARG HADOOP_AWS_VERSION=3.1.0
ARG AWS_SDK_BUNDLE_VERSION=1.11.271

# Tải jar lúc build thay vì commit vào repo (aws-java-sdk-bundle nặng 86 MB); checksum giữ build tái lập được.
ADD --chmod=644 --checksum=sha256:188976721ead8e8627eb6d8389d500dccc0c9bebd885268a3047180274a6031e \
    ${MAVEN}/org/postgresql/postgresql/${POSTGRESQL_JDBC_VERSION}/postgresql-${POSTGRESQL_JDBC_VERSION}.jar /opt/hive/lib/
ADD --chmod=644 --checksum=sha256:a18508b9348af095ea41301e439354dbd449e304ac44c6885b2b4fe78de88126 \
    ${MAVEN}/org/apache/hadoop/hadoop-aws/${HADOOP_AWS_VERSION}/hadoop-aws-${HADOOP_AWS_VERSION}.jar /opt/hive/lib/
ADD --chmod=644 --checksum=sha256:faf78ac4880f56cf52791d84ec1068ce7c66acc4295d580a726104b734c01fcd \
    ${MAVEN}/com/amazonaws/aws-java-sdk-bundle/${AWS_SDK_BUNDLE_VERSION}/aws-java-sdk-bundle-${AWS_SDK_BUNDLE_VERSION}.jar /opt/hive/lib/

RUN for d in /opt/hadoop/share/hadoop/tools/lib /opt/hadoop/share/hadoop/common/lib; do \
      cp /opt/hive/lib/hadoop-aws-${HADOOP_AWS_VERSION}.jar /opt/hive/lib/aws-java-sdk-bundle-${AWS_SDK_BUNDLE_VERSION}.jar "$d/"; \
    done

COPY conf/hive-site.xml /opt/hive/conf/hive-site.xml
COPY conf/core-site.xml /opt/hadoop/etc/hadoop/core-site.xml

USER hive

EXPOSE 9083

ENTRYPOINT ["/opt/hive/bin/hive"]
CMD ["--service", "metastore"]
