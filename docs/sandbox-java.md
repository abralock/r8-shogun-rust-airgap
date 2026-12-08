# r8-sandbox-java: a runnable original that passes vulnerability scanners

`ghcr.io/abralock/r8-sandbox-java` is the source-only `r8-sandbox` plus what the
agent needs to **run** the original app and compare, as on slide 65. It is
optional: select it with `-e R8_SANDBOX_IMAGE=ghcr.io/abralock/r8-sandbox-java:v1.3.0`.
Its leaderboard rows carry **no †**, and `doctor` reports "runnable, modernised".

## What the agent sees

* `/work/reference/` is the **original 2017 source** (shogun-core at d1881aa
  and the reference app), unchanged. That is what it ports.
* To compare, the task prompt gives it one command:

  ```bash
  createdb ref
  R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref r8-reference-app   # port 8081, offline
  ```

  That starts the reference app **built on current libraries** (below) from
  `/opt/r8/reference-runtime`. The prompt says so, and that it answers like
  the original.

## Why a modernised build

The original runs on Java 8, Spring 5.3, Spring Security 5.5, Hibernate 5.4,
log4j 1.x and Jetty 9.4. Corporate scanners block those jars:

* **v1.1.0** removed the runnable original (source only, †).
* **v1.2.0** shipped it with every library at its newest Java 8 version
  (13 accepted exceptions). A corporate scanner still blocked it: 8 critical
  CVEs, fixed only in Spring 7, Spring Security 7 and Jetty 12.
* **v1.3.0** runs a modernised copy instead, with no exceptions.

## The modernised copy

Sources: [images/sandbox-java/modern](../images/sandbox-java/modern)
(Apache License 2.0; changes listed in its [NOTICE.md](../images/sandbox-java/modern/NOTICE.md)).

| | Original | Modernised |
|---|---|---|
| Java | 8 | 21 (Temurin) |
| Spring Framework / Security | 5.3 / 5.5 | 7.0.11 / 7.0.9 |
| Hibernate | 5.4 | 7.2 |
| javax / jakarta | javax | Jakarta EE 11 |
| Jetty (maven plugin) | 9.4.8 | 12.1.16 (ee11) |
| Jackson | 2.14 | 2.21 (kept on 2.x so JSON is unchanged) |
| log4j | 1.2.17 + 2.17 | 2.25 |
| GeoTools, deegree, H2 | yes | dropped (not used by the app) |

Compatibility code keeps the original's behaviour: a Hibernate-5-Criteria shim
on JPA Criteria, `saveOrUpdate` emulation, Hibernate 5 compatible settings,
Spring Security XML config with the original's transaction and error
behaviour, trailing-slash matching and Jetty's LEGACY URI compliance.

**Equivalence: the modernised app passes all 490 hidden tests** recorded from
the original (checked in the spike and again on the built image; see Checks).

Known differences the tests do not cover: column details in the generated
schema (`timestamp(6)`, some CHECK constraints), the unused `territories`
table is not created, Hibernate 7 skips redundant UPDATEs, some log and
exception messages, and features outside the benchmark's slice (GeoServer
interceptors, uploads, LDAP, mail).

## Vulnerabilities

The image passes the gate with **no exceptions** (Trivy: no HIGH or CRITICAL
finding with a fix available). The build keeps build tools out of the image:
shogun-core is compiled in a throwaway repository, and the offline Maven
repository holds only what `mvn -o jetty:run` needs, resolved from Maven
Central. Maven's bundled Guava is swapped for a fixed version.

## Checks

* CI (`tests/image/sandbox_java.sh`): no network; Java 21 only under
  `/opt/java21`; the modernised jar in the local repository, no log4j 1.x or
  H2; `/work/reference` is the original source; `r8-reference-app` starts and
  answers `/rest/users` (401 without a login, 200 with one).
* The 490 hidden tests need the key, so they are run locally: start the
  original inside the image with the prompt's command and run the hidden-test
  runner in its network namespace in `--check` mode. All 490 must pass.
