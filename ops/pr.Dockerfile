FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /connector
COPY pr_connector.py pr_host.py pr_git.py justice_env.py ./
USER 65532:65532
ENTRYPOINT ["python", "-B", "-u", "-X", "utf8", "pr_connector.py"]
CMD ["/run/pr/config.json", "--serve"]
