# The sealed box: waza, SkillOpt and Claude Code, every one pinned to an exact version and checked as it arrives.
# Nothing here starts a tool at build time, and nothing is installed on the host.

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS fetch
WORKDIR /fetch
ADD --checksum=sha256:73cb694a9142ff81e656924392caa59b7a05a0a5b717fc37809470fbbb690a33 \
    https://github.com/microsoft/waza/releases/download/v0.42.8/waza-linux-amd64 waza
ADD https://registry.npmjs.org/@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-2.1.353.tgz claude.tgz
# The checksum npm publishes for claude-code-linux-x64 2.1.353.
RUN echo "2cb56b6e8e49e03e3fffa23b7488230728966b5d5c2934b852b8fad4bc84e39e0f47ca1ae239e9f719835ea4e2859f6a77ab6f1a155ac701ef501b0cda1b6a72  claude.tgz" \
      | sha512sum -c - \
 && tar -xzf claude.tgz package/claude \
 && chmod 0755 waza package/claude
# A git address with a full commit id: the id itself is the checksum.
ADD https://github.com/microsoft/SkillOpt.git#bbe755a07b2a2b36c147ce43172c7f3d103265df skillopt

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
# Claude Code's plugin eval needs git 2.31 or newer. Debian's archive as it stood on one day fixes git and all 16
# packages it pulls in; apt checks Debian's signatures on it. To move on, change the date and git's version together.
RUN rm -f /etc/apt/sources.list.d/debian.sources \
 && printf '%s\n' \
      "deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261220T000000Z bookworm main" \
      "deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261220T000000Z bookworm-updates main" \
      "deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261220T000000Z bookworm-security main" \
      > /etc/apt/sources.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends git=1:2.39.5-0+deb12u3 git-man=1:2.39.5-0+deb12u3 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=fetch /fetch/waza /usr/local/bin/waza
COPY --from=fetch /fetch/package/claude /usr/local/bin/claude
COPY --from=fetch /fetch/skillopt/skillopt_sleep /opt/skillopt/skillopt_sleep
COPY --from=fetch /fetch/skillopt/LICENSE /opt/skillopt/LICENSE
COPY relay.py entry.py /box/
# Everything writable lives under /tmp, the only part of the box that isn't read-only. The switches turn off update
# checks and usage reports, which would only wait on addresses the box can't reach.
ENV HOME=/tmp/home COPILOT_HOME=/tmp/home/copilot XDG_CACHE_HOME=/tmp/home/cache \
    PYTHONPATH=/opt/skillopt PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
    WAZA_TELEMETRY_OPTOUT=1 DO_NOT_TRACK=1 DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["python", "/box/entry.py"]
