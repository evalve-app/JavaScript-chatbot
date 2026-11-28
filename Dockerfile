# The agent image of StudyBot, for a Loop on AWS. `evalve build` builds it from one commit
# and adds the Supervisor and the entrypoint as the final layer, so this file sets no ENTRYPOINT.
# See docs/kitaru.md, "Run a Loop on AWS".

# The tag is the version of the Kitaru server. `kitaru` in backend/pyproject.toml has the same version.
# The digest fixes the exact image: a tag on Docker Hub can be replaced, and Docker uses the
# digest when both are present. Change the tag and the digest together (docs/kitaru.md).
FROM zenmldocker/kitaru-worker:0.27.6@sha256:ea5d397d223b53c01941ab8376d2f7f0c5a469cf1d57e5405a4aff0aad732a40

USER root

# Only the backend. The frontend is not in the image.
COPY backend/ /app

# The environment is /app/.venv, on the Python 3.13 of the base image. backend/.python-version
# says 3.12 for laptops. Without --python, uv downloads a Python 3.12 below /root, and
# uid 1000 cannot run it.
RUN uv sync --frozen --no-dev --python /usr/local/bin/python3

# The base image gives /app to uid 1000. `evalve build` refuses an image in which
# uid 1000 can write below /app, .venv included. uv makes .venv/.lock writable for each user,
# so the write access of group and others goes too.
RUN chown -R root:root /app && chmod -R go-w /app

USER 1000
