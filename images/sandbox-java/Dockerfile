# r8-sandbox-java ("option A"): the source-only r8-sandbox plus a runnable
# original, as on slide 65, with patched libraries so it passes vulnerability
# scanners:
#   Java 8 (Temurin, /opt/java8)  the reference server only; no java on PATH
#   Maven 3.9.16                  offline, with a local repository resolved fresh
#                                 from images/sandbox-java/pom.xml (every library
#                                 at its newest Java 8 version; no H2, no log4j 1.x)
# The only artifacts taken from the 2017-era cache (GitHub release m2-v1) are
# shogun-core's own (de/terrestris, built from the pinned source) and GeoTools,
# which is not on Maven Central. The agent runs the original exactly as before:
#   JAVA_HOME=/opt/java8 R8_JDBC_URL=... mvn -q -DskipTests jetty:run
# Labelled r8.java.reference=patched: the harness offers the agent the original.
# Build from the repo root (linux/amd64), on top of a sandbox image:
#   docker build --platform linux/amd64 -f images/sandbox-java/Dockerfile \
#     --build-arg SANDBOX_IMAGE=r8-sandbox:local -t r8-sandbox-java:local .
ARG SANDBOX_IMAGE=ghcr.io/abralock/r8-sandbox:v1.1.0
FROM eclipse-temurin:8-jdk-noble AS java8

FROM java8 AS m2
ARG MAVEN_VERSION=3.9.16
ARG MAVEN_SHA512=831a8591fe20c8243b1dbe7d71e3244f31d1665b0804b2e825e38cbbe5ce0cafb8338851f90780735568773e0a6cd07bbec107cda0b896b008b861075358b6f6
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl zstd \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL -o /tmp/maven.tar.gz \
        "https://archive.apache.org/dist/maven/maven-3/${MAVEN_VERSION}/binaries/apache-maven-${MAVEN_VERSION}-bin.tar.gz" \
    && echo "${MAVEN_SHA512}  /tmp/maven.tar.gz" | sha512sum -c - \
    && install -d /opt/maven && tar xzf /tmp/maven.tar.gz -C /opt/maven --strip-components=1 \
    && rm /tmp/maven.tar.gz && /opt/maven/bin/mvn -v | grep -q "^Apache Maven ${MAVEN_VERSION}"
# Maven 3.9.16 ships Guava 33.6.0 (CVE-2026-102554, fixed in 33.7.2): swap in 33.8.0.
ARG GUAVA_VERSION=33.8.0-jre
ARG GUAVA_SHA1=bb3b79346325315062192205fa6636dd5873151f
RUN curl -fsSL -o /tmp/guava.jar \
        "https://repo.maven.apache.org/maven2/com/google/guava/guava/${GUAVA_VERSION}/guava-${GUAVA_VERSION}.jar" \
    && echo "${GUAVA_SHA1}  /tmp/guava.jar" | sha1sum -c - \
    && rm /opt/maven/lib/guava-*.jar && mv /tmp/guava.jar /opt/maven/lib/guava-${GUAVA_VERSION}.jar \
    && /opt/maven/bin/mvn -v >/dev/null
# From m2-v1, only what Maven Central does not have: shogun-core's own
# artifacts (built from the pinned source) and six old geo libraries it uses.
# Their _remote.repositories markers are dropped so Maven accepts them offline.
ARG M2_URL=https://github.com/abralock/r8-shogun-rust-airgap/releases/download/m2-v1/r8-m2-v1.tar.zst
ARG M2_SHA256=8e5ad5d9e4f3517b7a6455e617ab831d8ba9303d24e9ac080844096606f57916
RUN curl -fsSL -o /tmp/m2.tar.zst "$M2_URL" \
    && echo "${M2_SHA256}  /tmp/m2.tar.zst" | sha256sum -c - \
    && install -d /tmp/old /m2 \
    && zstd -dc /tmp/m2.tar.zst | tar -xf - -C /tmp/old \
    && cd /tmp/old/m2 \
    && cp -a --parents de/terrestris org/geotools org/deegree org/jboss/elasticsearch \
          jgridshift javax/media/jai_core jogl/jogl /m2/ \
    && cd / && rm -rf /tmp/old /tmp/m2.tar.zst \
    && find /m2 -name _remote.repositories -delete
COPY images/sandbox-java/build-settings.xml /root/.m2/settings.xml
COPY cases/r8_shogun_rust/reference-app /build/app
COPY images/sandbox-java/pom.xml /build/app/pom.xml
# Resolve exactly what `mvn -q -DskipTests jetty:run` needs: the lifecycle up
# to test-compile (whose classpath includes the runtime one) and the Jetty
# plugin with its own dependencies. -nsu: shogun-core's SNAPSHOT is the local
# one. Then prove the same build works offline, and drop the build output.
RUN cd /build/app && export JAVA_HOME=/opt/java/openjdk PATH=/opt/maven/bin:$PATH \
    && mvn -B -ntp -nsu -DskipTests test-compile jetty:help \
    && mvn -B -ntp -o -q -DskipTests test-compile jetty:help \
    && rm -rf /build \
    && find /m2 \( -name _remote.repositories -o -name '*.lastUpdated' -o -name resolver-status.properties \) -delete

FROM ${SANDBOX_IMAGE}
COPY --from=java8 /opt/java/openjdk /opt/java8
COPY --from=m2 /opt/maven /opt/maven
COPY --from=m2 --chown=agent:agent /m2 /home/agent/.m2/repository
COPY --chown=agent:agent images/sandbox-java/maven-settings.xml /home/agent/.m2/settings.xml
COPY images/sandbox-java/pom.xml /opt/r8/seed/reference/reference-app/pom.xml
COPY images/sandbox-java/R8_PATCHES-option-a.md /tmp/patches-a.md
RUN ln -s /opt/maven/bin/mvn /usr/local/bin/mvn \
    && cat /tmp/patches-a.md >> /opt/r8/seed/reference/reference-app/R8_PATCHES.md && rm /tmp/patches-a.md \
    && chown agent:agent /home/agent/.m2
# JAVA_HOME is for mvn; java itself stays off PATH.
ENV JAVA_HOME=/opt/java8
RUN ! command -v java && ! command -v javac \
    && /opt/java8/bin/java -version 2>&1 | grep -q 'version "1\.8\.' \
    && mvn -v | grep -q '^Apache Maven 3\.9\.16' \
    && test ! -e /home/agent/.m2/repository/log4j/log4j \
    && test ! -e /home/agent/.m2/repository/com/h2database
LABEL r8.java.reference=patched
