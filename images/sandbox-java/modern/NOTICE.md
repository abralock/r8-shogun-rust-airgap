# Modified copies (Apache License 2.0)

`shogun-core-main/` is a modified copy of shogun-core 5.3.14-SNAPSHOT
(https://github.com/terrestris/shogun-core, commit d1881aa2, Apache License 2.0,
see shogun-core-main/LICENSE.md). `reference-app/` is a modified copy of the r8
reference app (cases/r8_shogun_rust/reference-app), generated from shogun-core's
own archetype.

Modifications by r8-shogun-rust-airgap (2026-12-08), only so the runnable
original passes vulnerability scanners: Java 21, Jakarta EE 11, Spring Framework
7.0.11, Spring Security 7.0.9, Hibernate ORM 7.2, Jetty 12.1 (ee11), Jackson 2.21.
Compatibility code keeps the original's behaviour (it passes all 490 hidden
tests recorded from the original): a Hibernate-5-Criteria shim on JPA Criteria,
saveOrUpdate / SAVE_UPDATE emulation, Hibernate 5 compatible settings, a ported
OpenSessionInViewFilter, lenient generic autowiring, trailing-slash matching,
Spring Security XML config with the original transaction and error behaviour,
and LEGACY URI compliance in Jetty. Unused parts were removed (the GeoServer
importer, the Oracle dialect, an unused JSONB type); GeoTools, deegree, jadira,
structured-content-tools and H2 helpers were dropped or replaced. Modified
files carry an "r8 modernisation" comment where behaviour was preserved by hand.

The agent in the benchmark reads and ports the ORIGINAL source
(/work/reference); these copies are only what `r8-reference-app` runs.
