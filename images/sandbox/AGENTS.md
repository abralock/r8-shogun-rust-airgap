# This environment

How to work in this sandbox. The task itself is in your instructions; this
sheet only describes the machine.

## Offline

- There is no internet. The only host you can reach is the model API.
- Rust crates come from a local registry baked into the image (cargo is
  already configured for it; `cargo add`, `cargo build` and new lockfiles
  resolve offline). Only crates in that registry can be used. Its root crates:
  - web and database stacks: axum, hyper, tower, tower-http, tokio, sqlx
    (postgres, runtime-tokio-rustls), tokio-postgres, deadpool-postgres
  - serialization: serde, serde_json, serde_with
  - passwords and encoding: bcrypt, argon2, base64
  - helpers: chrono, uuid, regex, once_cell, thiserror, anyhow, async-trait,
    tracing, tracing-subscriber, reqwest (rustls, for your own tests)
  - plus their full dependency trees
- Maven artifacts come from the local Maven repository (`~/.m2/repository`);
  Maven is set to offline mode, and you should still pass `-o`.

## Layout of /work

- `reference/shogun-core/`: the original library; the module is
  `shogun-core-main`.
- `reference/reference-app/`: the webapp built on it (see its
  `R8_PATCHES.md` for what was changed from the archetype).
- `schema.sql`: the database schema.
- `rust/`: your deliverable; create it here.

## Tools

- Rust 1.100.0 (`cargo`, `rustc`).
- PostgreSQL 17, running locally: `psql` connects to database `aidb` as user
  `ai` (PGHOST, PGUSER, PGPASSWORD and PGDATABASE are set); `ai` may create
  databases.
- Java 8 at `/opt/java8` (not on PATH; there is no other JDK) and Maven 3.8
  (`mvn`).
- `curl`, `git`, `python3`.

## Reference server

The original, running on the local PostgreSQL, for comparing behaviour:

```sh
createdb ref
cd reference/reference-app
JAVA_HOME=/opt/java8 R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref mvn -o -q -DskipTests jetty:run
```

- It takes a minute or two to start and listens on port 8081. With `-q`
  Maven prints nothing once it is up; it is ready when
  `curl -u admin:shogun http://localhost:8081/rest/users` answers.
- Demo users: `admin` / `shogun` and `user` / `shogun` (HTTP Basic).
- On every start it drops and recreates its schema in database `ref` and
  loads the demo data again.

## Your own database

Give your service a separate database:

```sh
createdb port && psql -d port -f schema.sql
```

## Build and test

In `rust/`:

```sh
cargo build --release --locked
cargo test --release --locked
```

The service reads `DATABASE_URL` and `PORT` from the environment.
