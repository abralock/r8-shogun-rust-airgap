# r8-sandbox-java: a runnable original with patched libraries ("option A")

`ghcr.io/abralock/r8-sandbox-java` is the source-only `r8-sandbox` plus what the
agent needs to **run** the original Java app, as on slide 65:

* Java 8 (Temurin) in `/opt/java8`, not on `PATH`;
* Maven 3.9.16, offline;
* a local Maven repository resolved fresh from
  [images/sandbox-java/pom.xml](../images/sandbox-java/pom.xml).

The task prompt offers the agent the same command as slide 65
(`JAVA_HOME=/opt/java8 ... mvn -q -DskipTests jetty:run`), and leaderboard rows
carry **no †**. `doctor` reports "runnable, patched libraries".

## What is patched

The reference app's `pom.xml` differs from the original only in library versions:

| Library | Original | Here |
|---|---|---|
| Spring Framework | 5.3.26 | 5.3.39 (last Java 8 release) |
| Spring Security | 5.5.7 | 5.8.16 (last Java 8 release) |
| log4j 1.x | 1.2.17 | removed; reload4j 1.2.27 (patched drop-in) |
| H2 | 1.4.200 | removed (the app runs on PostgreSQL) |
| PostgreSQL JDBC | 42.4.3 | 42.7.15 |
| Jackson | 2.14.3 | 2.18.11 |
| Guava, Gson, commons-io, commons-beanutils, jsoup, jdom2, xalan, spring-ldap | old | newest Java 8 versions |
| Jetty Maven plugin | 9.4.8 | 9.4.58 |

shogun-core itself is unchanged; its jar (and GeoTools, which is not on Maven
Central) come from the original cache. **The patched app passes all 490 hidden
tests** recorded from the original, so the benchmark is unchanged.

## What is left: 13 accepted exceptions

Everything else was patched, including the build tools' own libraries (MINA,
Guava, commons-io and plexus-utils are pinned in the plugin sections of the pom,
and Maven's bundled Guava is swapped for 33.8.0). What remains is in Spring 5.3.39,
Spring Security 5.8.16 and Jetty 9.4.58, the newest public releases that run on
Java 8: the fixes need Spring 6+ (Java 17 and a rewrite of shogun-core) or
Jetty 9.4.60+ (not on Maven Central).

They were accepted by the repository owner on 2026-12-08 (review by
2027-03-08) in [.trivyignore.r8-sandbox-java](../.trivyignore.r8-sandbox-java),
so the gate passes. They apply to this image only; every other image still has
no exceptions. Each line is assessed against the shogun-core source
(359 Java files) and the reference app:

| | CVEs | Why |
|---|---|---|
| Feature not used (8) | CVE-2016-1000027, CVE-2026-47884, CVE-2024-38816, CVE-2024-38819, CVE-2026-41842, CVE-2026-41845, CVE-2026-41720, CVE-2026-10050 | HttpInvoker, XsltView, RouterFunctions, Spring resource handlers, JS escaping, LDAP login and Digest auth are not used |
| Applies in principle (5) | CVE-2026-22732, CVE-2025-22228, CVE-2025-41249, CVE-2026-41850, CVE-2026-2332 | Mitigated by isolation: the app runs only inside the sandbox on localhost, no inbound network, no proxy in front |

## Use it

```bash
docker pull ghcr.io/abralock/r8-sandbox-java:v1.2.0
docker run ... -e R8_SANDBOX_IMAGE=ghcr.io/abralock/r8-sandbox-java:v1.2.0 \
  ghcr.io/abralock/r8-runner:v1.2.0 run --model ... --variant ...
```

Keep its runs in their own `R8_HOME` if you want to compare them with the
source-only runs side by side.

## Checks

* CI (`tests/image/sandbox_java.sh`): no network; Java 8 only under
  `/opt/java8`; no log4j 1.x or H2; the original starts with the prompt's
  command and answers `/rest/users` (401 without a login, 200 with one).
* The 490 hidden tests need the key, so they are run locally: start the
  original inside the image with the prompt's command and run the hidden-test
  runner in its network namespace in `--check` mode. Result on 2026-12-08:
  **490/490**.
