# PostgreSQL with PostGIS for the shared test stack, built for the host's own architecture.
# postgis/postgis publishes amd64 only, so on Apple Silicon it runs under emulation and every
# integration suite is several times slower. Same major versions as postgis/postgis:19-3.7.
FROM postgres:19
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-19-postgis-3 postgresql-19-postgis-3-scripts \
    && rm -rf /var/lib/apt/lists/*

# The base entrypoint also runs fine as the postgres user (initdb needs no root).
USER postgres
