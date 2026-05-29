FROM python:3.12-slim

WORKDIR /srv/db-tools-mcp

COPY mcp_server/requirements.txt mcp-requirements.txt
RUN pip install --no-cache-dir -r mcp-requirements.txt

COPY mcp_server /srv/db-tools-mcp/mcp_server
RUN mkdir -p /srv/db-tools-mcp/artifacts

CMD ["python", "-m", "mcp_server.server"]
