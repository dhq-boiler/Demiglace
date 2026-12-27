FROM rust:1.89-bookworm AS native
WORKDIR /source
COPY Cargo.toml Cargo.lock ./
COPY src ./src
RUN cargo build --locked --release --lib && cp target/release/libsilverhamu.so /tmp/libsilverhamu.so
RUN cargo build --locked --release --features service --bin silverhamu-server
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS sdk
WORKDIR /source
COPY dotnet ./dotnet
COPY --from=native /tmp/libsilverhamu.so ./target/release/
RUN dotnet publish dotnet/SilverHamu.Sql.Host -c Release -o /host
COPY clients ./clients
COPY probe ./probe
RUN dotnet publish probe/Check.csproj -c Release -p:SilverRoot=/source -o /out
FROM mcr.microsoft.com/dotnet/aspnet:10.0
WORKDIR /app
COPY --from=native /source/target/release/silverhamu-server /app/
COPY --from=sdk /host /host
COPY --from=sdk /out .
ENTRYPOINT ["dotnet","Check.dll"]
