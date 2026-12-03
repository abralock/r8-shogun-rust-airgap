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

## Layout of /work

- `reference/shogun-core/`: the original library's Java source; the module is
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
- `curl`, `git`, `python3`.

## The original is source only

There is no Java runtime, Maven or jar in this sandbox, so the original
cannot be built or run here. Learn its behaviour from its source:
`reference/shogun-core/shogun-core-main/src/main/java/de/terrestris/shoguncore/`
(the REST controllers in `rest/`, the services, DAOs, the permission
evaluators in `security/access/`, the entities in `model/`), and
`reference/reference-app/` for how the webapp wires it up (Spring XML under
`src/main/resources/META-INF/spring/`, the demo data the original loads).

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
