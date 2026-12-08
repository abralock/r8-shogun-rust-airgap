# r8-sandbox-java: the source-only r8-sandbox plus a runnable original, as on
# slide 65, built on current libraries so it passes vulnerability scanners:
#   Java 21 (Temurin, /opt/java21)  the reference server only; no java on PATH
#   Maven 3.9.16                    offline (its bundled Guava swapped for a fixed one)
#   /opt/r8/reference-runtime       the reference app, modernised (images/sandbox-java/modern):
#                                   Spring 7, Spring Security 7, Hibernate 7, Jetty 12 (ee11)
#   ~/.m2/repository                everything `mvn -o jetty:run` needs, resolved fresh from
#                                   Maven Central, plus the modernised shogun-core jar built here
# The agent still reads and ports the ORIGINAL source in /work/reference; the
# modernised app answers like it (all 490 hidden tests). It starts it with
#   R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref r8-reference-app
# Labelled r8.java.reference=modern. No vulnerability exceptions.
# Build from the repo root (linux/amd64), on top of a sandbox image:
#   docker build --platform linux/amd64 -f images/sandbox-java/Dockerfile \
#     --build-arg SANDBOX_IMAGE=r8-sandbox:local -t r8-sandbox-java:local .
ARG SANDBOX_IMAGE=ghcr.io/abralock/r8-sandbox:v1.3.0
FROM eclipse-temurin:21-jdk-noble AS java21

FROM java21 AS m2
ARG MAVEN_VERSION=3.9.16
ARG MAVEN_SHA512=831a8591fe20c8243b1dbe7d71e3244f31d1665b0804b2e825e38cbbe5ce0cafb8338851f90780735568773e0a6cd07bbec107cda0b896b008b861075358b6f6
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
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
ENV PATH=/opt/maven/bin:$PATH
COPY images/sandbox-java/build-settings.xml /root/.m2/settings.xml
# 1. The modernised shogun-core jar, built in a throwaway repository (its build
#    tools never reach the image); only the jar and its pom are kept.
COPY images/sandbox-java/modern/shogun-core-main /build/shogun-core-main
RUN cd /build/shogun-core-main \
    && mvn -B -ntp -Dmaven.repo.local=/m2build -DskipTests install \
    && install -d /m2/de && cp -a /m2build/de/terrestris /m2/de/ \
    && cd / && rm -rf /m2build /build/shogun-core-main
# 2. Exactly what `mvn -o -DskipTests jetty:run` needs for the app: the
#    lifecycle up to test-compile (its classpath includes the runtime one) and
#    the Jetty plugin with its own dependencies. Then prove it works offline.
COPY images/sandbox-java/modern/reference-app /opt/r8/reference-runtime
RUN cp -R /opt/r8/reference-runtime /build-app && cd /build-app \
    && mvn -B -ntp -nsu -DskipTests test-compile jetty:help \
    && rm -rf target && mvn -B -ntp -o -q -DskipTests test-compile jetty:help \
    && cd / && rm -rf /build-app \
    && find /m2 \( -name _remote.repositories -o -name '*.lastUpdated' -o -name resolver-status.properties \) -delete

FROM ${SANDBOX_IMAGE}
COPY --from=java21 /opt/java/openjdk /opt/java21
COPY --from=m2 /opt/maven /opt/maven
COPY --from=m2 --chown=agent:agent /m2 /home/agent/.m2/repository
COPY --from=m2 /opt/r8/reference-runtime /opt/r8/reference-runtime
COPY --chown=agent:agent images/sandbox-java/maven-settings.xml /home/agent/.m2/settings.xml
COPY images/sandbox-java/r8-reference-app /usr/local/bin/r8-reference-app
RUN ln -s /opt/maven/bin/mvn /usr/local/bin/mvn \
    && chmod 755 /usr/local/bin/r8-reference-app \
    && chown agent:agent /home/agent/.m2
# JAVA_HOME is for mvn; java itself stays off PATH.
ENV JAVA_HOME=/opt/java21
RUN ! command -v java && ! command -v javac \
    && /opt/java21/bin/java -version 2>&1 | grep -q 'version "21\.' \
    && mvn -v | grep -q '^Apache Maven 3\.9\.16' \
    && test -f /home/agent/.m2/repository/de/terrestris/shogun-core-main/5.3.14-r8modern/shogun-core-main-5.3.14-r8modern.jar \
    && test ! -e /home/agent/.m2/repository/log4j/log4j \
    && test ! -e /home/agent/.m2/repository/com/h2database \
    && test -f /opt/r8/seed/reference/shogun-core/shogun-core-main/pom.xml
LABEL r8.java.reference=modern
