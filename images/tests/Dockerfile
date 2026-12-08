# r8 hidden-test runner. Tests ship age-encrypted; the key is supplied at run time.
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends age \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir "psycopg[binary]==3.2.3"
COPY fixtures/r8_hidden_tests.tar.age /opt/r8/hidden.tar.age
COPY images/tests/entrypoint.sh /opt/r8/entrypoint.sh
RUN chmod +x /opt/r8/entrypoint.sh
ENTRYPOINT ["/opt/r8/entrypoint.sh"]
