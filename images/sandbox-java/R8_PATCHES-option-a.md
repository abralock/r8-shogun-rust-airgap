
## Library versions in this sandbox (r8-sandbox-java)

`pom.xml` here differs from the original only in library versions, so the
image passes corporate vulnerability scanners. Every library is at its newest
version that still runs on Java 8 (Spring 5.3.39, Spring Security 5.8.16,
Jackson 2.18, PostgreSQL JDBC 42.7, Jetty plugin 9.4.58, ...); the unused H2
database is removed and log4j 1.2.17 is replaced by its patched drop-in,
reload4j. shogun-core itself is unchanged. The app's answers are unchanged:
it passes all 490 hidden tests recorded from the original.
