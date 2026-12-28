FROM rust:1.89-bookworm AS source
WORKDIR /source
COPY vendor/silverhamu.tar.gz /tmp/
RUN echo 'd73c8258deb772d3b629ae104050f6f1ac71cd8ecbe7d922163e3b34e1a746dc  /tmp/silverhamu.tar.gz' | sha256sum -c - && tar xzf /tmp/silverhamu.tar.gz
FROM source AS native
COPY ops/usage.rs /tmp/
RUN sed -i -e '/^fn dispatch_operation(/,/^    match op {/ {' -e '/^    match op {/r /tmp/usage.rs' -e '}' src/service.rs && grep -q demiglace_usage src/service.rs
RUN cargo build --locked --release --lib && cp target/release/libsilverhamu.so /tmp/libsilverhamu.so
RUN cargo build --locked --release --features service --bin silverhamu-server

FROM mcr.microsoft.com/dotnet/sdk:10.0 AS host
WORKDIR /source
COPY --from=source /source/dotnet ./dotnet
COPY --from=native /tmp/libsilverhamu.so ./target/release/
RUN dotnet publish dotnet/SilverHamu.Sql.Host -c Release -o /host

FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS database
COPY vendor/SilverHamu.LICENSE /
COPY --from=native /source/target/release/silverhamu-server /usr/local/bin/
COPY --from=host /host /host
USER $APP_UID
ENTRYPOINT ["silverhamu-server"]

FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build
WORKDIR /source
COPY --from=source /source/clients ./clients
COPY src ./src
RUN dotnet publish src -c Release -o /out

FROM mcr.microsoft.com/dotnet/aspnet:11.0 AS app
COPY vendor/SilverHamu.LICENSE /
WORKDIR /app
COPY --from=build /out .
USER $APP_UID
ENTRYPOINT ["dotnet","Demiglace.dll"]
